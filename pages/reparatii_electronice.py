# ------------------------------------------
# ------- pages/reparatii_electronice.py -----
# ------------------------------------------

from datetime import datetime
import json
import logging
import pandas as pd
import streamlit as st

from repositories.documentatie_repository import DocumentatieRepository
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.piese_repository import (
    PieseRepository,
    _normalizeaza_stare_comanda,
    normalizeaza_text_compact,
)
from repositories.reparatii_electronice_repository import ReparatiiElectroniceRepository
from repositories.setari_repository import SetariRepository
from services.pdf_service import genereaza_pdf_electronic
from utils.context_selectie import get_context_activ
from utils.draft_state import init_draft, lega_camp, reset_draft, sync_camp

logger = logging.getLogger(__name__)

OPT_FIRMA_IMPLICIT = "-- Alege firma --"
OPT_MASINA_IMPLICIT = "General / Fără mașină"

OPT_STARI_FINALE = ["În lucru / Diagnosticare", "Funcțional", "Nefuncțional", "Înlocuit complet"]
OPT_STARI_COMP = ["Inlocuita", "Necesara", "Reparata", "Masurata/OK"]

COL_COMP_DEN = "Componenta / Cod / Parametri"
COL_COMP_CANT = "Cantitate"
COL_COMP_STARE = "Stare"
COL_COMP_STATUS = "Status_date"
COLS_COMP_EDITOR = [COL_COMP_DEN, COL_COMP_CANT, COL_COMP_STARE, COL_COMP_STATUS]

MAX_LEN_DREAPTA = 30
CAMPURI_DREAPTA_30 = {"stare_finala", "tehnician", "verificator"}


def _limita_30(val) -> str:
    return str(val or "")[:MAX_LEN_DREAPTA]


def _normalizeaza_cantitate(val, implicit: float = 1.0) -> float:
    try:
        cant = float(val)
        return cant if cant > 0 else implicit
    except (TypeError, ValueError):
        return implicit


@st.cache_data(ttl=60, show_spinner=False)
def _get_setari_cached() -> dict:
    return SetariRepository.get_setari() or {}


@st.cache_data(ttl=30, show_spinner=False)
def _get_firme_cached() -> list[dict]:
    return FirmeRepository.get_all() or []


@st.cache_data(ttl=30, show_spinner=False)
def _get_masini_by_firma_cached(firma_id) -> list[dict]:
    if firma_id is None:
        return []
    return MasiniRepository.get_by_firma(firma_id) or []


@st.cache_data(ttl=30, show_spinner=False)
def _get_piese_detaliate_cached() -> list[dict]:
    piese = PieseRepository.get_all() or []
    return [p for p in piese if isinstance(p, dict) and normalizeaza_text_compact(p.get("denumire"))]


def _cauta_docs_electronice(termen: str, masina_id=None) -> list[dict]:
    q = str(termen or "").strip().lower()
    try:
        toate_doc = DocumentatieRepository.get_all() or []
    except Exception:
        return []

    rezultate = []
    for d in toate_doc:
        d_mid = d.get("masina_id")
        if masina_id is not None and d_mid not in (None, masina_id):
            continue
        blob = " ".join([
            str(d.get("tag_sectiune") or ""),
            str(d.get("categorie") or ""),
            str(d.get("titlu") or ""),
            str(d.get("tip_sistem") or ""),
            str(d.get("coduri_eroare_hmi") or ""),
            str(d.get("coduri_eroare_driver") or ""),
            str(d.get("interval_pagini") or ""),
            str(d.get("piese_necesare") or ""),
            str(d.get("text_indexat") or ""),
        ]).lower()
        if not q or q in blob:
            rezultate.append(d)
    return rezultate[:6]


def _formateaza_componente_index(comp_lista: list[dict]) -> str:
    if not comp_lista:
        return ""
    parti = []
    for c in comp_lista:
        if not isinstance(c, dict):
            continue
        den = normalizeaza_text_compact(c.get(COL_COMP_DEN))
        if not den:
            continue
        cant = _normalizeaza_cantitate(c.get(COL_COMP_CANT), 1.0)
        cant_txt = f" x{cant:g}" if cant != 1.0 else ""
        stare_c = normalizeaza_text_compact(c.get(COL_COMP_STARE))
        detalii = f"{cant_txt} ({stare_c})" if stare_c else cant_txt
        parti.append(f"{den}{detalii}")
    return ", ".join(parti)


def _normalizare_df_comp(df_raw) -> pd.DataFrame:
    if not isinstance(df_raw, pd.DataFrame) or df_raw.empty:
        return pd.DataFrame(columns=COLS_COMP_EDITOR)
    df = df_raw.copy()
    for col in COLS_COMP_EDITOR:
        if col not in df.columns:
            if col == COL_COMP_CANT:
                df[col] = 1.0
            elif col == COL_COMP_STARE:
                df[col] = OPT_STARI_COMP[0]
            elif col == COL_COMP_STATUS:
                df[col] = "Complet"
            else:
                df[col] = ""
    return df[COLS_COMP_EDITOR]


