# -----------------------------------------
# ----pages/oferte.py
# -----------------------------------------

import binascii
from datetime import date, datetime
import json
from typing import Any

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from streamlit_drawable_canvas import st_canvas

from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.oferte_repository import OferteRepository
from repositories.piese_repository import PieseRepository
from repositories.tarife_repository import TarifeRepository
from services.oferte_calculator import (
    calculeaza_oferta,
    construieste_nume_fisier_oferta,
    construieste_payload_pdf,
    extrage_adaos_firma,
    extrage_semnatura_png_bytes,
    fetch_curs_bnr_live,
    parseaza_moneda_um,
    valideaza_si_calculeaza_piesa,
)
from services.oferte_constants import (
    CANVAS_BG_COLOR,
    CANVAS_FILL_COLOR,
    CANVAS_HEIGHT,
    CANVAS_STROKE_COLOR,
    CANVAS_STROKE_WIDTH,
    CANVAS_WIDTH,
    COLS_OFERTA,
    CURS_CACHE_TTL_SEC,
    DATE_PAGINA_CACHE_TTL_SEC,
    FRAZE_SUBSOL_OFERTA,
    ISTORIC_OFERTE_LIMIT,
    LBL_OFERTA_NOUA,
    MONEDA_IMPLICITA,
    MONEDE_DISPONIBILE,
    NUME_FISIER_PDF_IMPLICIT,
    OPT_ALEGE_PIESA,
    OPT_ALEGE_TARIF,
    OPT_FARA_MASINA,
    OPT_FARA_NIVEL,
    OPT_OFERTA_NOUA,
    OPT_TOATE_GRILELE,
    STATUS_CIORNA,
    STATUS_PDF_EMISA,
    STATUS_PDF_REVIZUITA,
    STATUS_SALVATA,
    STATUS_TRIMISA,
    UM_IMPLICITA,
)
from services.pdf_service import genereaza_pdf_oferta, get_date_firma_mea
from services.sync_service import salveaza_pdf_oferta_in_gdrive, sync_oferta_in_fundal


def _parse_float_pozitiv(val: Any) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        parsed = float(val)
        return parsed if parsed > 0.0 else None
    except (TypeError, ValueError):
        return None


def _extrage_info_masina(masina_obj: dict[str, Any] | None) -> tuple[str, float | None]:
    if not isinstance(masina_obj, dict):
        return "", None

    locatie = ""
    for col_loc in ("locatie_utilaj", "locatie", "locatie_masina", "punct_lucru", "adresa", "sectie", "hala"):
        val_loc = str(masina_obj.get(col_loc) or "").strip()
        if val_loc:
            locatie = val_loc
            break

    km_masina: float | None = None
    for col_km in ("distanta_km", "km_dus_intors", "km", "distanta"):
        parsed_km = _parse_float_pozitiv(masina_obj.get(col_km))
        if parsed_km is not None:
            km_masina = parsed_km
            break

    return locatie, km_masina


@st.cache_data(ttl=CURS_CACHE_TTL_SEC)
def _get_curs_bnr_cached() -> float | None:
    return fetch_curs_bnr_live()


@st.cache_data(ttl=DATE_PAGINA_CACHE_TTL_SEC)
def _get_date_initiale_pagina() -> tuple[dict[str, dict], list[dict], float]:
    firme_db = FirmeRepository.get_all() or []
    firme_dict = {
        str(f.get("nume_firma") or "").strip(): f
        for f in firme_db
        if str(f.get("nume_firma") or "").strip()
    }
    masini_db = MasiniRepository.get_all() or []
    setari_firma = get_date_firma_mea() or {}
    raw_tva = setari_firma.get("cota_tva")
    cota_tva = float(raw_tva) if raw_tva not in (None, "") else 0.0
    return firme_dict, masini_db, cota_tva


@st.cache_data(ttl=DATE_PAGINA_CACHE_TTL_SEC)
def _get_catalog_piese_indexat() -> dict[str, dict]:
    piese_all = PieseRepository.get_all() or []
    piese_dict: dict[str, dict] = {}
    for p in piese_all:
        den = str(p.get("denumire") or "").strip()
        if not den:
            continue
        cod = str(p.get("cod_producator") or p.get("cod_comercial") or "").strip()
        raw_p = p.get("pret_achizitie")
        mon = str(p.get("valuta_achizitie") or "").strip().upper()
        pret_lbl = f"{float(raw_p):.2f} {mon}".strip() if raw_p not in (None, "") else "preț lipsă"
        eticheta = f"{den}" + (f" [{cod}]" if cod else "") + f" — {pret_lbl}"
        piese_dict[eticheta] = p
    return piese_dict


@st.cache_data(ttl=DATE_PAGINA_CACHE_TTL_SEC)
def _construieste_grile_tarife() -> dict[str, list[dict]]:
    tarife_all = TarifeRepository.get_all() or []
    grile: dict[str, list[dict]] = {}
    for t in tarife_all:
        desc = str(t.get("descriere") or "").strip()
        if not desc:
            continue
        nivel = str(t.get("nivel_grila") or "").strip() or OPT_FARA_NIVEL
        moneda, um = parseaza_moneda_um(t.get("moneda_um") or "")
        grile.setdefault(nivel, []).append(
            {
                "id": t.get("id"),
                "descriere": desc,
                "pret": t.get("pret"),
                "moneda": moneda,
                "um": um,
                "nivel_grila": nivel,
                "moneda_um_raw": str(t.get("moneda_um") or "").strip(),
            }
        )
    return grile


