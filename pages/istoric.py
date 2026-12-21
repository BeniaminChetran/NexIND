# ----------------------------------
# ------- pages/istoric.py ---------
# ----------------------------------

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from config import db_cursor
from repositories.documentatie_repository import DocumentatieRepository
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.piese_repository import PieseRepository, normalizeaza_text_compact
from repositories.reparatii_electronice_repository import (
    ReparatiiElectroniceRepository,
    sincronizeaza_componente_in_piese_generale,
)
from repositories.reparatii_repository import ReparatiiRepository
from services.pdf_service import genereaza_pdf
from utils.context_selectie import get_context_activ

try:
    from services.pdf_service import genereaza_pdf_electronic
except ImportError:  # pragma: no cover
    genereaza_pdf_electronic = None  # type: ignore[assignment]


@dataclass(frozen=True)
class IstoricConfig:
    stari_finale_activitate: tuple[str, ...] = ("Funcțională", "În testare", "Oprită / Necesar piese")
    stari_finale_electronica: tuple[str, ...] = (
        "În lucru / Diagnosticare",
        "Funcțional",
        "Nefuncțional",
        "Înlocuit complet",
    )
    tipuri_interventie: tuple[str, ...] = ("reparatie", "diagnostic", "consultanta")
    statusuri_raport: tuple[str, ...] = ("Ciornă", "Revizuit", "Verificat", "Finalizat")
    tipuri_piesa: tuple[str, ...] = ("Utilizata", "Inlocuita", "Necesara", "De Comandat")
    tip_piesa_implicit: str = "Necesara"
    stari_componente_elec: tuple[str, ...] = ("Inlocuita", "Necesara", "Reparata", "Masurata/OK")
    col_comp_den: str = "Componenta / Cod / Parametri"
    col_comp_cant: str = "Cantitate"
    col_comp_stare: str = "Stare"
    tehnician_implicit: str = "Tehnician Nexus"
    verificator_implicit: str = "Client"
    durata_implicita_min: int = 60
    pas_durata_min: int = 15
    durata_minima_min: int = 0
    cantitate_minima_piesa: int = 1
    limita_rezultate_doc: int = 6
    lungime_max_termen_doc: int = 60
    valori_cod_eroare_gol: tuple[str, ...] = ("", "niciunul", "none", "null")
    tag_solutie: str = "[SOL]"
    tag_implicit_doc: str = "[ERR]"
    categorie_doc_implicita: str = "CNC"
    tip_fisier_doc_implicit: str = "doc"


CFG = IstoricConfig()


def _curata_text(val: Any) -> str:
    return str(val or "").strip()


def _cheie_canonica(val: Any) -> str:
    return _curata_text(val).lower()


def _index_optiune(optiuni: tuple[str, ...] | list[str], valoare: Any) -> int:
    val = _curata_text(valoare)
    return list(optiuni).index(val) if val in optiuni else 0


def _rezolva_context_general() -> tuple[int | None, str, int | None, str]:
    firme_db = FirmeRepository.get_all() or []
    ctx_firma, ctx_firma_id, ctx_masina, ctx_masina_id, _ = get_context_activ()

    firma_obj = None
    if ctx_firma_id is not None:
        firma_obj = next((f for f in firme_db if isinstance(f, dict) and f.get("id") == ctx_firma_id), None)
    if firma_obj is None and ctx_firma:
        firma_obj = next(
            (f for f in firme_db if isinstance(f, dict) and _cheie_canonica(f.get("nume_firma")) == _cheie_canonica(ctx_firma)),
            None,
        )
    if firma_obj is None and firme_db:
        firma_obj = firme_db[0]

    firma_id = int(firma_obj["id"]) if firma_obj and firma_obj.get("id") is not None else None
    firma_nume = _curata_text((firma_obj or {}).get("nume_firma")) or _curata_text(ctx_firma)

    masini_db = MasiniRepository.get_by_firma(firma_id) if firma_id is not None else (MasiniRepository.get_all() or [])
    masina_obj = None
    if ctx_masina_id is not None:
        masina_obj = next((m for m in masini_db if isinstance(m, dict) and m.get("id") == ctx_masina_id), None)
    if masina_obj is None and ctx_masina:
        masina_obj = next(
            (m for m in masini_db if isinstance(m, dict) and _cheie_canonica(m.get("denumire")) == _cheie_canonica(ctx_masina)),
            None,
        )
    if masina_obj is None and masini_db:
        masina_obj = masini_db[0]

    masina_id = int(masina_obj["id"]) if masina_obj and masina_obj.get("id") is not None else None
    masina_nume = _curata_text((masina_obj or {}).get("denumire")) or _curata_text(ctx_masina)
    return firma_id, firma_nume, masina_id, masina_nume


