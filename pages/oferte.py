# -----------------------------------------
# ---- pages/oferte.py
# -----------------------------------------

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
from utils.context_selectie import init_context_selectie, seteaza_context_selectie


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
def _get_date_initiale_pagina() -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    firme_db = FirmeRepository.get_all() or []
    masini_db = MasiniRepository.get_all() or []
    setari_firma = get_date_firma_mea() or {}
    raw_tva = setari_firma.get("cota_tva")
    cota_tva = float(raw_tva) if raw_tva not in (None, "") else 0.0
    return firme_db, masini_db, cota_tva


@st.cache_data(ttl=DATE_PAGINA_CACHE_TTL_SEC)
def _get_catalog_piese_indexat() -> dict[str, dict[str, Any]]:
    piese_all = PieseRepository.get_all() or []
    piese_dict: dict[str, dict[str, Any]] = {}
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
def _construieste_grile_tarife() -> dict[str, list[dict[str, Any]]]:
    tarife_all = TarifeRepository.get_all() or []
    grile: dict[str, list[dict[str, Any]]] = {}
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


def _rezolva_context_firma_masina(
    firme_db: list[dict[str, Any]],
    masini_db: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    init_context_selectie()
    ctx_firma_id = st.session_state.get("ctx_firma_id")
    ctx_utilaj_id = st.session_state.get("ctx_utilaj_id")
    ctx_firma = str(st.session_state.get("ctx_firma") or "").strip()
    ctx_masina = str(st.session_state.get("ctx_masina") or "").strip()

    firma_obj = None
    # 1. Prioritate: ctx_firma_id din contextul global (app.py)
    if ctx_firma_id is not None:
        firma_obj = next(
            (f for f in firme_db if f.get("id") is not None and int(f["id"]) == int(ctx_firma_id)),
            None,
        )
    # 2. Fallback: ctx_firma (nume)
    if firma_obj is None and ctx_firma:
        firma_obj = next(
            (f for f in firme_db if str(f.get("nume_firma") or "").strip().lower() == ctx_firma.lower()),
            None,
        )
    # 3. Fallback final doar dacă nu este selectat nimic
    if firma_obj is None and firme_db:
        firma_obj = firme_db[0]

    fid = firma_obj.get("id") if firma_obj else None
    masini_firma = [
        m for m in masini_db if str(m.get("denumire") or "").strip() and (fid is None or m.get("firma_id") == fid)
    ]

    masina_obj = None
    if ctx_utilaj_id is not None:
        masina_obj = next(
            (m for m in masini_firma if m.get("id") is not None and int(m["id"]) == int(ctx_utilaj_id)),
            None,
        )
    if masina_obj is None and ctx_masina:
        masina_obj = next(
            (m for m in masini_firma if str(m.get("denumire") or "").strip().lower() == ctx_masina.lower()),
            None,
        )

    masina_selectata = str(masina_obj.get("denumire") or "").strip() if masina_obj else OPT_FARA_MASINA
    return firma_obj, masina_obj, masina_selectata


def _init_session_state(cota_tva_implicita: float) -> None:
    defaults = {
        "oferta_linii_lista": [],
        "oferta_2_editor_counter": 0,
        "oferta_curenta_id": None,
        "oferta_status": STATUS_CIORNA,
        "oferta_pdf_bytes": None,
        "oferta_pdf_nume_fisier": NUME_FISIER_PDF_IMPLICIT,
        "oferta_pdf_deschis": False,
        "oferta_pdf_trigger_tab": 0,
        "oferta_2_termen_piesa": "",
        "semnatura_nexus_counter": 0,
        "oferta_2_semnatura_png": None,
        "oferta_2_moneda_oferta": MONEDA_IMPLICITA,
        "oferta_2_disc_pct": 0.0,
        "oferta_2_disc_val": 0.0,
        "oferta_2_tva_pct": cota_tva_implicita,
        "oferta_msg_info": None,
        "oferta_2_locatie_interventie": "",
        "oferta_2_last_ctx_sync": None,
        "oferta_2_observatii": "",
        "oferta_2_fraze_selectate": [],
        "oferta_2_manual_desc": "",
        "oferta_2_manual_um": UM_IMPLICITA,
        "oferta_2_manual_cant": 1.0,
        "oferta_2_manual_pret": 0.0,
        "oferta_2_manual_moneda": MONEDA_IMPLICITA,
        "oferta_2_manual_termen": "",
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)

    if "oferta_2_curs_valutar" not in st.session_state:
        curs_init = _get_curs_bnr_cached()
        st.session_state["oferta_2_curs_valutar"] = float(curs_init) if curs_init else 0.0


def _sincronizeaza_linii_din_editor() -> list[dict[str, Any]]:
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

    for idx in sorted(
        [int(i) for i in (state_ed.get("deleted_rows") or []) if str(i).isdigit()],
        reverse=True,
    ):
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


def _adauga_linie_prin_callback(linie_noua: dict[str, Any]) -> None:
    linii = _sincronizeaza_linii_din_editor()
    linie_noua["Ordine"] = len(linii) + 1
    linii.append(linie_noua)
    st.session_state["oferta_linii_lista"] = linii
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1


def _cb_actualizeaza_curs_bnr() -> None:
    _get_curs_bnr_cached.clear()
    curs_nou = _get_curs_bnr_cached()
    if curs_nou and curs_nou > 0:
        st.session_state["oferta_2_curs_valutar"] = float(curs_nou)
        st.session_state["oferta_msg_info"] = ("success", f"✅ Curs BNR actualizat: 1 EUR = {curs_nou:.4f} RON")
    else:
        st.session_state["oferta_msg_info"] = ("warning", "⚠️ Nu s-a putut prelua cursul BNR online.")


def _cb_reseteaza_oferta_noua() -> None:
    st.session_state["oferta_curenta_id"] = None
    st.session_state["oferta_status"] = STATUS_CIORNA
    st.session_state["oferta_linii_lista"] = []
    st.session_state["oferta_pdf_bytes"] = None
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_2_disc_pct"] = 0.0
    st.session_state["oferta_2_disc_val"] = 0.0
    st.session_state["oferta_2_observatii"] = ""
    st.session_state.pop("oferta_2_observatii_ui", None)
    st.session_state["oferta_2_fraze_selectate"] = []
    st.session_state["oferta_2_semnatura_png"] = None
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1
    st.session_state["oferta_msg_info"] = ("info", "📝 Formular resetat pentru o ofertă nouă.")


def _cb_incarca_oferta_selectata() -> None:
    sel_oid = st.session_state.get("oferta_select_incarcare_db", OPT_OFERTA_NOUA)
    if sel_oid == OPT_OFERTA_NOUA:
        _cb_reseteaza_oferta_noua()
        return

    rec = OferteRepository.get_by_id(int(sel_oid))
    if not rec:
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ Oferta #{sel_oid} nu a fost găsită.")
        return

    nume_firma = str(rec.get("nume_firma") or "").strip()
    mas_rec = str(rec.get("masina") or "").strip()
    if rec.get("firma_id") is not None:
        st.session_state["ctx_firma_id"] = int(rec["firma_id"])
    seteaza_context_selectie(
        firma=nume_firma or None,
        masina=mas_rec if (mas_rec and mas_rec != OPT_FARA_MASINA) else None,
    )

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
    st.session_state["oferta_2_observatii"] = str(rec.get("observatii") or "").strip()
    st.session_state.pop("oferta_2_observatii_ui", None)
    st.session_state["oferta_2_fraze_selectate"] = []
    st.session_state["oferta_pdf_bytes"] = None
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1
    st.session_state["oferta_msg_info"] = ("success", f"✅ Oferta #{rec['id']} a fost încărcată.")


def _cb_adauga_piesa_catalog(piese_dict: dict[str, dict[str, Any]], adaos_client: float | None) -> None:
    sel_piesa = st.session_state.get("oferta_2_sel_piesa", OPT_ALEGE_PIESA)
    if sel_piesa == OPT_ALEGE_PIESA or sel_piesa not in piese_dict:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Selectați mai întâi o piesă din catalog!")
        return
    p_info = piese_dict[sel_piesa]
    cant_piesa = float(st.session_state.get("oferta_2_cant_piesa") or 1.0)
    ok_p, err_p, info_calc = valideaza_si_calculeaza_piesa(p_info, cant_piesa, adaos_client)
    if not ok_p or info_calc is None:
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ {err_p}")
        return
    termen_final = str(st.session_state.get("oferta_2_termen_piesa") or "").strip() or str(
        p_info.get("termen_livrare") or ""
    ).strip()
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


def _cb_adauga_tarif_grila(mapa_tarife_grila: dict[str, dict[str, Any]], sel_grila: str) -> None:
    sel_tarif = st.session_state.get("oferta_2_sel_tarif_grila", OPT_ALEGE_TARIF)
    if sel_tarif == OPT_ALEGE_TARIF or sel_tarif not in mapa_tarife_grila:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Selectați mai întâi un tarif din grila aleasă.")
        return
    t_info = mapa_tarife_grila[sel_tarif]
    nivel_efectiv = t_info.get("nivel_grila") or sel_grila
    try:
        pret_val = float(t_info.get("pret"))
    except (TypeError, ValueError):
        pret_val = -1.0
    if pret_val < 0:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Prețul din grilă nu este valid.")
        return
    _adauga_linie_prin_callback(
        {
            "Ordine": 0,
            "Descriere": f"{t_info['descriere']} [{nivel_efectiv}]",
            "UM": str(t_info.get("um") or UM_IMPLICITA),
            "Cantitate": float(st.session_state.get("oferta_2_cant_tarif_grila") or 1.0),
            "Pret Unitar": round(pret_val, 2),
            "Discount (%)": 0.0,
            "Moneda": str(t_info.get("moneda") or MONEDA_IMPLICITA),
            "Termen livrare": str(st.session_state.get("oferta_2_termen_tarif_grila") or "").strip(),
        }
    )
    st.session_state["oferta_msg_info"] = None


def _cb_adauga_linie_manuala() -> None:
    desc = str(st.session_state.get("oferta_2_manual_desc") or "").strip()
    if not desc:
        st.session_state["oferta_msg_info"] = ("error", "⚠️ Completează descrierea articolului.")
        return
    _adauga_linie_prin_callback(
        {
            "Ordine": 0,
            "Descriere": desc,
            "UM": str(st.session_state.get("oferta_2_manual_um") or UM_IMPLICITA).strip() or UM_IMPLICITA,
            "Cantitate": float(st.session_state.get("oferta_2_manual_cant") or 1.0),
            "Pret Unitar": round(float(st.session_state.get("oferta_2_manual_pret") or 0.0), 2),
            "Discount (%)": 0.0,
            "Moneda": str(st.session_state.get("oferta_2_manual_moneda") or MONEDA_IMPLICITA),
            "Termen livrare": str(st.session_state.get("oferta_2_manual_termen") or "").strip(),
        }
    )
    st.session_state["oferta_2_manual_desc"] = ""
    st.session_state["oferta_msg_info"] = None


def _cb_insereaza_fraze_subsol() -> None:
    selectate = st.session_state.get("oferta_2_fraze_selectate") or []
    if not selectate:
        return
    curent = str(
        st.session_state.get("oferta_2_observatii_ui")
        or st.session_state.get("oferta_2_observatii")
        or ""
    ).strip()
    linii = [l.strip() for l in curent.splitlines() if l.strip()]
    for f in selectate:
        fc = str(f).strip()
        if fc and fc not in linii:
            linii.append(fc)
    text_nou = "\n".join(linii)
    st.session_state["oferta_2_observatii"] = text_nou
    st.session_state["oferta_2_observatii_ui"] = text_nou
    st.session_state["oferta_2_fraze_selectate"] = []


def _cb_goleste_observatii() -> None:
    st.session_state["oferta_2_observatii"] = ""
    st.session_state["oferta_2_observatii_ui"] = ""
    st.session_state["oferta_2_fraze_selectate"] = []


def _cb_goleste_semnatura() -> None:
    st.session_state["semnatura_nexus_counter"] = st.session_state.get("semnatura_nexus_counter", 0) + 1
    st.session_state["oferta_2_semnatura_png"] = None


def _cb_inchide_pdf() -> None:
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_pdf_bytes"] = None


@st.dialog("📝 Mențiuni subsol PDF", width="large")
def _dialog_mentiuni_subsol() -> None:
    if "oferta_2_observatii_ui" not in st.session_state:
        st.session_state["oferta_2_observatii_ui"] = st.session_state.get("oferta_2_observatii", "")

    st.markdown(
        """
        <style>
        div[data-testid="stDialog"] div[data-baseweb="select"] > div,
        div[data-testid="stDialog"] div[data-baseweb="select"] span,
        div[data-testid="stDialog"] div[data-baseweb="select"] input {
            font-size: 1.2rem !important;
            line-height: 1.55 !important;
        }
        div[data-testid="stDialog"] ul[role="listbox"] li,
        div[data-testid="stDialog"] ul[role="listbox"] span {
            font-size: 1.18rem !important;
            line-height: 1.55 !important;
            padding-top: 6px !important;
            padding-bottom: 6px !important;
        }
        div[data-testid="stDialog"] textarea {
            font-size: 1.12rem !important;
            line-height: 1.55 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    fraze_alese = st.multiselect(
        "Fraze predefinite",
        options=FRAZE_SUBSOL_OFERTA,
        key="oferta_2_fraze_selectate",
        placeholder="Alege una sau mai multe fraze...",
    )
    are_fraze_alese = bool(fraze_alese)

    fa, fb = st.columns(2)
    fa.button(
        "➕ Inserează frazele",
        key="btn_insereaza_fraze_subsol",
        use_container_width=True,
        disabled=not are_fraze_alese,
        on_click=_cb_insereaza_fraze_subsol,
    )
    fb.button(
        "🧹 Golește",
        key="btn_goleste_observatii_oferta",
        use_container_width=True,
        on_click=_cb_goleste_observatii,
    )
    obs_ui = st.text_area(
        "Text mențiuni / observații (câte o frază pe rând)",
        height=220,
        key="oferta_2_observatii_ui",
    )
    st.session_state["oferta_2_observatii"] = str(obs_ui or "").strip()

    if are_fraze_alese:
        st.caption("Inserează sau golește frazele selectate înainte de a închide.")
    if st.button(
        "✔ Salvează și închide",
        type="primary",
        use_container_width=True,
        disabled=are_fraze_alese,
        key="btn_close_dialog_mentiuni",
    ):
        st.session_state["oferta_2_observatii"] = str(
            st.session_state.get("oferta_2_observatii_ui") or ""
        ).strip()
        st.session_state.pop("oferta_2_observatii_ui", None)
        st.rerun()


@st.dialog("✍️ Semnătură", width="medium")
def _dialog_semnatura() -> None:
    st.caption("Desenează semnătura pe ecran tactil sau cu mouse-ul.")
    st.button(
        "🗑️ Golește semnătura",
        key="btn_goleste_semnatura_nexus",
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
    if st.button("💾 Salvează semnătura", type="primary", use_container_width=True, key="btn_save_dialog_semnatura"):
        st.session_state["oferta_2_semnatura_png"] = extrage_semnatura_png_bytes(canvas_semnatura)
        st.rerun()


def _proceseaza_salvare_si_actiune(**kwargs: Any) -> None:
    actiune = kwargs["actiune"]
    firma_obj = kwargs["firma_obj"]
    masina_selectata = kwargs["masina_selectata"]
    locatie_interventie = kwargs["locatie_interventie"]
    km_dus_intors_activ = kwargs["km_dus_intors_activ"]
    data_oferta_str = kwargs["data_oferta_str"]
    moneda_oferta = kwargs["moneda_oferta"]
    curs_valutar_activ = kwargs["curs_valutar_activ"]
    disc_pct = kwargs["disc_pct"]
    disc_val = kwargs["disc_val"]
    cota_tva = kwargs["cota_tva"]
    ok_calc = kwargs["ok_calc"]
    lipsuri_calc = kwargs["lipsuri_calc"]
    tot = kwargs["tot"]
    semnatura_png = st.session_state.get("oferta_2_semnatura_png")
    observatii_curate = str(st.session_state.get("oferta_2_observatii") or "").strip()

    if not ok_calc or tot is None:
        detalii = "\n".join(f"- {m}" for m in lipsuri_calc)
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ Nu pot continua:\n{detalii}")
        return

    nume_firma = str(firma_obj.get("nume_firma") or "").strip()
    era_deja_salvata = st.session_state.get("oferta_curenta_id") is not None

    if actiune == "trimitere":
        status_nou, trimisa, data_trim = STATUS_TRIMISA, True, datetime.now().strftime("%Y-%m-%d %H:%M")
    elif actiune == "salvare":
        status_nou, trimisa, data_trim = STATUS_SALVATA, False, None
    else:
        status_nou = st.session_state.get("oferta_status", STATUS_SALVATA)
        trimisa, data_trim = status_nou == STATUS_TRIMISA, None

    nou_id = OferteRepository.save(
        oferta_id=st.session_state.get("oferta_curenta_id"),
        firma_id=firma_obj.get("id"),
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
        st.session_state["oferta_msg_info"] = ("success", f"✅ Oferta #{nou_id} ({moneda_oferta}) salvată în DB.")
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
    payload_pdf["locatie_interventie"] = locatie_interventie.strip()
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
                    "titlu": f"Ofertă #{nou_id}"
                    + (f" — {masina_selectata}" if masina_selectata != OPT_FARA_MASINA else ""),
                    "moneda": moneda_oferta,
                    "total_general": tot["total_general"],
                    "status": STATUS_PDF_REVIZUITA if era_deja_salvata else STATUS_PDF_EMISA,
                    "articole": payload_pdf["articole"],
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
        st.session_state["oferta_pdf_trigger_tab"] = int(st.session_state.get("oferta_pdf_trigger_tab", 0)) + 1
        if actiune == "trimitere":
            ok_drv, msg_drv = salveaza_pdf_oferta_in_gdrive(pdf_bytes=pdf_bytes, nume_fisier=nume_fisier_pdf)
            st.session_state["oferta_msg_info"] = (
                ("success", f"📨 Oferta #{nou_id} trimisă ({data_trim}) și salvată în Drive.")
                if ok_drv
                else ("warning", f"📨 Oferta #{nou_id} trimisă ({data_trim}), Drive: {msg_drv}")
            )
        else:
            st.session_state["oferta_msg_info"] = None
    except Exception as exc:
        st.session_state["oferta_msg_info"] = ("error", f"⚠️ Eroare PDF: {exc}")


def _afiseaza_pdf_nativ(pdf_bytes: bytes, nume_fisier: str) -> None:
    import base64
    from pathlib import Path

    nume_curat = str(nume_fisier or NUME_FISIER_PDF_IMPLICIT).replace("\\", "").replace('"', "").replace("'", "")
    trigger_id = int(st.session_state.get("oferta_pdf_trigger_tab", 0))

    # 1) Scriem PDF-ul și în ~/Downloads (dacă există), la fel ca la activități/istoric/reparații
    cale_downloads = None
    try:
        dl_dir = Path.home() / "Downloads"
        if dl_dir.exists() and dl_dir.is_dir():
            target = dl_dir / nume_curat
            target.write_bytes(pdf_bytes)
            cale_downloads = str(target)
    except Exception:
        cale_downloads = None

    # 2) Auto-descărcare o singură dată per generare (fără window.open, fără banner pop-up blocat)
    last_auto = int(st.session_state.get("oferta_pdf_last_auto_dl", -1))
    if last_auto != trigger_id:
        st.session_state["oferta_pdf_last_auto_dl"] = trigger_id
        b64 = base64.b64encode(pdf_bytes).decode("ascii")
        html = f"""
        <script>
          (function() {{
            try {{
              const b64 = "{b64}";
              const bin = atob(b64);
              const arr = new Uint8Array(bin.length);
              for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
              const blob = new Blob([arr], {{ type: "application/pdf" }});
              const url = URL.createObjectURL(blob);

              // Încercăm descărcarea prin link în documentul părinte (dacă same-origin), altfel în iframe
              let doc = document;
              try {{
                if (window.parent && window.parent.document) doc = window.parent.document;
              }} catch (e) {{}}

              const a = doc.createElement("a");
              a.href = url;
              a.download = "{nume_curat}";
              a.rel = "noopener";
              doc.body.appendChild(a);
              a.click();
              doc.body.removeChild(a);
              setTimeout(() => URL.revokeObjectURL(url), 60000);
            }} catch (err) {{}}
          }})();
        </script>
        """
        components.html(html, height=0, width=0)

    # 3) Buton nativ Streamlit (ascuns temporar din UI, funcția rămâne disponibilă)
    afiseaza_buton_descarcare = False
    if afiseaza_buton_descarcare:
        st.download_button(
            label=f"📥 Descarcă {nume_curat}",
            data=pdf_bytes,
            file_name=nume_curat,
            mime="application/pdf",
            key=f"dl_pdf_oferta_{trigger_id}",
            use_container_width=True,
        )
    if cale_downloads:
        st.caption(f"Salvat și local în: `{cale_downloads}`")

    # 4) Viewer PDF integrat
    if hasattr(st, "pdf"):
        try:
            st.pdf(pdf_bytes, height=780, key=f"pdf_viewer_{nume_curat}_{trigger_id}")
        except Exception:
            pass


def _render_header_si_sesiune(firma_obj: dict[str, Any], masina_selectata: str, data_oferta_str: str) -> None:
    nume_firma = str(firma_obj.get("nume_firma") or "").strip()
    fid = firma_obj.get("id")
    mas_filtru = masina_selectata if masina_selectata != OPT_FARA_MASINA else None

    oferte_salvate = OferteRepository.list_by_client(
        firma_id=fid,
        nume_firma=nume_firma,
        masina=mas_filtru,
        limit=ISTORIC_OFERTE_LIMIT,
    )
    opt_oferte = {OPT_OFERTA_NOUA: LBL_OFERTA_NOUA}
    for o in oferte_salvate:
        oid = int(o["id"])
        st_lbl = STATUS_TRIMISA if o.get("trimisa_la_client") else str(o.get("status_oferta") or STATUS_SALVATA)
        mon_lbl = str(o.get("moneda_oferta") or MONEDA_IMPLICITA)
        opt_oferte[oid] = (
            f"#{oid} | {o.get('data_oferta')} | {float(o.get('total_general') or 0.0):.2f} {mon_lbl} ({st_lbl})"
        )

    c_ctx, c_data = st.columns([3.8, 1.2], vertical_alignment="center")
    with c_ctx:
        st.caption(f"Context activ: **{nume_firma}** • **{masina_selectata}**")
    with c_data:
        st.text_input("Data ofertă", value=data_oferta_str, disabled=True, key="oferta_2_data")

    c_sel, c_load, c_new = st.columns([3.0, 1.1, 1.0], vertical_alignment="bottom")
    with c_sel:
        st.selectbox(
            "Încarcă ofertă din context",
            options=list(opt_oferte.keys()),
            format_func=lambda x: opt_oferte.get(x, str(x)),
            key="oferta_select_incarcare_db",
        )
    with c_load:
        st.button(
            "📂 Încarcă",
            key="btn_incarca_oferta_db",
            use_container_width=True,
            on_click=_cb_incarca_oferta_selectata,
        )
    with c_new:
        st.button(
            "🆕 Nouă",
            key="btn_oferta_noua_db",
            use_container_width=True,
            on_click=_cb_reseteaza_oferta_noua,
        )

    oid_curent = st.session_state.get("oferta_curenta_id")
    status_curent = st.session_state.get("oferta_status", STATUS_CIORNA)
    moneda_curenta = st.session_state.get("oferta_2_moneda_oferta", MONEDA_IMPLICITA)
    st.caption(
        f"**Oferta:** {f'#{oid_curent}' if oid_curent else 'Nesalvată'} | "
        f"**Status:** `{status_curent}` | **Monedă:** `{moneda_curenta}`"
    )


def _render_setari_valuta_locatie(
    firma_obj: dict[str, Any],
    masina_obj: dict[str, Any] | None,
    masina_selectata: str,
) -> tuple[str, float | None, str, float]:
    loc_masina, km_masina = _extrage_info_masina(masina_obj)
    try:
        km_firma = float(firma_obj.get("distanta_km") or 0.0)
    except (TypeError, ValueError):
        km_firma = 0.0

    ctx_sig = f"{firma_obj.get('id')}:{masina_selectata}"
    if st.session_state.get("oferta_2_last_ctx_sync") != ctx_sig:
        st.session_state["oferta_2_last_ctx_sync"] = ctx_sig
        st.session_state["oferta_2_locatie_interventie"] = loc_masina if masina_selectata != OPT_FARA_MASINA else ""

    with st.expander("⚙️ Valută, curs BNR & locație intervenție", expanded=False):
        v1, v2, v3 = st.columns([1.2, 1.3, 1.5], vertical_alignment="bottom")
        with v1:
            moneda_oferta = st.selectbox("Monedă ofertă", options=list(MONEDE_DISPONIBILE), key="oferta_2_moneda_oferta")
        with v2:
            curs_val = st.number_input(
                "Curs EUR / RON", min_value=0.0, step=0.0001, format="%.4f", key="oferta_2_curs_valutar"
            )
        with v3:
            st.button(
                "🔄 Actualizează BNR",
                key="btn_actualizeaza_curs_bnr",
                use_container_width=True,
                on_click=_cb_actualizeaza_curs_bnr,
            )

        locatie = st.text_input("Locație intervenție (editabilă)", key="oferta_2_locatie_interventie")
        km_activ = km_masina if km_masina is not None else km_firma
        st.caption(f"🛣️ Km dus-întors activi: **{km_activ:g} km**")

    curs_activ = float(curs_val) if curs_val and float(curs_val) > 0 else None
    return moneda_oferta, curs_activ, locatie, km_activ


def _render_composer_linii(adaos_client: float | None, ok_ad: bool) -> pd.DataFrame:
    piese_dict = _get_catalog_piese_indexat()
    grile_tarife = _construieste_grile_tarife()

    def _cb_sync_termen_piesa() -> None:
        info = piese_dict.get(st.session_state.get("oferta_2_sel_piesa") or "")
        st.session_state["oferta_2_termen_piesa"] = str(info.get("termen_livrare") or "").strip() if info else ""

    tab_cat, tab_grila, tab_nou = st.tabs(["📦 Catalog piese", "🏷️ Grilă tarife", "➕ Articol nou"])

    with tab_cat:
        c_sel, c_cant, c_term, c_btn = st.columns([3.0, 1.0, 1.2, 1.2], vertical_alignment="bottom")
        with c_sel:
            st.selectbox(
                "Piesă",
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

    with tab_grila:
        if not grile_tarife:
            st.info("Nu există tarife definite în **Setări → Tarife Standard**.")
        else:
            nivele = sorted(str(n).strip() for n in grile_tarife if str(n).strip())
            g1, g2, g3, g4, g5 = st.columns([1.0, 3.4, 0.8, 1.1, 1.1], vertical_alignment="bottom")
            with g1:
                sel_grila = st.selectbox("Grilă", options=[OPT_TOATE_GRILELE] + nivele, key="oferta_2_sel_grila_tarif")
            items_grila = (
                [t for lst in grile_tarife.values() for t in lst]
                if sel_grila == OPT_TOATE_GRILELE
                else (grile_tarife.get(sel_grila) or [])
            )
            mapa_tarife = {
                f"{t['descriere']} — {float(t['pret']):.2f} {t['moneda_um_raw']}".strip(): t
                for t in items_grila
                if t.get("pret") not in (None, "")
            }
            with g2:
                st.selectbox(
                    "Tarif", options=[OPT_ALEGE_TARIF] + list(mapa_tarife.keys()), key="oferta_2_sel_tarif_grila"
                )
            with g3:
                st.number_input(
                    "Cant.", min_value=0.01, value=1.0, step=1.0, format="%.2f", key="oferta_2_cant_tarif_grila"
                )
            with g4:
                st.text_input("Termen", placeholder="opțional", key="oferta_2_termen_tarif_grila")
            with g5:
                st.button(
                    "➕ Adaugă",
                    key="oferta_2_btn_add_tarif_grila",
                    use_container_width=True,
                    on_click=_cb_adauga_tarif_grila,
                    args=(mapa_tarife, sel_grila),
                )

    with tab_nou:
        m1, m2, m3, m4, m5, m6 = st.columns([2.8, 0.7, 0.9, 1.0, 0.8, 1.0], vertical_alignment="bottom")
        with m1:
            st.text_input("Descriere", key="oferta_2_manual_desc")
        with m2:
            st.text_input("UM", key="oferta_2_manual_um")
        with m3:
            st.number_input("Cant.", min_value=0.01, step=1.0, format="%.2f", key="oferta_2_manual_cant")
        with m4:
            st.number_input("Preț", min_value=0.0, step=1.0, format="%.2f", key="oferta_2_manual_pret")
        with m5:
            st.selectbox("Monedă", options=list(MONEDE_DISPONIBILE), key="oferta_2_manual_moneda")
        with m6:
            st.button(
                "➕ Adaugă",
                key="oferta_2_btn_add_manual",
                use_container_width=True,
                on_click=_cb_adauga_linie_manuala,
            )

    linii_curente = st.session_state.get("oferta_linii_lista", [])
    df_init = pd.DataFrame(linii_curente, columns=COLS_OFERTA) if linii_curente else pd.DataFrame(columns=COLS_OFERTA)
    ed_key = f"oferta_2_data_editor_{st.session_state.get('oferta_2_editor_counter', 0)}"
    return st.data_editor(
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
                "Disc. (%)", min_value=0.0, max_value=100.0, step=1.0, format="%.2f", default=0.0, width="small"
            ),
            "Moneda": st.column_config.SelectboxColumn("Monedă", options=list(MONEDE_DISPONIBILE), width="small"),
            "Termen livrare": st.column_config.TextColumn("Termen livrare", width="medium"),
        },
    )


def _render_rezumat_si_anexe(
    firma_obj: dict[str, Any],
    edited_df: pd.DataFrame,
    moneda_oferta: str,
    curs_valutar_activ: float | None,
) -> tuple[bool, list[str], dict[str, Any] | None, float, float, float]:
    col_fin, col_anexe = st.columns([1.6, 1.0])

    with col_fin:
        d1, d2, d3 = st.columns(3)
        with d1:
            disc_pct = st.number_input(
                "Disc. global (%)", min_value=0.0, max_value=100.0, step=1.0, format="%.2f", key="oferta_2_disc_pct"
            )
        with d2:
            disc_val = st.number_input(
                f"Disc. ({moneda_oferta})", min_value=0.0, step=10.0, format="%.2f", key="oferta_2_disc_val"
            )
        with d3:
            cota_tva = st.number_input(
                "TVA (%)", min_value=0.0, max_value=100.0, step=1.0, format="%.2f", key="oferta_2_tva_pct"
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
            total_disc_global = round(tot["discount_procent_val"] + tot["discount_valoric"], 2)
            total_disc_cumulat = round(tot["discount_repere_val"] + total_disc_global, 2)
            m1, m2 = st.columns(2)
            m1.metric("Subtotal net", f"{tot['subtotal']:.2f} {moneda_oferta}")
            m2.metric("Total discounturi", f"{total_disc_cumulat:.2f} {moneda_oferta}")
            m3, m4 = st.columns(2)
            m3.metric(f"TVA ({float(cota_tva):g}%)", f"{tot['tva_valoare']:.2f} {moneda_oferta}")
            m4.metric("Total General", f"{tot['total_general']:.2f} {moneda_oferta}")

            with st.expander("🧮 Detaliu calcul pe linie", expanded=False):
                cols_af = [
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
                st.dataframe(pd.DataFrame(tot["linii_valide"])[cols_af], hide_index=True, use_container_width=True)
        else:
            st.warning("⚠️ Lipsesc valori obligatorii pentru calcul:")
            for msg in lipsuri_calc:
                st.markdown(f"- {msg}")

    with col_anexe:
        nr_mentiuni = len([l for l in str(st.session_state.get("oferta_2_observatii") or "").splitlines() if l.strip()])
        lbl_ment = f"📝 Mențiuni subsol PDF ({nr_mentiuni})" if nr_mentiuni else "📝 Mențiuni subsol PDF"
        if st.button(lbl_ment, key="btn_open_dialog_mentiuni", use_container_width=True):
            _dialog_mentiuni_subsol()

        are_semnatura = bool(st.session_state.get("oferta_2_semnatura_png"))
        lbl_semn = "✍️ Semnătură (salvată)" if are_semnatura else "✍️ Semnătură"
        if st.button(lbl_semn, key="btn_open_dialog_semnatura", use_container_width=True):
            _dialog_semnatura()

    return ok_calc, lipsuri_calc, tot, disc_pct, disc_val, cota_tva


def render_oferte() -> None:
    st.title("💼 Oferte de Preț")

    firme_db, masini_db, cota_tva_implicita = _get_date_initiale_pagina()
    if not firme_db:
        st.warning("⚠️ Nu există firme înregistrate.")
        return

    _init_session_state(cota_tva_implicita)
    firma_obj, masina_obj, masina_selectata = _rezolva_context_firma_masina(firme_db, masini_db)
    if not firma_obj:
        st.warning("⚠️ Nu s-a putut determina firma din context.")
        return

    data_oferta_str = date.today().isoformat()
    _render_header_si_sesiune(firma_obj, masina_selectata, data_oferta_str)

    msg_info = st.session_state.get("oferta_msg_info")
    if isinstance(msg_info, tuple) and len(msg_info) == 2:
        getattr(st, msg_info[0] if msg_info[0] in ("success", "warning", "info", "error") else "info")(msg_info[1])

    ok_ad, eroare_adaos, adaos_client = extrage_adaos_firma(firma_obj)
    if eroare_adaos:
        st.error(f"⚠️ {eroare_adaos}")

    moneda_oferta, curs_valutar_activ, locatie_interventie, km_activ = _render_setari_valuta_locatie(
        firma_obj, masina_obj, masina_selectata
    )
    edited_df = _render_composer_linii(adaos_client, ok_ad)
    ok_calc, lipsuri_calc, tot, disc_pct, disc_val, cota_tva = _render_rezumat_si_anexe(
        firma_obj, edited_df, moneda_oferta, curs_valutar_activ
    )

    st.divider()
    base_kwargs = {
        "firma_obj": firma_obj,
        "masina_selectata": masina_selectata,
        "locatie_interventie": locatie_interventie,
        "km_dus_intors_activ": km_activ,
        "data_oferta_str": data_oferta_str,
        "moneda_oferta": moneda_oferta,
        "curs_valutar_activ": curs_valutar_activ,
        "disc_pct": disc_pct,
        "disc_val": disc_val,
        "cota_tva": cota_tva,
        "ok_calc": ok_calc,
        "lipsuri_calc": lipsuri_calc,
        "tot": tot,
    }
    b1, b2, b3 = st.columns(3)
    with b1:
        st.button(
            "💾 Salvează oferta",
            type="primary",
            key="btn_salveaza_oferta_db",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "salvare", **base_kwargs},
        )
    with b2:
        oid_key = st.session_state.get("oferta_curenta_id") or "noua"
        st.button(
            "📄 Generează PDF",
            key=f"btn_genereaza_pdf_oferta_{oid_key}",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "pdf", **base_kwargs},
        )
    with b3:
        st.button(
            "✅ Verificată — Trimite",
            key="btn_trimite_oferta_client",
            use_container_width=True,
            on_click=_proceseaza_salvare_si_actiune,
            kwargs={"actiune": "trimitere", **base_kwargs},
        )

    if st.session_state.get("oferta_pdf_deschis") and st.session_state.get("oferta_pdf_bytes"):
        nume_fisier_pdf = st.session_state.get("oferta_pdf_nume_fisier") or NUME_FISIER_PDF_IMPLICIT
        trigger_id = int(st.session_state.get("oferta_pdf_trigger_tab", 0))
        c_info, c_cls = st.columns([4.5, 1.0], vertical_alignment="center")
        c_info.success(f"✅ PDF generat: **{nume_fisier_pdf}**")
        c_cls.button("✖️ Închide", key="btn_inchide_pdf_oferta", use_container_width=True, on_click=_cb_inchide_pdf)
        _afiseaza_pdf_nativ(st.session_state["oferta_pdf_bytes"], nume_fisier_pdf)