def _init_session_state(cota_tva_implicita: float) -> None:
    defaults = {
        "oferta_linii_lista": [],
        "oferta_2_editor_counter": 0,
        "oferta_curenta_id": None,
        "oferta_status": STATUS_CIORNA,
        "oferta_pdf_bytes": None,
        "oferta_pdf_nume_fisier": NUME_FISIER_PDF_IMPLICIT,
        "oferta_pdf_deschis": False,
        "oferta_2_termen_piesa": "",
        "semnatura_nexus_counter": 0,
        "oferta_2_moneda_oferta": MONEDA_IMPLICITA,
        "oferta_2_disc_pct": 0.0,
        "oferta_2_disc_val": 0.0,
        "oferta_2_tva_pct": cota_tva_implicita,
        "oferta_msg_info": None,
        "oferta_2_locatie_interventie": "",
        "oferta_2_last_masina_loc_sync": None,
        "oferta_2_observatii": "",
        "oferta_2_fraze_selectate": [],
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)


def _sincronizeaza_linii_din_editor() -> list[dict]:
    """Aplică editările făcute direct în st.data_editor peste lista de linii din session_state."""
    linii = [dict(r) for r in st.session_state.get("oferta_linii_lista", [])]
    counter = st.session_state.get("oferta_2_editor_counter", 0)
    state_ed = st.session_state.get(f"oferta_2_data_editor_{counter}")

    if not isinstance(state_ed, dict):
        return linii

    for idx_str, changes in (state_ed.get("edited_rows") or {}).items():
        try:
            idx = int(idx_str)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(linii) and isinstance(changes, dict):
            linii[idx].update(changes)

    deleted_indices = sorted(
        [int(i) for i in (state_ed.get("deleted_rows") or []) if str(i).isdigit()],
        reverse=True,
    )
    for idx in deleted_indices:
        if 0 <= idx < len(linii):
            linii.pop(idx)

    for added_row in state_ed.get("added_rows") or []:
        if isinstance(added_row, dict) and any(v not in (None, "") for v in added_row.values()):
            nou = {col: (0.0 if col == "Discount (%)" else "") for col in COLS_OFERTA}
            nou.update(added_row)
            nou["Ordine"] = len(linii) + 1
            linii.append(nou)

    st.session_state["oferta_linii_lista"] = linii
    return linii


def _adauga_linie_prin_callback(linie_noua: dict) -> None:
    linii = _sincronizeaza_linii_din_editor()
    linie_noua["Ordine"] = len(linii) + 1
    linii.append(linie_noua)
    st.session_state["oferta_linii_lista"] = linii
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1


# --- CALLBACK-URI PENTRU ELIMINAREA COMPLETĂ A st.rerun() ---

def _cb_actualizeaza_curs_bnr() -> None:
    _get_curs_bnr_cached.clear()
    curs_nou = _get_curs_bnr_cached()
    if curs_nou and curs_nou > 0:
        st.session_state["oferta_2_curs_valutar"] = float(curs_nou)
        st.session_state["oferta_msg_info"] = ("success", f"✅ Curs BNR actualizat: 1 EUR = {curs_nou:.4f} RON")
    else:
        st.session_state["oferta_msg_info"] = (
            "warning",
            "⚠️ Nu s-a putut prelua cursul BNR online. Poți introduce cursul manual.",
        )


def _cb_insereaza_fraze_subsol() -> None:
    selectate = st.session_state.get("oferta_2_fraze_selectate") or []
    if not selectate:
        st.session_state["oferta_msg_info"] = ("warning", "⚠️ Selectează mai întâi cel puțin o frază din listă.")
        return

    curent = str(st.session_state.get("oferta_2_observatii") or "").strip()
    linii_existente = [l.strip() for l in curent.splitlines() if l.strip()]
    adaugate = 0
    for fraza in selectate:
        f_curata = str(fraza).strip()
        if f_curata and f_curata not in linii_existente:
            linii_existente.append(f_curata)
            adaugate += 1

    st.session_state["oferta_2_observatii"] = "\n".join(linii_existente)
    st.session_state["oferta_2_fraze_selectate"] = []
    if adaugate:
        st.session_state["oferta_msg_info"] = ("success", f"✅ Au fost adăugate {adaugate} fraze la subsol.")
    else:
        st.session_state["oferta_msg_info"] = ("info", "ℹ️ Frazele selectate există deja în mențiunile de subsol.")


def _cb_goleste_observatii() -> None:
    st.session_state["oferta_2_observatii"] = ""
    st.session_state["oferta_2_fraze_selectate"] = []