def _parseaza_componente_json(raw_comp) -> list[dict]:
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

    normalizate = []
    for r in raw_list:
        den = normalizeaza_text_compact(r.get(COL_COMP_DEN))
        if not den:
            continue
        stare = normalizeaza_text_compact(r.get(COL_COMP_STARE)) or OPT_STARI_COMP[0]
        if stare not in OPT_STARI_COMP:
            stare = OPT_STARI_COMP[0]
        status_d = str(r.get(COL_COMP_STATUS) or "Complet").strip() or "Complet"
        normalizate.append({
            COL_COMP_DEN: den,
            COL_COMP_CANT: _normalizeaza_cantitate(r.get(COL_COMP_CANT), 1.0),
            COL_COMP_STARE: stare,
            COL_COMP_STATUS: status_d,
        })
    return normalizate


def sincronizeaza_componente_in_piese_generale(
    componente_list: list[dict],
    masina_nume: str = "General",
    subansamblu_electronic: str = "",
    sursa_info: str = "",
) -> int:
    """Introduce în catalogul unic `piese` componentele din reparațiile electronice în batch."""
    if not componente_list:
        return 0

    masina_curata = normalizeaza_text_compact(masina_nume) or "General"
    subansamblu_curat = normalizeaza_text_compact(subansamblu_electronic)
    batch_payload: list[dict] = []

    for comp in componente_list:
        if not isinstance(comp, dict):
            continue
        den = normalizeaza_text_compact(
            comp.get(COL_COMP_DEN) or comp.get("Componenta") or comp.get("denumire")
        )
        if not den:
            continue

        cod = normalizeaza_text_compact(comp.get("Cod") or comp.get("cod_producator"))
        prop = normalizeaza_text_compact(comp.get("Parametri") or comp.get("Proprietati") or comp.get("Observatii"))
        status_d = normalizeaza_text_compact(comp.get(COL_COMP_STATUS))
        cant = _normalizeaza_cantitate(comp.get(COL_COMP_CANT), 1.0)
        stare = _normalizeaza_stare_comanda(comp.get(COL_COMP_STARE) or comp.get("stare_comandata") or "De căutat")

        detalii_lista = [p for p in [prop, f"Cantitate: {cant:g}", status_d, sursa_info] if p]
        batch_payload.append({
            "denumire": den,
            "cod_producator": cod,
            "cod_comercial": cod,
            "masina_montaj": masina_curata,
            "subansamblu": subansamblu_curat,
            "parametri": " | ".join(detalii_lista),
            "pret_achizitie": 0.0,
            "valuta_achizitie": "RON",
            "termen_livrare": "1",
            "stare_comandata": stare,
        })

    return PieseRepository.upsert_batch(batch_payload)


def _defaults_electronice(tehnician_def: str) -> dict:
    return {
        "sel_firma": OPT_FIRMA_IMPLICIT,
        "apartenenta_masina": False,
        "sel_masina": OPT_MASINA_IMPLICIT,
        "piesa_subansamblu": "",
        "defect_reclamat": "",
        "stare_finala": _limita_30(OPT_STARI_FINALE[0]),
        "tehnician": _limita_30(tehnician_def),
        "verificator": _limita_30("Client"),
        "ultima_firma": OPT_FIRMA_IMPLICIT,
    }


def _init_sau_reseteaza_el_draft(tehnician_def: str) -> None:
    st.session_state["el_editing_id"] = None
    st.session_state["el_editing_meta"] = {}
    reset_draft("el_draft", _defaults_electronice(tehnician_def), "el_cnt")
    st.session_state["df_comp_editor"] = pd.DataFrame(columns=COLS_COMP_EDITOR)
    st.session_state["el_editor_counter"] = st.session_state.get("el_editor_counter", 0) + 1
    st.session_state["electrice_salvat"] = False
    st.session_state["el_a_fost_editare"] = False
    st.session_state["electrice_pdf"] = None
    st.session_state["electrice_id"] = None