def _normalizeaza_piese(piese_raw: Any) -> list[dict[str, Any]]:
    if not piese_raw:
        return []
    if isinstance(piese_raw, str):
        try:
            piese_raw = json.loads(piese_raw)
        except (TypeError, ValueError):
            return []
    if not isinstance(piese_raw, list):
        return []

    rezultat: list[dict[str, Any]] = []
    for item in piese_raw:
        if not isinstance(item, dict):
            continue
        denumire = _curata_text(item.get("Piesa") or item.get("piesa"))
        if not denumire:
            continue
        cant_raw = item.get("Cantitate") if item.get("Cantitate") is not None else item.get("cantitate", CFG.cantitate_minima_piesa)
        try:
            cantitate = max(CFG.cantitate_minima_piesa, int(float(cant_raw)))
        except (TypeError, ValueError):
            cantitate = CFG.cantitate_minima_piesa
        tip = _curata_text(item.get("Tip") or item.get("tip")) or CFG.tip_piesa_implicit
        if tip not in CFG.tipuri_piesa:
            tip = CFG.tip_piesa_implicit
        rezultat.append({"Piesa": denumire, "Cantitate": cantitate, "Tip": tip})
    return rezultat


def _extrage_piese_din_editor(df_editat: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df_editat is None or df_editat.empty or "Piesa" not in df_editat.columns:
        return []
    records = df_editat.dropna(subset=["Piesa"]).to_dict(orient="records")
    return _normalizeaza_piese(records)


def _construieste_df_piese(piese_lista: list[dict[str, Any]]) -> pd.DataFrame:
    date = piese_lista or [
        {"Piesa": None, "Cantitate": CFG.cantitate_minima_piesa, "Tip": CFG.tip_piesa_implicit}
    ]
    return pd.DataFrame(date, columns=["Piesa", "Cantitate", "Tip"])


def _formateaza_piese_pentru_index(piese_lista: list[dict[str, Any]]) -> str:
    if not piese_lista:
        return ""
    return ", ".join(
        f"{p['Piesa']} ({p['Cantitate']} buc, {p['Tip']})"
        for p in piese_lista
        if p.get("Piesa")
    )


def _normalizeaza_componente_elec(raw_comp: Any) -> list[dict[str, Any]]:
    if isinstance(raw_comp, list):
        raw_list = [r for r in raw_comp if isinstance(r, dict)]
    elif isinstance(raw_comp, str) and raw_comp.strip():
        try:
            parsed = json.loads(raw_comp)
            raw_list = [r for r in parsed if isinstance(r, dict)] if isinstance(parsed, list) else []
        except Exception:
            raw_list = []
    else:
        raw_list = []

    out: list[dict[str, Any]] = []
    for r in raw_list:
        den = normalizeaza_text_compact(
            r.get(CFG.col_comp_den) or r.get("Componenta") or r.get("denumire")
        )
        if not den:
            continue
        try:
            cant = float(r.get(CFG.col_comp_cant) if r.get(CFG.col_comp_cant) is not None else 1.0)
            if cant <= 0:
                cant = 1.0
        except (TypeError, ValueError):
            cant = 1.0
        stare = _curata_text(r.get(CFG.col_comp_stare)) or CFG.stari_componente_elec[0]
        if stare not in CFG.stari_componente_elec:
            stare = CFG.stari_componente_elec[0]
        out.append({CFG.col_comp_den: den, CFG.col_comp_cant: cant, CFG.col_comp_stare: stare})
    return out


def _extrage_componente_din_editor(df_editat: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df_editat is None or df_editat.empty or CFG.col_comp_den not in df_editat.columns:
        return []
    records = df_editat.dropna(subset=[CFG.col_comp_den]).to_dict(orient="records")
    return _normalizeaza_componente_elec(records)


def _construieste_df_componente(comp_lista: list[dict[str, Any]]) -> pd.DataFrame:
    date = comp_lista or [
        {CFG.col_comp_den: None, CFG.col_comp_cant: 1.0, CFG.col_comp_stare: CFG.stari_componente_elec[0]}
    ]
    return pd.DataFrame(date, columns=[CFG.col_comp_den, CFG.col_comp_cant, CFG.col_comp_stare])


def _incarca_documentatie() -> tuple[list[dict[str, Any]], str | None]:
    try:
        docs = DocumentatieRepository.get_all() or []
        return docs, None
    except Exception as exc:
        return [], str(exc)


def _cauta_docs_pentru_raport(termen: str, limita: int = CFG.limita_rezultate_doc) -> tuple[list[dict[str, Any]], str | None]:
    docs, err = _incarca_documentatie()
    if err:
        return [], err
    q = _curata_text(termen).lower()
    if not q:
        return docs[:limita], None

    campuri = (
        "tag_sectiune",
        "titlu",
        "tip_sistem",
        "coduri_eroare_hmi",
        "coduri_eroare_driver",
        "interval_pagini",
        "piese_necesare",
        "text_indexat",
    )
    potrivite = [d for d in docs if any(q in str(d.get(c) or "").lower() for c in campuri)]
    return potrivite[:limita], None


def _actualizeaza_raport_activitate(rid: int, payload: dict[str, Any]) -> None:
    if hasattr(ReparatiiRepository, "update"):
        ReparatiiRepository.update(rid, payload)
    else:
        with db_cursor() as c:
            c.execute(
                """
                UPDATE reparatii
                SET firma=%s, masina=%s, subansamblu=%s, defect=%s, cod_eroare=%s,
                    piese_json=%s, titlu=%s, simptom=%s, solutie=%s, stare_finala=%s,
                    durata=%s, optimizari=%s, tehnician=%s, verificator=%s,
                    tip_interventie=%s, revizie_nr=%s, modificat_dupa_verificare=%s,
                    status_raport=%s
                WHERE id=%s
                """,
                (
                    payload.get("firma"),
                    payload.get("masina"),
                    payload.get("subansamblu"),
                    payload.get("defect"),
                    payload.get("cod_eroare"),
                    json.dumps(payload.get("piese_valide") or payload.get("piese_json") or [], ensure_ascii=False),
                    payload.get("titlu_lucrare"),
                    payload.get("simptom"),
                    payload.get("solutie"),
                    payload.get("stare_fin"),
                    payload.get("durata_min"),
                    payload.get("optimizari"),
                    payload.get("tehnician_nume"),
                    payload.get("verificator_nume"),
                    payload.get("tip_interventie"),
                    payload.get("revizie_nr", 1),
                    payload.get("modificat_dupa_verificare", False),
                    payload.get("status_raport", "Revizuit"),
                    rid,
                ),
            )
    if hasattr(ReparatiiRepository.get_all, "clear"):
        ReparatiiRepository.get_all.clear()


def _actualizeaza_data_creare(tabela: str, rid: int, data_dt: datetime) -> None:
    with db_cursor() as c:
        c.execute(f"UPDATE {tabela} SET data_creare = %s WHERE id = %s", (data_dt, int(rid)))


def _sterge_raport_callback(kind: str, rid: int, selector_key: str) -> None:
    try:
        if kind == "electronica":
            ReparatiiElectroniceRepository.delete(int(rid))
            if hasattr(ReparatiiElectroniceRepository.get_all, "clear"):
                ReparatiiElectroniceRepository.get_all.clear()
        else:
            ReparatiiRepository.delete(int(rid))
            if hasattr(ReparatiiRepository.get_all, "clear"):
                ReparatiiRepository.get_all.clear()
        st.session_state.pop(selector_key, None)
        st.session_state.pop(f"hist_pdf_cache_{kind}_{rid}", None)
        st.session_state["hist_flash_msg"] = ("success", f"Raportul #{rid} a fost șters.")
    except Exception as exc:
        st.session_state["hist_flash_msg"] = ("error", f"Eroare la ștergere: {exc}")


def _obtine_pdf_cached(cache_tag: str, generator_fn, payload: dict[str, Any]) -> tuple[bytes | None, str | None]:
    if generator_fn is None:
        return None, "Generatorul PDF pentru acest tip de raport nu este disponibil."
    payload_hashable = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in payload.items()}
    digest = hashlib.sha256(
        json.dumps(payload_hashable, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    key = f"hist_pdf_cache_{cache_tag}"
    cached = st.session_state.get(key)
    if isinstance(cached, dict) and cached.get("hash") == digest and cached.get("bytes"):
        return cached["bytes"], None
    try:
        pdf_bytes = generator_fn(payload)
        st.session_state[key] = {"hash": digest, "bytes": pdf_bytes}
        return pdf_bytes, None
    except Exception as exc:
        return None, str(exc)


def _filtreaza_dupa_context(
    rows: list[dict[str, Any]],
    firma_key: str,
    masina_key: str,
    firma_ctx: str,
    masina_ctx: str,
    masina_id_ctx: int | None = None,
    masina_id_key: str | None = None,
) -> list[dict[str, Any]]:
    f_k = _cheie_canonica(firma_ctx)
    m_k = _cheie_canonica(masina_ctx)
    out: list[dict[str, Any]] = []
    for r in rows or []:
        if f_k and _cheie_canonica(r.get(firma_key)) != f_k:
            continue
        if masina_id_ctx is not None and masina_id_key and r.get(masina_id_key) is not None:
            if int(r.get(masina_id_key)) != int(masina_id_ctx):
                continue
        elif m_k and _cheie_canonica(r.get(masina_key)) != m_k:
            continue
        out.append(r)
    return out


def _render_sectiune_activitati(
    firma_ctx: str,
    masina_ctx: str,
    masina_id_ctx: int | None,
    masini_by_name: dict[str, dict[str, Any]],
    piese_catalog: list[str],
    sel_status: str,
    q_text: str,
) -> None:
    rapoarte_raw = ReparatiiRepository.get_all() or []
    rapoarte = _filtreaza_dupa_context(
        rapoarte_raw,
        firma_key="firma",
        masina_key="masina",
        firma_ctx=firma_ctx,
        masina_ctx=masina_ctx,
    )
    if sel_status != "Toate":
        rapoarte = [r for r in rapoarte if _curata_text(r.get("status_raport")) == sel_status]
    if q_text:
        rapoarte = [
            r
            for r in rapoarte
            if q_text
            in " ".join([
                _curata_text(r.get("subansamblu")),
                _curata_text(r.get("cod_eroare")),
                _curata_text(r.get("titlu_lucrare")),
                _curata_text(r.get("simptom")),
                _curata_text(r.get("defect")),
                _curata_text(r.get("solutie")),
            ]).lower()
        ]

    with st.expander(f"Istoric Activitati / Interventii ({len(rapoarte)})", expanded=True):
        if not rapoarte:
            st.info("Nu există rapoarte de activități / intervenții pentru contextul activ.")
            return

        df_sumar = pd.DataFrame([
            {
                "ID": r["id"],
                "Data": str(r.get("data") or "")[:10],
                "Subansamblu": _curata_text(r.get("subansamblu")),
                "Cod eroare": _curata_text(r.get("cod_eroare")),
                "Titlu": _curata_text(r.get("titlu_lucrare")),
                "Durată (min)": r.get("durata_min") or 0,
                "Rev.": r.get("revizie_nr") or 1,
                "Status": _curata_text(r.get("status_raport")) or "Ciornă",
            }
            for r in rapoarte
        ])
        st.dataframe(df_sumar, use_container_width=True, hide_index=True)

        by_id = {int(r["id"]): r for r in rapoarte if r.get("id") is not None}
        ids = list(by_id.keys())
        selector_key = "hist_act_sel_id"
        if st.session_state.get(selector_key) not in by_id:
            st.session_state[selector_key] = ids[0]

        rid = int(
            st.selectbox(
                "Selectează raportul de activitate / intervenție",
                options=ids,
                format_func=lambda i: (
                    f"Raport #{i} • {str(by_id[i].get('data') or '')[:10]} • "
                    f"{_curata_text(by_id[i].get('titlu_lucrare')) or 'Intervenție'} • "
                    f"Rev.{by_id[i].get('revizie_nr') or 1} ({_curata_text(by_id[i].get('status_raport')) or 'Ciornă'})"
                ),
                key=selector_key,
            )
        )
        r_data = by_id[rid]
        revizie_curenta = int(r_data.get("revizie_nr") or 1)
        era_verificat = bool(r_data.get("verificat_la")) or (
            _cheie_canonica(r_data.get("status_raport")) in ("verificat", "finalizat")
        )
        modificat_post_verif = bool(r_data.get("modificat_dupa_verificare", False))

        if modificat_post_verif:
            st.warning(f"⚠️ Raport modificat după verificare (Revizia #{revizie_curenta}).")

        piese_initiale = _normalizeaza_piese(r_data.get("piese_valide") or r_data.get("piese_json"))
        optiuni_piese = sorted(set(piese_catalog) | {p["Piesa"] for p in piese_initiale})
        data_raw = r_data.get("data")
        data_dt = data_raw if isinstance(data_raw, datetime) else datetime.now()

        with st.form(f"form_hist_act_{rid}"):
            c_top1, c_top2, c_top3, c_top4 = st.columns([2.2, 1.3, 1.0, 0.8])
            with c_top1:
                titlu_lucrare = st.text_input("Titlu Lucrare", value=_curata_text(r_data.get("titlu_lucrare")), key=f"h_act_tit_{rid}")
            with c_top2:
                subansamblu = st.text_input("Subansamblu", value=_curata_text(r_data.get("subansamblu")), key=f"h_act_sub_{rid}")
            with c_top3:
                cod_eroare = st.text_input("Cod Eroare / Alarmă", value=_curata_text(r_data.get("cod_eroare")), key=f"h_act_err_{rid}")
            with c_top4:
                data_zi = st.date_input("Data", value=data_dt.date(), key=f"h_act_data_{rid}")

            simptom = st.text_area("Simptom Inițial", value=_curata_text(r_data.get("simptom")), key=f"h_act_simp_{rid}")
            defect = st.text_area("Defect Constatat", value=_curata_text(r_data.get("defect")), key=f"h_act_def_{rid}")
            solutie = st.text_area("Soluție / Lucrări Executate", value=_curata_text(r_data.get("solutie")), height=150, key=f"h_act_sol_{rid}")

            col_d1, col_d2 = st.columns(2)
            with col_d1:
                try:
                    durata_val = int(r_data.get("durata_min") or CFG.durata_implicita_min)
                except (TypeError, ValueError):
                    durata_val = CFG.durata_implicita_min
                durata_min = st.number_input(
                    "Durată (minute)",
                    min_value=CFG.durata_minima_min,
                    value=max(CFG.durata_minima_min, durata_val),
                    step=CFG.pas_durata_min,
                    key=f"h_act_dur_{rid}",
                )
                stare_fin = st.selectbox(
                    "Stare Finală",
                    options=list(CFG.stari_finale_activitate),
                    index=_index_optiune(CFG.stari_finale_activitate, r_data.get("stare_fin")),
                    key=f"h_act_stare_{rid}",
                )
                tip_interventie = st.selectbox(
                    "Tip Intervenție",
                    options=list(CFG.tipuri_interventie),
                    index=_index_optiune(CFG.tipuri_interventie, r_data.get("tip_interventie")),
                    key=f"h_act_tip_{rid}",
                )
            with col_d2:
                tehnician = st.text_input(
                    "Tehnician",
                    value=_curata_text(r_data.get("tehnician_nume")) or CFG.tehnician_implicit,
                    key=f"h_act_tech_{rid}",
                )
                verificator = st.text_input(
                    "Verificator / Client",
                    value=_curata_text(r_data.get("verificator_nume")) or CFG.verificator_implicit,
                    key=f"h_act_ver_{rid}",
                )
                status_raport = st.selectbox(
                    "Status Raport",
                    options=list(CFG.statusuri_raport),
                    index=_index_optiune(CFG.statusuri_raport, r_data.get("status_raport")),
                    key=f"h_act_status_{rid}",
                )

            st.markdown("#### 🔧 Gestiune Piese")
            edited_piese = st.data_editor(
                _construieste_df_piese(piese_initiale),
                num_rows="dynamic",
                use_container_width=True,
                column_config={
                    "Piesa": st.column_config.SelectboxColumn("Piesă", options=optiuni_piese, required=True),
                    "Cantitate": st.column_config.NumberColumn("Cantitate", min_value=CFG.cantitate_minima_piesa, default=CFG.cantitate_minima_piesa),
                    "Tip": st.column_config.SelectboxColumn("Tip", options=list(CFG.tipuri_piesa), default=CFG.tip_piesa_implicit, required=True),
                },
                key=f"ed_piese_hist_act_{rid}",
            )

            optimizari = st.text_area("Recomandări Tehnice & Siguranță", value=_curata_text(r_data.get("optimizari")), key=f"h_act_opt_{rid}")

            salvat = st.form_submit_button("💾 Salvează modificările", type="primary")
            if salvat:
                piese_curente = _extrage_piese_din_editor(edited_piese)
                revizie_noua = revizie_curenta + 1
                mod_dupa_verif_nou = True if era_verificat else modificat_post_verif
                payload = {
                    "firma": firma_ctx,
                    "masina": masina_ctx,
                    "subansamblu": subansamblu.strip(),
                    "defect": defect.strip(),
                    "cod_eroare": cod_eroare.strip(),
                    "piese_valide": piese_curente,
                    "piese_json": piese_curente,
                    "titlu_lucrare": titlu_lucrare.strip(),
                    "simptom": simptom.strip(),
                    "solutie": solutie.strip(),
                    "stare_fin": stare_fin,
                    "durata_min": int(durata_min),
                    "optimizari": optimizari.strip(),
                    "tehnician_nume": tehnician.strip(),
                    "verificator_nume": verificator.strip(),
                    "tip_interventie": tip_interventie,
                    "revizie_nr": revizie_noua,
                    "modificat_dupa_verificare": mod_dupa_verif_nou,
                    "status_raport": status_raport,
                }
                try:
                    _actualizeaza_raport_activitate(rid, payload)
                    _actualizeaza_data_creare("reparatii", rid, datetime.combine(data_zi, data_dt.time()))
                    st.session_state.pop(f"hist_pdf_cache_activitate_{rid}", None)
                    st.session_state["hist_flash_msg"] = ("success", f"Raportul #{rid} a fost actualizat (Revizia #{revizie_noua}).")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Eroare la salvare: {exc}")

        piese_curente_lista = _extrage_piese_din_editor(edited_piese)
        masina_meta = masini_by_name.get(masina_ctx, {})

        with st.expander(f"📚 Documentație indexată & Salvare ca Soluție ({CFG.tag_solutie})", expanded=False):
            cod_err_raw = _curata_text(r_data.get("cod_eroare"))
            cod_err_rap = "" if cod_err_raw.lower() in CFG.valori_cod_eroare_gol else cod_err_raw
            termen_def = cod_err_rap or _curata_text(r_data.get("defect") or r_data.get("simptom") or r_data.get("titlu_lucrare"))[: CFG.lungime_max_termen_doc]
            q_doc = st.text_input("Caută în index", value=termen_def, key=f"h_act_q_doc_{rid}")
            docs_gasite, doc_err = _cauta_docs_pentru_raport(q_doc)
            if doc_err:
                st.warning(f"Eroare index: {doc_err}")
            elif docs_gasite:
                for d in docs_gasite:
                    st.markdown(f"- **{d.get('tag_sectiune') or CFG.tag_implicit_doc} {d.get('titlu') or 'Fără titlu'}**")
            else:
                st.caption("Nu s-au găsit înregistrări.")

            if st.button(f"➕ Salvează ca Soluție ({CFG.tag_solutie})", key=f"btn_sol_act_{rid}"):
                piese_txt = _formateaza_piese_pentru_index(piese_curente_lista)
                DocumentatieRepository.insert({
                    "masina_id": int(masina_id_ctx) if masina_id_ctx is not None else None,
                    "categorie": CFG.categorie_doc_implicita,
                    "tip_sistem": _curata_text(r_data.get("subansamblu")),
                    "titlu": f"{_curata_text(r_data.get('titlu_lucrare')) or 'Intervenție'} — {masina_ctx or 'General'}",
                    "gdrive_file_id": "",
                    "gdrive_url": "",
                    "tip_fisier": CFG.tip_fisier_doc_implicit,
                    "tag_sectiune": CFG.tag_solutie,
                    "interval_pagini": "",
                    "coduri_eroare_hmi": cod_err_rap,
                    "coduri_eroare_driver": "",
                    "piese_necesare": piese_txt,
                    "text_indexat": "\n".join(filter(None, [
                        f"Cod eroare: {cod_err_rap}" if cod_err_rap else "",
                        f"Defect: {_curata_text(r_data.get('defect'))}",
                        f"Soluție: {_curata_text(r_data.get('solutie'))}",
                        f"Piese: {piese_txt}",
                    ])),
                })
                st.success(f"Adăugat în index cu {CFG.tag_solutie}.")

        payload_pdf = {
            "id": rid,
            "client": firma_ctx,
            "masina": masina_ctx,
            "subansamblu": _curata_text(r_data.get("subansamblu")),
            "cod_eroare": _curata_text(r_data.get("cod_eroare")),
            "tip_masina": masina_meta.get("tip_masina") or "",
            "serie": masina_meta.get("serie") or "",
            "an_fabricatie": masina_meta.get("an_fabricatie") or "",
            "locatie_utilaj": masina_meta.get("locatie_utilaj") or "",
            "durata": int(r_data.get("durata_min") or 0),
            "stare_finala": _curata_text(r_data.get("stare_fin")),
            "status_raport": _curata_text(r_data.get("status_raport")),
            "revizie_nr": revizie_curenta,
            "piese_json": piese_curente_lista,
            "titlu": _curata_text(r_data.get("titlu_lucrare")),
            "simptom": _curata_text(r_data.get("simptom")),
            "defect": _curata_text(r_data.get("defect")),
            "solutie": _curata_text(r_data.get("solutie")),
            "optimizari": _curata_text(r_data.get("optimizari")),
            "tehnician": _curata_text(r_data.get("tehnician_nume")),
            "verificator": _curata_text(r_data.get("verificator_nume")),
            "data": data_dt,
            "tip_interventie": _curata_text(r_data.get("tip_interventie")),
        }
        pdf_bytes, pdf_err = _obtine_pdf_cached(f"activitate_{rid}", genereaza_pdf, payload_pdf)

        b1, b2 = st.columns(2)
        with b1:
            if pdf_err:
                st.error(f"PDF: {pdf_err}")
            elif pdf_bytes:
                st.download_button(
                    "📥 Descarcă PDF Actualizat",
                    data=pdf_bytes,
                    file_name=f"Raport_{rid}_Rev{revizie_curenta}.pdf",
                    mime="application/pdf",
                    key=f"dl_pdf_act_{rid}",
                    use_container_width=True,
                )
        with b2:
            st.button(
                "🗑️ Șterge Raport",
                key=f"btn_del_act_{rid}",
                type="secondary",
                use_container_width=True,
                on_click=_sterge_raport_callback,
                args=("activitate", rid, selector_key),
            )


def _render_sectiune_electronica(
    firma_ctx: str,
    firma_id_ctx: int | None,
    masina_ctx: str,
    masina_id_ctx: int | None,
    sel_status: str,
    q_text: str,
) -> None:
    rapoarte_raw = ReparatiiElectroniceRepository.get_all() or []
    rapoarte = _filtreaza_dupa_context(
        rapoarte_raw,
        firma_key="firma_nume",
        masina_key="masina_nume",
        firma_ctx=firma_ctx,
        masina_ctx=masina_ctx,
        masina_id_ctx=masina_id_ctx,
        masina_id_key="masina_id",
    )
    if sel_status != "Toate":
        rapoarte = [r for r in rapoarte if _curata_text(r.get("status_raport")) == sel_status]
    if q_text:
        rapoarte = [
            r
            for r in rapoarte
            if q_text
            in " ".join([
                _curata_text(r.get("piesa_subansamblu")),
                _curata_text(r.get("defect_reclamat")),
                _curata_text(r.get("stare_finala")),
                _curata_text(r.get("tehnician")),
            ]).lower()
        ]

    with st.expander(f"Istoric reparatii electronice ({len(rapoarte)})", expanded=False):
        if not rapoarte:
            st.info("Nu există rapoarte de reparații electronice pentru contextul activ.")
            return

        df_sumar = pd.DataFrame([
            {
                "ID": r["id"],
                "Data": str(r.get("data_creare") or "")[:10],
                "Placă / Subansamblu": _curata_text(r.get("piesa_subansamblu")),
                "Defect reclamat": _curata_text(r.get("defect_reclamat")),
                "Stare finală": _curata_text(r.get("stare_finala")),
                "Rev.": r.get("revizie_nr") or 1,
                "Status": _curata_text(r.get("status_raport")) or "Ciornă",
            }
            for r in rapoarte
        ])
        st.dataframe(df_sumar, use_container_width=True, hide_index=True)

        by_id = {int(r["id"]): r for r in rapoarte if r.get("id") is not None}
        ids = list(by_id.keys())
        selector_key = "hist_elec_sel_id"
        if st.session_state.get(selector_key) not in by_id:
            st.session_state[selector_key] = ids[0]

        rid = int(
            st.selectbox(
                "Selectează raportul de electronică",
                options=ids,
                format_func=lambda i: (
                    f"Electronică #{i} • {str(by_id[i].get('data_creare') or '')[:10]} • "
                    f"{_curata_text(by_id[i].get('piesa_subansamblu')) or 'Modul'} • "
                    f"Rev.{by_id[i].get('revizie_nr') or 1} ({_curata_text(by_id[i].get('status_raport')) or 'Ciornă'})"
                ),
                key=selector_key,
            )
        )
        r_data = by_id[rid]
        revizie_curenta = int(r_data.get("revizie_nr") or 1)
        era_verificat = bool(r_data.get("verificat_la")) or (
            _cheie_canonica(r_data.get("status_raport")) in ("verificat", "finalizat")
        )
        modificat_post_verif = bool(r_data.get("modificat_dupa_verificare", False))

        if modificat_post_verif:
            st.warning(f"⚠️ Raport electronic modificat după verificare (Revizia #{revizie_curenta}).")

        comp_initiale = _normalizeaza_componente_elec(r_data.get("componente_json"))
        data_raw = r_data.get("data_creare")
        data_dt = data_raw if isinstance(data_raw, datetime) else datetime.now()

        with st.form(f"form_hist_elec_{rid}"):
            c1, c2 = st.columns([3.0, 1.0])
            with c1:
                piesa_subansamblu = st.text_input(
                    "Placă / Modul / Subansamblu electronic",
                    value=_curata_text(r_data.get("piesa_subansamblu")),
                    key=f"h_elec_sub_{rid}",
                )
            with c2:
                data_zi = st.date_input("Data", value=data_dt.date(), key=f"h_elec_data_{rid}")

            defect_reclamat = st.text_area(
                "Defect reclamat / Constatări / Măsurători",
                value=_curata_text(r_data.get("defect_reclamat")),
                height=130,
                key=f"h_elec_def_{rid}",
            )

            st.markdown("#### 🧩 Componente / Coduri / Parametri")
            edited_comp = st.data_editor(
                _construieste_df_componente(comp_initiale),
                num_rows="dynamic",
                use_container_width=True,
                column_config={
                    CFG.col_comp_den: st.column_config.TextColumn(CFG.col_comp_den, required=True),
                    CFG.col_comp_cant: st.column_config.NumberColumn(CFG.col_comp_cant, min_value=0.1, step=1.0, default=1.0),
                    CFG.col_comp_stare: st.column_config.SelectboxColumn(CFG.col_comp_stare, options=list(CFG.stari_componente_elec), required=True),
                },
                key=f"ed_comp_hist_elec_{rid}",
            )

            d1, d2, d3, d4 = st.columns(4)
            with d1:
                stare_finala = st.selectbox(
                    "Stare finală",
                    options=list(CFG.stari_finale_electronica),
                    index=_index_optiune(CFG.stari_finale_electronica, r_data.get("stare_finala")),
                    key=f"h_elec_stare_{rid}",
                )
            with d2:
                tehnician = st.text_input("Tehnician", value=_curata_text(r_data.get("tehnician")) or CFG.tehnician_implicit, key=f"h_elec_tech_{rid}")
            with d3:
                verificator = st.text_input("Verificator", value=_curata_text(r_data.get("verificator")) or CFG.verificator_implicit, key=f"h_elec_ver_{rid}")
            with d4:
                status_raport = st.selectbox(
                    "Status raport",
                    options=list(CFG.statusuri_raport),
                    index=_index_optiune(CFG.statusuri_raport, r_data.get("status_raport")),
                    key=f"h_elec_status_{rid}",
                )

            sync_piese = st.checkbox("Sincronizează componentele în catalogul general de piese", value=False, key=f"h_elec_sync_{rid}")

            salvat = st.form_submit_button("💾 Salvează modificările", type="primary")
            if salvat:
                comp_curente = _extrage_componente_din_editor(edited_comp)
                revizie_noua = revizie_curenta + 1
                mod_dupa_verif_nou = True if era_verificat else modificat_post_verif
                payload = {
                    "firma_id": firma_id_ctx,
                    "masina_id": masina_id_ctx,
                    "firma_nume": firma_ctx,
                    "masina_nume": masina_ctx,
                    "piesa_subansamblu": piesa_subansamblu.strip(),
                    "defect_reclamat": defect_reclamat.strip(),
                    "componente_json": comp_curente,
                    "stare_finala": stare_finala,
                    "tehnician": tehnician.strip(),
                    "verificator": verificator.strip(),
                    "revizie_nr": revizie_noua,
                    "modificat_dupa_verificare": mod_dupa_verif_nou,
                    "status_raport": status_raport,
                }
                try:
                    ReparatiiElectroniceRepository.update(rid, payload)
                    if hasattr(ReparatiiElectroniceRepository.get_all, "clear"):
                        ReparatiiElectroniceRepository.get_all.clear()
                    _actualizeaza_data_creare("reparatii_electronice", rid, datetime.combine(data_zi, data_dt.time()))
                    if sync_piese and comp_curente:
                        sincronizeaza_componente_in_piese_generale(
                            comp_curente,
                            sursa_info=f"Electronică #{rid} ({piesa_subansamblu.strip()})",
                            masina_tinta=masina_ctx or "General",
                        )
                        if hasattr(PieseRepository.get_all, "clear"):
                            PieseRepository.get_all.clear()
                    st.session_state.pop(f"hist_pdf_cache_electronica_{rid}", None)
                    st.session_state["hist_flash_msg"] = ("success", f"Raportul electronic #{rid} a fost actualizat (Revizia #{revizie_noua}).")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Eroare la salvare: {exc}")

        comp_curente_lista = _extrage_componente_din_editor(edited_comp)
        payload_pdf_elec = {
            "id": rid,
            "client": firma_ctx,
            "masina": masina_ctx,
            "piesa_subansamblu": _curata_text(r_data.get("piesa_subansamblu")),
            "defect_reclamat": _curata_text(r_data.get("defect_reclamat")),
            "componente_json": comp_curente_lista,
            "stare_finala": _curata_text(r_data.get("stare_finala")),
            "tehnician": _curata_text(r_data.get("tehnician")),
            "verificator": _curata_text(r_data.get("verificator")),
            "revizie_nr": revizie_curenta,
            "status_raport": _curata_text(r_data.get("status_raport")),
            "data": data_dt,
        }
        pdf_bytes, pdf_err = _obtine_pdf_cached(f"electronica_{rid}", genereaza_pdf_electronic, payload_pdf_elec)

        b1, b2 = st.columns(2)
        with b1:
            if pdf_err:
                st.caption(f"PDF electronic: {pdf_err}")
            elif pdf_bytes:
                st.download_button(
                    "📥 Descarcă PDF Electronică",
                    data=pdf_bytes,
                    file_name=f"Raport_Electronic_{rid}_Rev{revizie_curenta}.pdf",
                    mime="application/pdf",
                    key=f"dl_pdf_elec_{rid}",
                    use_container_width=True,
                )
        with b2:
            st.button(
                "🗑️ Șterge Raport Electronic",
                key=f"btn_del_elec_{rid}",
                type="secondary",
                use_container_width=True,
                on_click=_sterge_raport_callback,
                args=("electronica", rid, selector_key),
            )


def render_istoric() -> None:
    st.subheader("📜 Istoric")

    flash = st.session_state.pop("hist_flash_msg", None)
    if flash:
        nivel, mesaj = flash
        getattr(st, nivel if nivel in ("success", "warning", "info", "error") else "info")(mesaj)

    firma_id_ctx, firma_ctx, masina_id_ctx, masina_ctx = _rezolva_context_general()
    st.caption(f"Context activ: **{firma_ctx or '-'}** / **{masina_ctx or '-'}**")

    c_filt1, c_filt2 = st.columns([1.2, 2.8])
    with c_filt1:
        sel_status = st.selectbox("Status raport", options=["Toate", *CFG.statusuri_raport], key="hist_sel_status")
    with c_filt2:
        q_text = st.text_input("Căutare rapidă", placeholder="titlu, defect, cod eroare, subansamblu, componentă", key="hist_q_text").strip().lower()

    masini_db = MasiniRepository.get_all() or []
    masini_by_name = {
        _curata_text(m.get("denumire")): m
        for m in masini_db
        if isinstance(m, dict) and _curata_text(m.get("denumire"))
    }
    piese_catalog = sorted({
        _curata_text(p.get("denumire"))
        for p in (PieseRepository.get_all() or [])
        if isinstance(p, dict) and _curata_text(p.get("denumire"))
    })

    _render_sectiune_activitati(
        firma_ctx=firma_ctx,
        masina_ctx=masina_ctx,
        masina_id_ctx=masina_id_ctx,
        masini_by_name=masini_by_name,
        piese_catalog=piese_catalog,
        sel_status=sel_status,
        q_text=q_text,
    )

    _render_sectiune_electronica(
        firma_ctx=firma_ctx,
        firma_id_ctx=firma_id_ctx,
        masina_ctx=masina_ctx,
        masina_id_ctx=masina_id_ctx,
        sel_status=sel_status,
        q_text=q_text,
    )