def _cb_incarca_oferta_selectata(opt_masini_valide: list[str]) -> None:
    sel_oid = st.session_state.get("oferta_select_incarcare_db", OPT_OFERTA_NOUA)
    if sel_oid == OPT_OFERTA_NOUA:
        st.session_state["oferta_curenta_id"] = None
        st.session_state["oferta_status"] = STATUS_CIORNA
        st.session_state["oferta_linii_lista"] = []
        st.session_state["oferta_pdf_bytes"] = None
        st.session_state["oferta_pdf_deschis"] = False
        st.session_state["oferta_2_disc_pct"] = 0.0
        st.session_state["oferta_2_disc_val"] = 0.0
        st.session_state["oferta_2_observatii"] = ""
        st.session_state["oferta_2_fraze_selectate"] = []
        st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1
        st.session_state["oferta_msg_info"] = ("info", "📝 Formular resetat pentru o ofertă nouă.")
        return

    rec = OferteRepository.get_by_id(int(sel_oid))
    if not rec:
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ Oferta #{sel_oid} nu a fost găsită.")
        return

    mas_rec = str(rec.get("masina") or "").strip()
    if mas_rec and mas_rec in opt_masini_valide:
        st.session_state["oferta_2_masina"] = mas_rec

    try:
        linii_rec = json.loads(rec.get("linii_json") or "[]")
    except Exception:
        linii_rec = []

    linii_norm = []
    for idx, r in enumerate(linii_rec):
        item = {col: (0.0 if col == "Discount (%)" else "") for col in COLS_OFERTA}
        item.update(r)
        item["Ordine"] = int(item.get("Ordine") or (idx + 1))
        linii_norm.append(item)

    st.session_state["oferta_curenta_id"] = int(rec["id"])
    st.session_state["oferta_status"] = str(rec.get("status_oferta") or STATUS_SALVATA)
    st.session_state["oferta_linii_lista"] = linii_norm

    if rec.get("moneda_oferta") in MONEDE_DISPONIBILE:
        st.session_state["oferta_2_moneda_oferta"] = rec["moneda_oferta"]
    if rec.get("curs_valutar") and float(rec["curs_valutar"]) > 0:
        st.session_state["oferta_2_curs_valutar"] = float(rec["curs_valutar"])

    st.session_state["oferta_2_disc_pct"] = float(rec.get("discount_pct") or 0.0)
    st.session_state["oferta_2_disc_val"] = float(rec.get("discount_val") or 0.0)
    if rec.get("cota_tva_pct") is not None:
        st.session_state["oferta_2_tva_pct"] = float(rec["cota_tva_pct"])

    loc_rec = str(rec.get("locatie_interventie") or "").strip()
    if loc_rec:
        st.session_state["oferta_2_locatie_interventie"] = loc_rec

    st.session_state["oferta_2_observatii"] = str(rec.get("observatii") or "").strip()
    st.session_state["oferta_2_fraze_selectate"] = []

    st.session_state["oferta_pdf_bytes"] = None
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1
    st.session_state["oferta_msg_info"] = ("success", f"✅ Oferta #{rec['id']} a fost încărcată.")


def _cb_adauga_piesa_catalog(piese_dict: dict[str, dict], adaos_client: float | None) -> None:
    sel_piesa = st.session_state.get("oferta_2_sel_piesa", OPT_ALEGE_PIESA)
    if sel_piesa == OPT_ALEGE_PIESA or sel_piesa not in piese_dict:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Selectați mai întâi o piesă din catalog!")
        return

    p_info = piese_dict[sel_piesa]
    cant_piesa = float(st.session_state.get("oferta_2_cant_piesa") or 1.0)
    ok_p, err_p, info_calc = valideaza_si_calculeaza_piesa(
        piesa_catalog=p_info,
        cantitate=cant_piesa,
        adaos_comercial_pct=adaos_client,
    )
    if not ok_p or info_calc is None:
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ {err_p}")
        return

    termen_input = str(st.session_state.get("oferta_2_termen_piesa") or "").strip()
    termen_final = termen_input or str(p_info.get("termen_livrare") or "").strip()

    _adauga_linie_prin_callback(
        {
            "Ordine": 0,
            "Descriere": info_calc["desc"],
            "UM": UM_IMPLICITA,
            "Cantitate": info_calc["cant"],
            "Pret Unitar": info_calc["pret_vanzare"],
            "Discount (%)": 0.0,
            "Moneda": info_calc["moneda"],
            "Termen livrare": termen_final,
        }
    )
    st.session_state["oferta_msg_info"] = None


def _cb_adauga_tarif_grila(mapa_tarife_grila: dict[str, dict], sel_grila: str) -> None:
    sel_tarif = st.session_state.get("oferta_2_sel_tarif_grila", OPT_ALEGE_TARIF)
    if sel_tarif == OPT_ALEGE_TARIF or sel_tarif not in mapa_tarife_grila:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Selectați mai întâi un tarif din grila aleasă.")
        return

    t_info = mapa_tarife_grila[sel_tarif]
    nivel_efectiv = t_info.get("nivel_grila") or sel_grila
    raw_pret = t_info.get("pret")
    mon_t = str(t_info.get("moneda") or "").strip().upper()
    um_t = str(t_info.get("um") or "").strip() or UM_IMPLICITA

    if raw_pret is None or str(raw_pret).strip() == "":
        st.session_state["oferta_msg_info"] = (
            "error",
            f"⚠️ Lipsește prețul în grila «{nivel_efectiv}» pentru «{t_info['descriere']}».",
        )
        return
    if not mon_t:
        st.session_state["oferta_msg_info"] = (
            "error",
            f"⚠️ Lipsește moneda în grila «{nivel_efectiv}» pentru «{t_info['descriere']}».",
        )
        return

    try:
        pret_val = float(raw_pret)
    except (TypeError, ValueError):
        pret_val = -1.0

    if pret_val < 0:
        st.session_state["oferta_msg_info"] = (
            "error",
            f"⚠️ Prețul din grila «{nivel_efectiv}» pentru «{t_info['descriere']}» nu este valid.",
        )
        return

    cant_tarif = float(st.session_state.get("oferta_2_cant_tarif_grila") or 1.0)
    termen_tarif = str(st.session_state.get("oferta_2_termen_tarif_grila") or "").strip()

    _adauga_linie_prin_callback(
        {
            "Ordine": 0,
            "Descriere": f"{t_info['descriere']} [{nivel_efectiv}]",
            "UM": um_t,
            "Cantitate": cant_tarif,
            "Pret Unitar": round(pret_val, 2),
            "Discount (%)": 0.0,
            "Moneda": mon_t,
            "Termen livrare": termen_tarif,
        }
    )
    st.session_state["oferta_msg_info"] = None