def _incarca_fisa_in_editor(fisa: dict, tehnician_def: str) -> None:
    comp_lista = _parseaza_componente_json(fisa.get("componente_json"))
    are_masina = bool(fisa.get("masina_id")) or (
        bool(fisa.get("masina_nume")) and str(fisa.get("masina_nume")).strip() != OPT_MASINA_IMPLICIT
    )
    stare_db = _limita_30(fisa.get("stare_finala") or OPT_STARI_FINALE[0]).strip()
    if stare_db and stare_db not in OPT_STARI_FINALE:
        OPT_STARI_FINALE.append(stare_db)

    st.session_state["el_editing_id"] = fisa.get("id")
    st.session_state["el_editing_meta"] = {
        "firma_id": fisa.get("firma_id"),
        "masina_id": fisa.get("masina_id"),
        "firma_nume": fisa.get("firma_nume") or "",
        "masina_nume": fisa.get("masina_nume") or OPT_MASINA_IMPLICIT,
        "data_creare": fisa.get("data_creare") or datetime.now(),
    }
    draft_nou = {
        "sel_firma": fisa.get("firma_nume") or OPT_FIRMA_IMPLICIT,
        "apartenenta_masina": are_masina,
        "sel_masina": fisa.get("masina_nume") or OPT_MASINA_IMPLICIT,
        "piesa_subansamblu": str(fisa.get("piesa_subansamblu") or ""),
        "defect_reclamat": str(fisa.get("defect_reclamat") or ""),
        "stare_finala": stare_db or OPT_STARI_FINALE[0],
        "tehnician": _limita_30(fisa.get("tehnician") or tehnician_def),
        "verificator": _limita_30(fisa.get("verificator") or "Client"),
        "ultima_firma": fisa.get("firma_nume") or OPT_FIRMA_IMPLICIT,
    }
    reset_draft("el_draft", draft_nou, "el_cnt")
    st.session_state["df_comp_editor"] = (
        pd.DataFrame(comp_lista, columns=COLS_COMP_EDITOR)
        if comp_lista
        else pd.DataFrame(columns=COLS_COMP_EDITOR)
    )
    st.session_state["el_editor_counter"] = st.session_state.get("el_editor_counter", 0) + 1
    st.session_state["electrice_salvat"] = False


@st.dialog("🧩 Componente electronice", width="large")
def _dialog_componente_electronice(editable: bool = True) -> None:
    base_df = _normalizare_df_comp(st.session_state.get("df_comp_editor"))
    catalog = _get_piese_detaliate_cached()

    if editable:
        mod_adaugare = st.radio(
            "Mod adăugare componentă",
            options=["Din catalogul de piese", "Date parțiale (de completat la birou)"],
            horizontal=True,
            key="dlg_el_comp_mod",
        )

        if mod_adaugare == "Din catalogul de piese":
            if not catalog:
                st.info("Catalogul de piese este gol. Poți folosi **Date parțiale (de completat la birou)**.")
            else:
                q = st.text_input("Filtrează după denumire / cod", key="dlg_el_comp_filter").strip().lower()
                filtrate = [
                    p for p in catalog
                    if not q or q in " ".join(str(p.get(k) or "") for k in ("denumire", "cod", "cod_producator", "parametri")).lower()
                ]
                if not filtrate:
                    st.caption("Nicio componentă nu corespunde filtrului.")
                else:
                    etichete = []
                    for p in filtrate[:100]:
                        den = str(p.get("denumire") or "").strip()
                        cod = str(p.get("cod") or p.get("cod_producator") or "").strip()
                        etichete.append(f"{den} [{cod}]" if cod else den)

                    c1, c2, c3 = st.columns([3.0, 1.0, 1.3])
                    with c1:
                        idx_p = st.selectbox(
                            "Alege componenta",
                            options=list(range(len(filtrate))),
                            format_func=lambda i: etichete[i],
                            key="dlg_el_comp_idx",
                        )
                    with c2:
                        cant_cat = st.number_input("Cantitate", min_value=0.01, value=1.0, step=1.0, key="dlg_el_comp_cant")
                    with c3:
                        stare_cat = st.selectbox("Stare", options=OPT_STARI_COMP, key="dlg_el_comp_stare")

                    piesa_obj = filtrate[idx_p]
                    cod_cat = str(piesa_obj.get("cod") or piesa_obj.get("cod_producator") or "").strip()
                    den_cat = str(piesa_obj.get("denumire") or "").strip()
                    comp_txt = f"{den_cat} [{cod_cat}]" if cod_cat else den_cat

                    if st.button("➕ Adaugă din catalog", use_container_width=True, key="dlg_el_btn_add_cat"):
                        row_nou = {
                            COL_COMP_DEN: comp_txt,
                            COL_COMP_CANT: _normalizeaza_cantitate(cant_cat, 1.0),
                            COL_COMP_STARE: stare_cat,
                            COL_COMP_STATUS: "Complet",
                        }
                        st.session_state["df_comp_editor"] = pd.concat(
                            [base_df, pd.DataFrame([row_nou])],
                            ignore_index=True,
                        )
                        st.session_state["el_editor_counter"] = st.session_state.get("el_editor_counter", 0) + 1
                        st.rerun()
        else:
            c1, c2 = st.columns([2.5, 1.5])
            with c1:
                den_part = st.text_input(
                    "Componentă / reper parțial *",
                    placeholder="ex: IGBT modul / condensator 400V",
                    key="dlg_el_part_den",
                )
            with c2:
                cod_part = st.text_input(
                    "Cod / notă rapidă (opțional)",
                    placeholder="ex: din poză / măsurătoare",
                    key="dlg_el_part_cod",
                )
            c3, c4 = st.columns([1.0, 1.5])
            with c3:
                cant_part = st.number_input("Cantitate", min_value=0.01, value=1.0, step=1.0, key="dlg_el_part_cant")
            with c4:
                stare_part = st.selectbox("Stare", options=OPT_STARI_COMP, key="dlg_el_part_stare")
            bifa_birou = st.checkbox(
                "Marchează pentru completare ulterioară la birou",
                value=True,
                key="dlg_el_part_birou",
            )
            if st.button("➕ Adaugă componentă parțială", use_container_width=True, key="dlg_el_btn_add_part"):
                if not den_part.strip():
                    st.warning("Introdu măcar o denumire sau un reper.")
                else:
                    comp_txt = den_part.strip()
                    if cod_part.strip():
                        comp_txt = f"{comp_txt} ({cod_part.strip()})"
                    row_nou = {
                        COL_COMP_DEN: comp_txt,
                        COL_COMP_CANT: _normalizeaza_cantitate(cant_part, 1.0),
                        COL_COMP_STARE: stare_part,
                        COL_COMP_STATUS: "De completat la birou" if bifa_birou else "Complet",
                    }
                    st.session_state["df_comp_editor"] = pd.concat(
                        [base_df, pd.DataFrame([row_nou])],
                        ignore_index=True,
                    )
                    st.session_state["el_editor_counter"] = st.session_state.get("el_editor_counter", 0) + 1
                    st.rerun()

        st.markdown("---")

    edited = st.data_editor(
        base_df,
        num_rows="dynamic" if editable else "fixed",
        disabled=not editable,
        column_config={
            COL_COMP_DEN: st.column_config.TextColumn("Componentă / Cod / Parametri", required=True),
            COL_COMP_CANT: st.column_config.NumberColumn("Cantitate", min_value=0.01, step=1.0, format="%.2f", default=1.0),
            COL_COMP_STARE: st.column_config.SelectboxColumn("Stare", options=OPT_STARI_COMP, default=OPT_STARI_COMP[0]),
            COL_COMP_STATUS: st.column_config.SelectboxColumn("Status date", options=["Complet", "De completat la birou"], default="Complet"),
        },
        use_container_width=True,
        key=f"dlg_el_comp_editor_{st.session_state.get('el_editor_counter', 0)}",
    )
    if editable and st.button("💾 Salvează componentele", type="primary", use_container_width=True):
        st.session_state["df_comp_editor"] = _normalizare_df_comp(edited)
        st.rerun()