def _cb_goleste_semnatura() -> None:
    st.session_state["semnatura_nexus_counter"] = st.session_state.get("semnatura_nexus_counter", 0) + 1


def _cb_inchide_pdf() -> None:
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_pdf_bytes"] = None


def _proceseaza_salvare_si_actiune(
    *,
    actiune: str,
    firma_obj: dict,
    masina_selectata: str,
    locatie_interventie: str,
    km_dus_intors_activ: float,
    data_oferta_str: str,
    moneda_oferta: str,
    curs_valutar_activ: float | None,
    disc_pct: float,
    disc_val: float,
    cota_tva: float,
    ok_calc: bool,
    lipsuri_calc: list[str],
    tot: dict | None,
    semnatura_png: bytes | None,
    observatii: str,
) -> None:
    """Flux unificat pentru Salvare DB, Generare PDF și Trimitere la client."""
    if not ok_calc or tot is None:
        detalii = "\n".join(f"- {msg}" for msg in lipsuri_calc)
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ Nu pot continua deoarece lipsesc valori obligatorii:\n{detalii}")
        return

    nume_firma = str(firma_obj.get("nume_firma") or "").strip()
    firma_id = firma_obj.get("id")
    era_deja_salvata = st.session_state.get("oferta_curenta_id") is not None
    observatii_curate = str(observatii or "").strip()

    if actiune == "trimitere":
        status_nou = STATUS_TRIMISA
        trimisa = True
        data_trim = datetime.now().strftime("%Y-%m-%d %H:%M")
    elif actiune == "salvare":
        status_nou = STATUS_SALVATA
        trimisa = False
        data_trim = None
    else:
        status_nou = st.session_state.get("oferta_status", STATUS_SALVATA)
        trimisa = status_nou == STATUS_TRIMISA
        data_trim = None

    nou_id = OferteRepository.save(
        oferta_id=st.session_state.get("oferta_curenta_id"),
        firma_id=firma_id,
        nume_firma=nume_firma,
        masina=masina_selectata,
        data_oferta=data_oferta_str,
        moneda_oferta=moneda_oferta,
        curs_valutar=curs_valutar_activ,
        adaos_pct=tot["adaos_comercial_pct"],
        discount_pct=disc_pct,
        discount_val=disc_val,
        cota_tva_pct=float(cota_tva),
        subtotal=tot["subtotal"],
        total_general=tot["total_general"],
        linii_clean=tot["linii_curate_db"],
        status_oferta=status_nou,
        trimisa_la_client=trimisa,
        data_trimitere=data_trim,
        observatii=observatii_curate,
    )
    st.session_state["oferta_curenta_id"] = nou_id
    st.session_state["oferta_status"] = status_nou

    if actiune == "salvare":
        st.session_state["oferta_msg_info"] = ("success", f"✅ Oferta #{nou_id} ({moneda_oferta}) a fost salvată în DB.")
        return

    payload_pdf = construieste_payload_pdf(
        oferta_id=nou_id,
        firma_obj=firma_obj,
        masina_selectata=masina_selectata,
        data_oferta_str=data_oferta_str,
        disc_pct=disc_pct,
        disc_val=disc_val,
        cota_tva=float(cota_tva),
        tot=tot,
        curs_valutar=curs_valutar_activ,
        este_revizuita=era_deja_salvata,
        semnatura_png=semnatura_png,
    )
    payload_pdf["locatie_interventie"] = (locatie_interventie or "").strip()
    payload_pdf["km_dus_intors"] = km_dus_intors_activ
    payload_pdf["observatii"] = observatii_curate

    nume_fisier_pdf = construieste_nume_fisier_oferta(
        nr_oferta=nou_id,
        nume_firma=nume_firma,
        masina=masina_selectata,
        data_str=data_oferta_str,
    )

    if actiune == "pdf":
        try:
            sync_oferta_in_fundal(
                {
                    "id": nou_id,
                    "numar_oferta": nou_id,
                    "data": data_oferta_str,
                    "client": nume_firma,
                    "titlu": f"Ofertă #{nou_id}" + (f" — {masina_selectata}" if masina_selectata != OPT_FARA_MASINA else ""),
                    "moneda": moneda_oferta,
                    "total_general": tot["total_general"],
                    "status": STATUS_PDF_REVIZUITA if era_deja_salvata else STATUS_PDF_EMISA,
                    "articole": payload_pdf["articole"],
                    "intocmit_de": "",
                    "valabilitate": "",
                    "observatii": observatii_curate,
                }
            )
        except Exception as exc_sync:
            st.warning(f"⚠️ Sincronizarea în fundal nu a reușit: {exc_sync}")

        try:
            pdf_bytes = genereaza_pdf_oferta(payload_pdf)
            st.session_state["oferta_pdf_bytes"] = pdf_bytes
            st.session_state["oferta_pdf_nume_fisier"] = nume_fisier_pdf
            st.session_state["oferta_pdf_deschis"] = True
            st.session_state["oferta_msg_info"] = None
        except Exception as exc:
            st.session_state["oferta_msg_info"] = ("error", f"⚠️ Eroare la generarea PDF-ului: {exc}")
        return

    if actiune == "trimitere":
        try:
            pdf_bytes = genereaza_pdf_oferta(payload_pdf)
            st.session_state["oferta_pdf_bytes"] = pdf_bytes
            st.session_state["oferta_pdf_nume_fisier"] = nume_fisier_pdf
            st.session_state["oferta_pdf_deschis"] = True

            ok_drv, msg_drv = salveaza_pdf_oferta_in_gdrive(pdf_bytes=pdf_bytes, nume_fisier=nume_fisier_pdf)
            if ok_drv:
                st.session_state["oferta_msg_info"] = (
                    "success",
                    f"📨 Oferta #{nou_id} marcată ca **Verificată și trimisă** ({data_trim}) și salvată în Google Drive.",
                )
            else:
                st.session_state["oferta_msg_info"] = (
                    "warning",
                    f"📨 Oferta #{nou_id} salvată ca trimisă ({data_trim}), dar Google Drive a raportat: {msg_drv}",
                )
        except Exception as exc:
            st.session_state["oferta_msg_info"] = (
                "warning",
                f"📨 Oferta #{nou_id} salvată ca trimisă ({data_trim}), dar generarea/upload-ul PDF a eșuat: {exc}",
            )


def _deschide_pdf_in_browser(pdf_bytes: bytes, nume_fisier: str) -> None:
    pdf_b64 = binascii.b2a_base64(pdf_bytes, newline=False).decode("ascii")
    nume_curat = str(nume_fisier or NUME_FISIER_PDF_IMPLICIT).replace('"', "").replace("'", "")
    html_code = f"""
    <div style="margin: 6px 0 12px 0;">
        <a id="link_pdf_oferta" href="#" target="_blank" rel="noopener"
           style="display:inline-block; padding:6px 12px; border-radius:6px;
                  background:#1E293B; color:#FFFFFF; text-decoration:none; font-size:14px;">
            🔗 Deschide {nume_curat} în browser
        </a>
    </div>
    <script>
        (function() {{
            const b64 = "{pdf_b64}";
            const byteChars = atob(b64);
            const byteNumbers = new Array(byteChars.length);
            for (let i = 0; i < byteChars.length; i++) {{
                byteNumbers[i] = byteChars.charCodeAt(i);
            }}
            const blob = new Blob([new Uint8Array(byteNumbers)], {{ type: "application/pdf" }});
            const url = URL.createObjectURL(blob);
            const linkEl = document.getElementById("link_pdf_oferta");
            if (linkEl) linkEl.href = url;
            const win = window.open(url, "_blank");
            if (!win && linkEl) {{
                linkEl.textContent = "🔗 Browserul a blocat fila nouă — click aici pentru {nume_curat}";
            }}
        }})();
    </script>
    """
    components.html(html_code, height=54)