def render_reparatii_electronice() -> None:
    st.subheader("⚡ Gestiune Reparații Electronice & Mecatronice")

    if toast_msg := st.session_state.pop("_el_toast_msg", None):
        st.toast(toast_msg)

    setari_el = _get_setari_cached()
    tehnician_def_el = _limita_30(setari_el.get("tehnician_implicit") or "Tehnician Nexus")

    init_draft("el_draft", _defaults_electronice(tehnician_def_el), "el_cnt")
    st.session_state.setdefault("electrice_salvat", False)
    st.session_state.setdefault("electrice_pdf", None)
    st.session_state.setdefault("electrice_id", None)
    st.session_state.setdefault("el_editing_id", None)
    st.session_state.setdefault("el_editing_meta", {})

    draft = st.session_state["el_draft"]
    editing_id = st.session_state.get("el_editing_id")

    firme_db = _get_firme_cached()
    firme_dict = {f["nume_firma"]: f for f in firme_db if isinstance(f, dict) and f.get("nume_firma")}
    if not firme_dict:
        st.warning("⚠️ Adăugați mai întâi cel puțin o firmă.")
        return

    if st.session_state["electrice_salvat"]:
        actiune_msg = "actualizată" if st.session_state.get("el_a_fost_editare") else "salvată"
        st.success(f"✅ Fișa de reparație electronică #{st.session_state['electrice_id']} a fost {actiune_msg} cu succes!")
        if st.session_state.pop("el_solutie_indexata_flash", False):
            st.info("📚 Reparația / componentele au fost salvate și în indexul de documentație (`[SOL]`).")
        c_pdf, c_nou = st.columns([1.6, 1.4])
        with c_pdf:
            if st.session_state["electrice_pdf"]:
                st.download_button(
                    label="📥 Descarcă Raport PDF Reparație Electronică",
                    data=st.session_state["electrice_pdf"],
                    file_name=f"Raport_Electronic_{st.session_state['electrice_id']}.pdf",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                )
        with c_nou:
            if st.button("➕ Adaugă altă reparație electronică", use_container_width=True):
                _init_sau_reseteaza_el_draft(tehnician_def_el)
                st.rerun()
        return

    ctx_firma, ctx_firma_id, ctx_masina, ctx_masina_id, _ = get_context_activ()

    firma_obj = None
    if ctx_firma_id is not None:
        firma_obj = next((f for f in firme_db if isinstance(f, dict) and f.get("id") == ctx_firma_id), None)
    if firma_obj is None and ctx_firma:
        ctx_f_norm = ctx_firma.strip().lower()
        firma_obj = next(
            (f for f in firme_db if isinstance(f, dict) and str(f.get("nume_firma") or "").strip().lower() == ctx_f_norm),
            None,
        )
    if firma_obj is None and editing_id is not None:
        meta_f = st.session_state.get("el_editing_meta", {}).get("firma_nume")
        if meta_f and meta_f in firme_dict:
            firma_obj = firme_dict[meta_f]

    if not firma_obj:
        st.info("ℹ️ Selectează o firmă din **Bara de context globală** de sus pentru a completa fișa electronică.")
        return

    sel_firma = str(firma_obj.get("nume_firma") or "").strip()
    masini_db = _get_masini_by_firma_cached(firma_obj.get("id"))

    match_masina = None
    if ctx_masina_id is not None:
        match_masina = next((m for m in masini_db if isinstance(m, dict) and m.get("id") == ctx_masina_id), None)
    if match_masina is None and ctx_masina:
        ctx_m_norm = ctx_masina.strip().lower()
        match_masina = next(
            (m for m in masini_db if isinstance(m, dict) and str(m.get("denumire") or "").strip().lower() == ctx_m_norm),
            None,
        )

    if match_masina:
        sel_masina = str(match_masina.get("denumire") or OPT_MASINA_IMPLICIT).strip()
        masina_obj_id = match_masina.get("id")
        apartenenta_masina = True
    elif editing_id is not None:
        meta_el = st.session_state.get("el_editing_meta", {})
        sel_masina = str(meta_el.get("masina_nume") or OPT_MASINA_IMPLICIT).strip()
        masina_obj_id = meta_el.get("masina_id")
        apartenenta_masina = bool(masina_obj_id) or (sel_masina != OPT_MASINA_IMPLICIT)
    else:
        sel_masina = OPT_MASINA_IMPLICIT
        masina_obj_id = None
        apartenenta_masina = False

    if editing_id is None and draft.get("ultima_firma") != sel_firma:
        draft["ultima_firma"] = sel_firma
        verif_nou = _limita_30(firma_obj.get("nume_persoana") or firma_obj.get("persoana_contact") or "Client")
        draft["verificator"] = verif_nou

    top_e1, top_e2 = st.columns([4, 1], vertical_alignment="center")
    with top_e1:
        prefix_edit = f"Editare Fișa #{editing_id} | " if editing_id is not None else ""
        st.caption(f"{prefix_edit}Firmă: **{sel_firma}** | Utilaj: **{sel_masina}**")
    with top_e2:
        if st.button("❌ Anulare Fișă", key="btn_anulare_el_top", use_container_width=True):
            _init_sau_reseteaza_el_draft(tehnician_def_el)
            st.session_state["_el_toast_msg"] = "🗑️ Datele fișei electronice au fost resetate."
            st.rerun()

    k_piesa, _ = lega_camp("el_draft", "piesa_subansamblu", "", "el", "el_cnt")
    k_stare, _ = lega_camp("el_draft", "stare_finala", _limita_30(OPT_STARI_FINALE[0]), "el", "el_cnt", transform=_limita_30)
    k_tehn, _ = lega_camp("el_draft", "tehnician", tehnician_def_el, "el", "el_cnt", transform=_limita_30)
    k_verif, _ = lega_camp("el_draft", "verificator", "Client", "el", "el_cnt", transform=_limita_30)

    c1, c2 = st.columns([2.35, 1.0])
    with c1:
        piesa_subansamblu = st.text_input(
            "Piesă sau Subansamblu Electronic (ex: Placă de bază CNC, Invertor, Unitate comandă)",
            key=k_piesa,
            on_change=sync_camp,
            args=("el_draft", k_piesa, "piesa_subansamblu"),
        )
        t_det, t_doc = st.tabs(["📋 Defect & Jurnal", "📚 Index GDrive"])
        with t_det:
            k_defect, _ = lega_camp("el_draft", "defect_reclamat", "", "el", "el_cnt")
            defect_reclamat = st.text_area(
                "Defect Reclamat & Jurnal Intervenție / Etape",
                height=300,
                key=k_defect,
                on_change=sync_camp,
                args=("el_draft", k_defect, "defect_reclamat"),
            )
        with t_doc:
            termen_sugerat = str(piesa_subansamblu or draft.get("defect_reclamat") or "").strip()
            q_el_doc = st.text_input(
                "Filtru rapid în indexul de documentație",
                value=termen_sugerat,
                placeholder="ex: invertor, IGBT, AL.24, 414, pinout...",
                key="el_quick_doc_search",
            )
            docs_el = _cauta_docs_electronice(q_el_doc, masina_id=masina_obj_id)
            if docs_el:
                for d in docs_el:
                    hmi_d = str(d.get("coduri_eroare_hmi") or "").strip()
                    drv_d = str(d.get("coduri_eroare_driver") or "").strip()
                    pag_d = str(d.get("interval_pagini") or "").strip()
                    st.markdown(
                        f"- **{d.get('tag_sectiune') or '[ERR]'} {d.get('titlu')}**"
                        + (f" — HMI: `{hmi_d}`" if hmi_d else "")
                        + (f" — Driver/VFD: `{drv_d}`" if drv_d else "")
                        + (f" — Pagini: `{pag_d}`" if pag_d else "")
                        + (f" — [Google Drive]({d.get('gdrive_url')})" if d.get("gdrive_url") else "")
                    )
            else:
                st.caption("Nu s-au găsit înregistrări în index pentru filtrul curent.")
    with c2:
        stare_options = list(OPT_STARI_FINALE)
        stare_draft = _limita_30(st.session_state.get(k_stare) or draft.get("stare_finala") or stare_options[0])
        if stare_draft not in stare_options:
            stare_options.append(stare_draft)
        stare_finala = _limita_30(
            st.selectbox(
                "Stare Reparație (max 30 caractere)",
                options=stare_options,
                key=k_stare,
                on_change=sync_camp,
                args=("el_draft", k_stare, "stare_finala"),
            )
        )
        tehnician = _limita_30(
            st.text_input(
                "Tehnician Electronică (max 30 caractere)",
                max_chars=MAX_LEN_DREAPTA,
                key=k_tehn,
                on_change=sync_camp,
                args=("el_draft", k_tehn, "tehnician"),
            )
        )
        verificator = _limita_30(
            st.text_input(
                "Verificat de (max 30 caractere)",
                max_chars=MAX_LEN_DREAPTA,
                key=k_verif,
                on_change=sync_camp,
                args=("el_draft", k_verif, "verificator"),
            )
        )

    df_comp = _normalizare_df_comp(st.session_state.get("df_comp_editor"))
    nr_incomplete_comp = int((df_comp[COL_COMP_STATUS] == "De completat la birou").sum()) if not df_comp.empty else 0

    salveaza_in_index_el = st.checkbox(
        "💾 Salvează reparația și componentele în Indexul de Documentație (`[SOL]`) la finalizare",
        value=False,
        key="el_save_to_doc_sol",
    )

    label_btn_save = (
        f"💾 Actualizează Fișa Electronică #{editing_id}"
        if editing_id is not None
        else "💾 Salvează Fișa Electronică"
    )
    be1, be2, be3 = st.columns([1.3, 2.1, 0.9])
    with be1:
        lbl_comp = f"🧩 Componente ({len(df_comp)})" + (f" · {nr_incomplete_comp} la birou" if nr_incomplete_comp else "")
        if st.button(lbl_comp, use_container_width=True):
            _dialog_componente_electronice(editable=True)
    with be2:
        salveaza_el = st.button(label_btn_save, type="primary", use_container_width=True)
    with be3:
        if st.button("❌ Anulare Fișă", key="btn_anulare_el_jos", use_container_width=True):
            _init_sau_reseteaza_el_draft(tehnician_def_el)
            st.rerun()

    if salveaza_el:
        piesa_cur = str(st.session_state.get(k_piesa, piesa_subansamblu) or "").strip()
        defect_cur = str(st.session_state.get(k_defect, defect_reclamat) or "")
        stare_finala_cur = _limita_30(st.session_state.get(k_stare, stare_finala))
        tehnician_cur = _limita_30(st.session_state.get(k_tehn, tehnician))
        verificator_cur = _limita_30(st.session_state.get(k_verif, verificator))

        if not piesa_cur:
            st.error("Completați denumirea piesei sau subansamblului.")
        else:
            df_comp_cur = _normalizare_df_comp(st.session_state.get("df_comp_editor")).dropna(subset=[COL_COMP_DEN]).copy()
            componente_valide = []
            for _, r_c in df_comp_cur.iterrows():
                den_c = normalizeaza_text_compact(r_c.get(COL_COMP_DEN))
                if not den_c:
                    continue
                stare_c = str(r_c.get(COL_COMP_STARE) or OPT_STARI_COMP[0]).strip()
                if stare_c not in OPT_STARI_COMP:
                    stare_c = OPT_STARI_COMP[0]
                status_c = str(r_c.get(COL_COMP_STATUS) or "Complet").strip() or "Complet"
                componente_valide.append({
                    COL_COMP_DEN: den_c,
                    COL_COMP_CANT: _normalizeaza_cantitate(r_c.get(COL_COMP_CANT), 1.0),
                    COL_COMP_STARE: stare_c,
                    COL_COMP_STATUS: status_c,
                })

            payload = {
                "firma_id": firma_obj["id"],
                "masina_id": masina_obj_id,
                "firma_nume": sel_firma,
                "masina_nume": sel_masina,
                "piesa_subansamblu": piesa_cur,
                "defect_reclamat": defect_cur,
                "componente_json": componente_valide,
                "stare_finala": stare_finala_cur,
                "tehnician": tehnician_cur,
                "verificator": verificator_cur,
            }

            if editing_id is not None:
                ReparatiiElectroniceRepository.update(editing_id, payload)
                rid = editing_id
                a_fost_editare = True
            else:
                rid = ReparatiiElectroniceRepository.insert(payload)
                a_fost_editare = False

            if rid:
                masina_tinta_el = sel_masina if apartenenta_masina else "General"
                sincronizeaza_componente_in_piese_generale(
                    componente_valide,
                    masina_nume=masina_tinta_el,
                    subansamblu_electronic=piesa_cur,
                    sursa_info=f"Reparație electronică #{rid} — {sel_firma}",
                )
                if salveaza_in_index_el:
                    try:
                        comp_txt = _formateaza_componente_index(componente_valide)
                        parti_doc = []
                        if defect_cur.strip():
                            parti_doc.append(f"Defect reclamat: {defect_cur.strip()}")
                        parti_doc.append(f"Stare finală: {stare_finala_cur}")
                        if comp_txt:
                            parti_doc.append(f"Piese necesare: {comp_txt}")

                        DocumentatieRepository.insert({
                            "firma_id": firma_obj["id"],
                            "masina_id": masina_obj_id,
                            "categorie": "CNC",
                            "tip_sistem": piesa_cur,
                            "titlu": f"{piesa_cur} ({sel_masina}) — {stare_finala_cur}",
                            "gdrive_file_id": "",
                            "gdrive_url": "",
                            "tip_fisier": "doc",
                            "tag_sectiune": "[SOL]",
                            "interval_pagini": "",
                            "coduri_eroare_hmi": "",
                            "coduri_eroare_driver": "",
                            "piese_necesare": comp_txt,
                            "text_indexat": "\n".join(parti_doc),
                        })
                        st.session_state["el_solutie_indexata_flash"] = True
                    except Exception:
                        pass

                pdf_bytes = genereaza_pdf_electronic({
                    "id": rid,
                    "client": sel_firma,
                    "masina": sel_masina,
                    "piesa_subansamblu": piesa_cur,
                    "defect_reclamat": defect_cur,
                    "componente_json": componente_valide,
                    "stare_finala": stare_finala_cur,
                    "tehnician": tehnician_cur,
                    "verificator": verificator_cur,
                    "data": datetime.now(),
                })

                _init_sau_reseteaza_el_draft(tehnician_def_el)
                st.session_state["electrice_id"] = rid
                st.session_state["electrice_pdf"] = pdf_bytes
                st.session_state["el_a_fost_editare"] = a_fost_editare
                st.session_state["electrice_salvat"] = True
                st.rerun()

    st.markdown("---")
    st.subheader("📂 Istoric Fișe Reparații Electronice (Continuare & Editare)")

    are_masina_in_ctx = bool(match_masina)
    mod_filtru_ctx = st.radio(
        "Mod filtrare istoric",
        options=(
            ["Context actual (Firmă + Utilaj)", "Doar firma din context", "Toate fișele"]
            if are_masina_in_ctx
            else ["Firma din context", "Toate fișele"]
        ),
        horizontal=True,
        key="el_hist_mod_ctx",
    )

    fh1, fh2 = st.columns([2, 3], vertical_alignment="bottom")
    with fh1:
        default_firma_hist = (
            sel_firma
            if mod_filtru_ctx != "Toate fișele" and sel_firma in firme_dict
            else "Toate firmele"
        )
        opts_firma_hist = ["Toate firmele"] + list(firme_dict.keys())
        idx_firma_hist = opts_firma_hist.index(default_firma_hist) if default_firma_hist in opts_firma_hist else 0
        filtru_firma_el = st.selectbox(
            "Filtrează istoric după firmă",
            options=opts_firma_hist,
            index=idx_firma_hist,
            disabled=(mod_filtru_ctx != "Toate fișele"),
            key="el_hist_filtru_firma",
        )
    with fh2:
        filtru_txt_el = st.text_input(
            "Caută după subansamblu, defect sau tehnician",
            placeholder="ex: invertor, PLC, IGBT...",
            key="el_hist_filtru_txt",
        ).strip().lower()

    firma_tinta_id = firma_obj.get("id")
    firma_tinta_norm = sel_firma.strip().lower()
    masina_tinta_id = match_masina.get("id") if match_masina else None
    masina_tinta_norm = sel_masina.strip().lower() if are_masina_in_ctx else ""

    fise_istoric = ReparatiiElectroniceRepository.get_all() or []
    fise_filtrate = []
    for f_row in fise_istoric:
        f_fid = f_row.get("firma_id")
        f_fnorm = str(f_row.get("firma_nume") or "").strip().lower()
        f_mid = f_row.get("masina_id")
        f_mnorm = str(f_row.get("masina_nume") or "").strip().lower()

        if mod_filtru_ctx == "Context actual (Firmă + Utilaj)":
            ok_ctx = (
                (firma_tinta_id is not None and f_fid == firma_tinta_id) or (f_fnorm == firma_tinta_norm)
            ) and (
                (masina_tinta_id is not None and f_mid == masina_tinta_id)
                or (bool(masina_tinta_norm) and f_mnorm == masina_tinta_norm)
            )
        elif mod_filtru_ctx in ("Doar firma din context", "Firma din context"):
            ok_ctx = (firma_tinta_id is not None and f_fid == firma_tinta_id) or (f_fnorm == firma_tinta_norm)
        else:
            ok_ctx = (filtru_firma_el == "Toate firmele") or (f_row.get("firma_nume") == filtru_firma_el)

        blob_f = " ".join(
            str(f_row.get(k) or "")
            for k in (
                "id",
                "firma_nume",
                "masina_nume",
                "piesa_subansamblu",
                "defect_reclamat",
                "tehnician",
                "stare_finala",
            )
        ).lower()
        ok_txt = (not filtru_txt_el) or (filtru_txt_el in blob_f)

        if ok_ctx and ok_txt:
            fise_filtrate.append(f_row)

    if not fise_filtrate:
        st.info("Nu există fișe electronice salvate care să corespundă filtrelor.")
        return

    for f_row in fise_filtrate[:50]:
        fid = f_row.get("id")
        data_str = str(f_row.get("data_creare") or "")[:16]
        stare_f = _limita_30(f_row.get("stare_finala") or "Nespecificat")
        titlu_exp = (
            f"⚡ Fișa #{fid} | {f_row.get('firma_nume') or '-'} | "
            f"{f_row.get('piesa_subansamblu') or '-'} — {stare_f} ({data_str})"
        )
        with st.expander(titlu_exp, expanded=False):
            st.write(f"**Mașină:** {f_row.get('masina_nume') or OPT_MASINA_IMPLICIT}")
            st.write(f"**Tehnician:** {_limita_30(f_row.get('tehnician') or '-')} | **Verificat de:** {_limita_30(f_row.get('verificator') or '-')}")
            st.markdown("**Defect / Note / Etape:**")
            st.text(f_row.get("defect_reclamat") or "-")

            comp_f = _parseaza_componente_json(f_row.get("componente_json"))
            if comp_f:
                st.dataframe(_normalizare_df_comp(pd.DataFrame(comp_f)), use_container_width=True, hide_index=True)
            else:
                st.caption("Fără componente înregistrate.")

            ce_btn1, ce_btn2 = st.columns([2, 1])
            with ce_btn1:
                if st.button("✏️ Editează / Continuă Fișa", key=f"edit_fisa_el_{fid}", type="primary", use_container_width=True):
                    _incarca_fisa_in_editor(f_row, tehnician_def_el)
                    st.rerun()
            with ce_btn2:
                pdf_f = genereaza_pdf_electronic({
                    "id": fid,
                    "client": f_row.get("firma_nume") or "",
                    "masina": f_row.get("masina_nume") or OPT_MASINA_IMPLICIT,
                    "piesa_subansamblu": f_row.get("piesa_subansamblu") or "",
                    "defect_reclamat": f_row.get("defect_reclamat") or "",
                    "componente_json": comp_f,
                    "stare_finala": stare_f,
                    "tehnician": _limita_30(f_row.get("tehnician") or tehnician_def_el),
                    "verificator": _limita_30(f_row.get("verificator") or "Client"),
                    "data": f_row.get("data_creare") or datetime.now(),
                })
                st.download_button(
                    label=f"⬇️ Descarcă PDF #{fid}",
                    data=pdf_f,
                    file_name=f"Raport_Electronic_{fid}.pdf",
                    mime="application/pdf",
                    key=f"dl_pdf_fisa_el_{fid}",
                    use_container_width=True,
                )