def render_oferte() -> None:
    st.title("💼 Oferte de Preț")

    firme_dict, masini_db, cota_tva_implicita = _get_date_initiale_pagina()
    if not firme_dict:
        st.warning("⚠️ Nu există firme înregistrate.")
        return

    _init_session_state(cota_tva_implicita)

    if "oferta_2_curs_valutar" not in st.session_state:
        curs_init = _get_curs_bnr_cached()
        st.session_state["oferta_2_curs_valutar"] = float(curs_init) if curs_init else 0.0

    # --- ANTET SELECTIE CLIENT & VALUTA ---
    c1, c2, c3 = st.columns([2.2, 2.2, 1.2], vertical_alignment="bottom")
    with c1:
        sel_firma = st.selectbox("Firmă client *", options=list(firme_dict.keys()), key="oferta_2_firma")
    firma_obj = firme_dict[sel_firma]
    fid = firma_obj.get("id")

    km_firma_raw = firma_obj.get("distanta_km")
    try:
        km_firma = float(km_firma_raw) if km_firma_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        km_firma = 0.0

    masini_firma_map: dict[str, dict[str, Any]] = {}
    for m in masini_db:
        den_m = str(m.get("denumire") or "").strip()
        if den_m and (fid is None or m.get("firma_id") == fid):
            masini_firma_map.setdefault(den_m, m)

    with c2:
        opt_mas = [OPT_FARA_MASINA] + sorted(masini_firma_map.keys())
        masina_selectata = st.selectbox("Mașină / Utilaj", options=opt_mas, key="oferta_2_masina")

    with c3:
        data_oferta_str = date.today().isoformat()
        st.text_input("Data ofertă", value=data_oferta_str, disabled=True, key="oferta_2_data")

    are_masina_selectata = bool(masina_selectata and masina_selectata != OPT_FARA_MASINA)
    loc_masina, km_masina = _extrage_info_masina(masini_firma_map.get(masina_selectata))

    if st.session_state.get("oferta_2_last_masina_loc_sync") != masina_selectata:
        st.session_state["oferta_2_last_masina_loc_sync"] = masina_selectata
        st.session_state["oferta_2_locatie_interventie"] = loc_masina if are_masina_selectata else ""

    locatie_interventie = st.text_input(
        "Locație intervenție / ofertă (editabilă — utilă la autovehicule)",
        key="oferta_2_locatie_interventie",
    )

    km_dus_intors_activ = km_masina if km_masina is not None else km_firma
    if are_masina_selectata:
        loc_txt = f" | 📍 **Locație fișă utilaj:** `{loc_masina}`" if loc_masina else ""
        if km_masina is not None:
            km_txt = f"🛣️ **Km mașină (dus-întors):** `{km_masina:g} km` *(firmă: {km_firma:g} km)*"
        else:
            km_txt = f"🛣️ **Km până la mașină (din firmă):** `{km_firma:g} km`"
        st.caption(f"{km_txt}{loc_txt}")
    else:
        st.caption(f"🛣️ **Nr. km până la firmă (dus-întors):** `{km_firma:g} km`")

    v1, v2, v3 = st.columns([1.4, 1.4, 1.6], vertical_alignment="bottom")
    with v1:
        moneda_oferta = st.selectbox("Monedă ofertă finală", options=list(MONEDE_DISPONIBILE), key="oferta_2_moneda_oferta")
    with v2:
        curs_valutar_input = st.number_input(
            "Curs EUR / RON",
            min_value=0.0,
            step=0.0001,
            format="%.4f",
            key="oferta_2_curs_valutar",
        )
    with v3:
        st.button(
            "🔄 Actualizează curs valutar",
            key="btn_actualizeaza_curs_bnr",
            use_container_width=True,
            on_click=_cb_actualizeaza_curs_bnr,
        )

    msg_info = st.session_state.get("oferta_msg_info")
    if isinstance(msg_info, tuple) and len(msg_info) == 2:
        tip_msg, text_msg = msg_info
        getattr(st, tip_msg, st.info)(text_msg)

    ok_ad, eroare_adaos, adaos_client = extrage_adaos_firma(firma_obj)
    if eroare_adaos:
        st.error(f"⚠️ {eroare_adaos}")

    curs_valutar_activ = float(curs_valutar_input) if curs_valutar_input and float(curs_valutar_input) > 0 else None

    # --- ISTORIC & ÎNCĂRCARE OFERTĂ ---
    nume_firma = str(firma_obj.get("nume_firma") or "").strip()
    filtreaza_dupa_masina = True
    if are_masina_selectata:
        filtreaza_dupa_masina = st.checkbox(
            f"Filtrează istoricul doar pentru utilajul «{masina_selectata}»",
            value=True,
            key="oferta_filtreaza_istoric_masina",
        )

    oferte_salvate = OferteRepository.list_by_client(
        firma_id=fid,
        nume_firma=nume_firma,
        masina=masina_selectata if (are_masina_selectata and filtreaza_dupa_masina) else None,
        limit=ISTORIC_OFERTE_LIMIT,
    )

    opt_oferte = {OPT_OFERTA_NOUA: LBL_OFERTA_NOUA}
    for o in oferte_salvate:
        oid = int(o["id"])
        st_lbl = STATUS_TRIMISA if o.get("trimisa_la_client") else str(o.get("status_oferta") or STATUS_SALVATA)
        mon_lbl = str(o.get("moneda_oferta") or MONEDA_IMPLICITA)
        mas_lbl = str(o.get("masina") or "").strip()
        mas_txt = f" | {mas_lbl}" if mas_lbl and mas_lbl != OPT_FARA_MASINA else ""
        opt_oferte[oid] = (
            f"#{oid} | {o.get('nume_firma')}{mas_txt} | {o.get('data_oferta')} | "
            f"{float(o.get('total_general') or 0.0):.2f} {mon_lbl} ({st_lbl})"
        )

    c_load_sel, c_load_btn = st.columns([3.4, 1.2], vertical_alignment="bottom")
    with c_load_sel:
        st.selectbox(
            f"Încarcă ofertă salvată ({nume_firma})",
            options=list(opt_oferte.keys()),
            format_func=lambda x: opt_oferte.get(x, str(x)),
            key="oferta_select_incarcare_db",
        )
    with c_load_btn:
        st.button(
            "📂 Încarcă oferta",
            key="btn_incarca_oferta_db",
            use_container_width=True,
            on_click=_cb_incarca_oferta_selectata,
            args=(opt_mas,),
        )

    oid_curent = st.session_state.get("oferta_curenta_id")
    status_curent = st.session_state.get("oferta_status", STATUS_CIORNA)
    st.caption(
        f"**Oferta curentă:** {f'#{oid_curent}' if oid_curent else 'Nesalvată încă'} | "
        f"**Status:** `{status_curent}` | "
        f"**Monedă ofertă:** `{moneda_oferta}`"
    )

    # --- ADĂUGARE PIESĂ DIN CATALOG ---
    piese_dict = _get_catalog_piese_indexat()

    def _cb_sync_termen_piesa() -> None:
        cheie = st.session_state.get("oferta_2_sel_piesa")
        info = piese_dict.get(cheie) if isinstance(cheie, str) else None
        st.session_state["oferta_2_termen_piesa"] = str(info.get("termen_livrare") or "").strip() if info else ""

    st.markdown("#### ➕ Adaugă piesă din catalog în ofertă")
    c_sel, c_cant, c_term, c_btn = st.columns([3.0, 1.0, 1.2, 1.2], vertical_alignment="bottom")
    with c_sel:
        st.selectbox(
            "Piesă din baza de date",
            options=[OPT_ALEGE_PIESA] + list(piese_dict.keys()),
            key="oferta_2_sel_piesa",
            on_change=_cb_sync_termen_piesa,
        )
    with c_cant:
        st.number_input("Cantitate", min_value=0.01, value=1.0, step=1.0, format="%.2f", key="oferta_2_cant_piesa")
    with c_term:
        st.text_input("Termen livrare", key="oferta_2_termen_piesa")
    with c_btn:
        st.button(
            "➕ Adaugă",
            type="primary",
            key="oferta_2_btn_add_piesa",
            use_container_width=True,
            on_click=_cb_adauga_piesa_catalog,
            args=(piese_dict, adaos_client if ok_ad else None),
        )

    # --- ADĂUGARE DIN GRILĂ DE TARIFARE ---
    st.markdown("#### 🏷️ Adaugă din Grilă de Tarifare")
    grile_tarife = _construieste_grile_tarife()

    if not grile_tarife:
        st.info("Nu există tarife definite în **Setări → Tarife Standard**.")
    else:
        nivele_din_db = sorted(str(n).strip() for n in grile_tarife if str(n).strip())
        opt_grile = [OPT_TOATE_GRILELE] + nivele_din_db

        g_col1, g_col2, g_col3, g_col4, g_col5 = st.columns([1.0, 3.6, 0.75, 1.15, 1.1], vertical_alignment="bottom")
        with g_col1:
            sel_grila = st.selectbox("Grilă tarifare", options=opt_grile, key="oferta_2_sel_grila_tarif")

        tarife_in_grila = (
            [item_t for lista_niv in grile_tarife.values() for item_t in lista_niv]
            if sel_grila == OPT_TOATE_GRILELE
            else (grile_tarife.get(sel_grila) or [])
        )

        mapa_tarife_grila: dict[str, dict] = {}
        for item_t in tarife_in_grila:
            raw_p = item_t.get("pret")
            pret_lbl = f"{float(raw_p):.2f}" if raw_p not in (None, "") else "preț lipsă"
            niv_lbl = f" [{item_t['nivel_grila']}]" if sel_grila == OPT_TOATE_GRILELE else ""
            eticheta_t = f"{item_t['descriere']}{niv_lbl} — {pret_lbl} {item_t['moneda_um_raw']}".strip()
            mapa_tarife_grila[eticheta_t] = item_t

        with g_col2:
            st.selectbox(
                "Tarif / Activitate din grilă",
                options=[OPT_ALEGE_TARIF] + list(mapa_tarife_grila.keys()),
                key="oferta_2_sel_tarif_grila",
            )
        with g_col3:
            st.number_input("Cant.", min_value=0.01, value=1.0, step=1.0, format="%.2f", key="oferta_2_cant_tarif_grila")
        with g_col4:
            st.text_input("Termen livrare", value="", placeholder="opțional", key="oferta_2_termen_tarif_grila")
        with g_col5:
            st.button(
                "➕ Adaugă tarif",
                key="oferta_2_btn_add_tarif_grila",
                use_container_width=True,
                on_click=_cb_adauga_tarif_grila,
                args=(mapa_tarife_grila, sel_grila),
            )

    # --- EDITOR LINII OFERTĂ ---
    st.markdown("#### 📋 Linii ofertă")
    st.caption("💡 Poți aplica **Disc. reper (%)** individual pe fiecare reper direct în tabel.")

    linii_curente = st.session_state.get("oferta_linii_lista", [])
    df_init = pd.DataFrame(linii_curente, columns=COLS_OFERTA) if linii_curente else pd.DataFrame(columns=COLS_OFERTA)

    ed_key = f"oferta_2_data_editor_{st.session_state.get('oferta_2_editor_counter', 0)}"
    edited_df = st.data_editor(
        df_init,
        key=ed_key,
        num_rows="dynamic",
        hide_index=True,
        use_container_width=True,
        column_config={
            "Ordine": st.column_config.NumberColumn("Nr.", min_value=1, step=1, format="%d", width="small"),
            "Descriere": st.column_config.TextColumn("Descriere / Piesă / Serviciu", width="large", required=True),
            "UM": st.column_config.TextColumn("UM", width="small"),
            "Cantitate": st.column_config.NumberColumn("Cantitate", min_value=0.0, step=1.0, format="%.2f", width="small"),
            "Pret Unitar": st.column_config.NumberColumn("Preț Vânzare", min_value=0.0, step=1.0, format="%.2f", width="small"),
            "Discount (%)": st.column_config.NumberColumn(
                "Disc. reper (%)",
                min_value=0.0,
                max_value=100.0,
                step=1.0,
                format="%.2f",
                default=0.0,
                width="small",
            ),
            "Moneda": st.column_config.SelectboxColumn("Monedă", options=list(MONEDE_DISPONIBILE), width="small"),
            "Termen livrare": st.column_config.TextColumn("Termen livrare", width="medium"),
        },
    )

    # --- DISCOUNTURI & TVA ---
    st.markdown("#### 💶 Discounturi globale & TVA")
    d1, d2, d3 = st.columns(3)
    with d1:
        disc_pct = st.number_input(
            "Discount global procentual (%)",
            min_value=0.0,
            max_value=100.0,
            step=1.0,
            format="%.2f",
            key="oferta_2_disc_pct",
        )
    with d2:
        disc_val = st.number_input(
            f"Discount global valoric ({moneda_oferta})",
            min_value=0.0,
            step=10.0,
            format="%.2f",
            key="oferta_2_disc_val",
        )
    with d3:
        cota_tva = st.number_input(
            "Cotă TVA (%)",
            min_value=0.0,
            max_value=100.0,
            step=1.0,
            format="%.2f",
            key="oferta_2_tva_pct",
        )

    linii_pentru_calcul = edited_df.to_dict(orient="records") if not edited_df.empty else []
    ok_calc, lipsuri_calc, tot = calculeaza_oferta(
        firma_obj=firma_obj,
        linii_raw=linii_pentru_calcul,
        cota_tva_pct=cota_tva,
        moneda_oferta=moneda_oferta,
        discount_pct=disc_pct,
        discount_val=disc_val,
        curs_valutar=curs_valutar_activ,
    )

    if ok_calc and tot is not None:
        st.markdown(f"#### 🧮 Valori calculate pe linie ({moneda_oferta})")
        coloane_afisare = [
            "Nr.",
            "Descriere",
            "UM",
            "Cantitate",
            f"Preț Unitar ({moneda_oferta})",
            "Discount (%)",
            f"Preț Net ({moneda_oferta})",
            f"Valoare ({moneda_oferta})",
            "Monedă sursă",
            "Termen livrare",
        ]
        st.dataframe(pd.DataFrame(tot["linii_valide"])[coloane_afisare], hide_index=True, use_container_width=True)

        total_disc_global = round(tot["discount_procent_val"] + tot["discount_valoric"], 2)
        total_disc_cumulat = round(tot["discount_repere_val"] + total_disc_global, 2)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Subtotal net (fără TVA)", f"{tot['subtotal']:.2f} {moneda_oferta}")
        m2.metric(
            "Total discounturi",
            f"{total_disc_cumulat:.2f} {moneda_oferta}",
            help=f"Repere: {tot['discount_repere_val']:.2f} {moneda_oferta} | Global: {total_disc_global:.2f} {moneda_oferta}",
        )
        m3.metric(f"TVA ({float(cota_tva):g}%)", f"{tot['tva_valoare']:.2f} {moneda_oferta}")
        m4.metric("Total General", f"{tot['total_general']:.2f} {moneda_oferta}")
    else:
        st.warning("⚠️ Oferta nu poate fi calculată complet din cauza următoarelor lipsuri:")
        for msg in lipsuri_calc:
            st.markdown(f"- {msg}")

    # --- MENȚIUNI / FRAZE GATA CONCEPUTE LA SUBSOL ---
    with st.expander("📝 Mențiuni / Fraze gata concepute la subsol", expanded=False):
        st.caption("Selectează frazele predefinite pentru a le insera la subsolul PDF-ului (secțiunea MENȚIUNI / OBSERVAȚII) sau editează textul liber.")
        c_fr, c_fr_btn = st.columns([3.5, 1.2], vertical_alignment="bottom")
        with c_fr:
            st.multiselect(
                "Fraze predefinite",
                options=FRAZE_SUBSOL_OFERTA,
                key="oferta_2_fraze_selectate",
                placeholder="Alege una sau mai multe fraze...",
            )
        with c_fr_btn:
            st.button(
                "➕ Inserează frazele",
                key="btn_insereaza_fraze_subsol",
                use_container_width=True,
                on_click=_cb_insereaza_fraze_subsol,
            )

        observatii_text = st.text_area(
            "Text mențiuni / observații (se tipărește la subsolul ofertei PDF, câte o frază pe rând)",
            height=130,
            key="oferta_2_observatii",
            placeholder="Ex: Piesele de schimb se aduc pe bază de comandă fermă...",
        )
        st.button(
            "🧹 Golește mențiunile",
            key="btn_goleste_observatii_oferta",
            on_click=_cb_goleste_observatii,
        )

    # --- SEMNĂTURĂ ---
    with st.expander("✍️ Semnătură", expanded=False):
        st.caption("Opțional — desenează semnătura pe ecran tactil.")
        col_clear, _ = st.columns([1.4, 3.6])
        with col_clear:
            st.button(
                "🗑️ Golește semnătura",
                key="btn_goleste_semnatura_nexus",
                use_container_width=True,
                on_click=_cb_goleste_semnatura,
            )

        canvas_key = f"canvas_semnatura_nexus_{st.session_state['semnatura_nexus_counter']}"
        canvas_semnatura = st_canvas(
            fill_color=CANVAS_FILL_COLOR,
            stroke_width=CANVAS_STROKE_WIDTH,
            stroke_color=CANVAS_STROKE_COLOR,
            background_color=CANVAS_BG_COLOR,
            height=CANVAS_HEIGHT,
            width=CANVAS_WIDTH,
            drawing_mode="freedraw",
            return_image_data=True,
            key=canvas_key,
        )

    # --- BUTOANE ACȚIUNI ---
    st.divider()
    st.markdown("#### 💾 Salvare, PDF & Trimitere Client")

    semnatura_png = extrage_semnatura_png_bytes(canvas_semnatura)
    parametri_actiune = {
        "firma_obj": firma_obj,
        "masina_selectata": masina_selectata,
        "locatie_interventie": locatie_interventie,
        "km_dus_intors_activ": km_dus_intors_activ,
        "data_oferta_str": data_oferta_str,
        "moneda_oferta": moneda_oferta,
        "curs_valutar_activ": curs_valutar_activ,
        "disc_pct": disc_pct,
        "disc_val": disc_val,
        "cota_tva": cota_tva,
        "ok_calc": ok_calc,
        "lipsuri_calc": lipsuri_calc,
        "tot": tot,
        "semnatura_png": semnatura_png,
        "observatii": observatii_text,
    }

    b1, b2, b3 = st.columns(3)
    with b1:
        st.button(
            "💾 Salvează oferta în DB",
            type="primary",
            key="btn_salveaza_oferta_db",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "salvare", **parametri_actiune},
        )
    with b2:
        oid_key = st.session_state.get("oferta_curenta_id") or "noua"
        st.button(
            "📄 Generează PDF",
            key=f"btn_genereaza_pdf_oferta_{oid_key}",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "pdf", **parametri_actiune},
        )
    with b3:
        st.button(
            "✅ Ofertă verificată — Trimite la client",
            key="btn_trimite_oferta_client",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "trimitere", **parametri_actiune},
        )

    # --- PREVIZUALIZARE PDF ---
    if st.session_state.get("oferta_pdf_deschis") and st.session_state.get("oferta_pdf_bytes"):
        nume_fisier_pdf = st.session_state.get("oferta_pdf_nume_fisier") or NUME_FISIER_PDF_IMPLICIT
        c_info, c_cls = st.columns([4.5, 1.0], vertical_alignment="center")
        with c_info:
            st.success(f"✅ PDF generat: **{nume_fisier_pdf}**")
        with c_cls:
            st.button(
                "✖️ Închide",
                key="btn_inchide_pdf_oferta",
                use_container_width=True,
                on_click=_cb_inchide_pdf,
            )
        _deschide_pdf_in_browser(st.session_state["oferta_pdf_bytes"], nume_fisier_pdf)
