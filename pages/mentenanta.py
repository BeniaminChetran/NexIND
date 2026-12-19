# ------------------------------------------
# ------- pages/mentenanta.py --------------
# ------------------------------------------

from __future__ import annotations

from datetime import date, timedelta
import json
import logging
import re
from typing import Any
import pandas as pd
import streamlit as st

from pages.fise_mentenanta import (
    FRECVENTE_MENTENANTA,
    construieste_nume_fisa_masina,
    formateaza_consumabile_text,
    formateaza_documentatii_text,
    formateaza_piese_text,
    incarca_catalog_operatiuni_db,
)
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.mentenanta_repository import INTERVALE_ZILE, MentenantaRepository
from repositories.setari_repository import SetariRepository
from services.pdf_service import genereaza_pdf_mentenanta
from utils.context_selectie import get_context_activ
from utils.draft_state import init_draft, lega_camp, reset_draft, sync_camp

logger = logging.getLogger(__name__)

OPT_FIRMA_IMPLICIT = "-- Alege firma --"
OPT_MASINA_IMPLICIT = "General / Fără mașină"

COLS_OPERATIUNI = [
    "Ordine",
    "Operațiune / Verificare",
    "Denumire parametru",
    "Valoare",
    "UM",
    "Piese necesare",
    "Materiale consumabile",
    "Documentație",
    "Efectuat",
]

NIVELE_GRILA = [
    "Nivel A – Multimarcă (<20h)",
    "Nivel B – CNC Biglia / Matec / >20h / Inginerie",
]

STARI_INITIALE = [
    "Funcțional",
    "Nefuncțional",
    "Degradare moderată",
    "Stare avansată de degradare",
]

STARI_FINALE = [
    "Funcțional (parametri nominali)",
    "Funcțional cu restricții (necesită piese)",
    "Oprit siguranță",
]

PRAGURI_OPERATIUNI_IMPLICITE: list[dict[str, Any]] = [
    {
        "id_prag": "zilnic_pornire",
        "categorie_prag": "Zilnică",
        "operatiune": "Verificare nivel ulei hidraulic (~5 cm sub ax), lipsă scurgeri vizibile și zgomot pompă",
        "parametru": "Nivel & zgomot pompă",
        "valoare": "~5 cm sub ax",
        "um": "cm / stare",
        "piese": "",
        "consumabile": "Ulei hidraulic ISO VG 46–68",
        "documentatie": "Fișă Mentenanță Preventivă",
    },
    {
        "id_prag": "zilnic_ghidaje",
        "categorie_prag": "Zilnică",
        "operatiune": "Curățare șpan, verificare ungere ghidaje liniare și presiune aer comprimat",
        "parametru": "Presiune rețea",
        "valoare": "6.0",
        "um": "bar",
        "piese": "",
        "consumabile": "Vaselină / ulei ghidaje",
        "documentatie": "Manual operare",
    },
    {
        "id_prag": "lunar_filtre",
        "categorie_prag": "Lunară",
        "operatiune": "Verificare filtre hidraulică/emulsie, cuplaje, furtunuri și strângeri borne electrice",
        "parametru": "Colmatare / temperatură",
        "valoare": "< 55",
        "um": "°C",
        "piese": "Element filtrant (la nevoie)",
        "consumabile": "Spray contacte / degresant",
        "documentatie": "Plan mentenanță lunară",
    },
]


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


def _parse_json_dict(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _normalizare_df_operatiuni(df_raw) -> pd.DataFrame:
    if not isinstance(df_raw, pd.DataFrame) or df_raw.empty:
        return pd.DataFrame(columns=COLS_OPERATIUNI)
    df = df_raw.copy()
    for idx, col in enumerate(COLS_OPERATIUNI, start=1):
        if col not in df.columns:
            if col == "Ordine":
                df[col] = list(range(1, len(df) + 1))
            elif col == "Efectuat":
                df[col] = False
            else:
                df[col] = ""
    df["Efectuat"] = df["Efectuat"].fillna(False).astype(bool)
    return df[COLS_OPERATIUNI]


def _extrage_df_din_checklist(checklist: dict) -> pd.DataFrame:
    operatiuni = checklist.get("operatiuni")
    if isinstance(operatiuni, list) and operatiuni:
        rows = []
        for i, op in enumerate(operatiuni, start=1):
            if not isinstance(op, dict):
                continue
            rows.append({
                "Ordine": int(op.get("Ordine") or i),
                "Operațiune / Verificare": str(op.get("Operațiune / Verificare") or op.get("operatiune") or ""),
                "Denumire parametru": str(op.get("Denumire parametru") or op.get("parametru") or ""),
                "Valoare": str(op.get("Valoare") or op.get("valoare") or ""),
                "UM": str(op.get("UM") or op.get("um") or ""),
                "Piese necesare": str(op.get("Piese necesare") or op.get("piese") or ""),
                "Materiale consumabile": str(op.get("Materiale consumabile") or op.get("consumabile") or ""),
                "Documentație": str(op.get("Documentație") or op.get("documentatie") or ""),
                "Efectuat": bool(op.get("Efectuat", False)),
            })
        if rows:
            return _normalizare_df_operatiuni(pd.DataFrame(rows))
    return pd.DataFrame(columns=COLS_OPERATIUNI)


def _calculeaza_urmatoarea_revizie(data_int: date, frecventa: str, zile_custom: int = 30) -> date:
    if frecventa in INTERVALE_ZILE:
        return data_int + timedelta(days=int(INTERVALE_ZILE[frecventa]))
    if frecventa == "Zilnică":
        return data_int + timedelta(days=1)
    if frecventa == "Săptămânală":
        return data_int + timedelta(days=7)
    return data_int + timedelta(days=max(1, int(zile_custom or 30)))


def _defaults_mentenanta(tehnician_def: str) -> dict:
    return {
        "frecventa": "Lunară",
        "durata_zile_custom": 30,
        "nivel_grila": NIVELE_GRILA[0],
        "stare_initiala": STARI_INITIALE[0],
        "stare_finala": STARI_FINALE[0],
        "punct_lucru": "",
        "ore_functionare": "",
        "ore_cumulate": "",
        "recomandari_iiot": "",
        "tehnician": tehnician_def,
        "verificator": "Client",
        "functie_verificator": "Responsabil mentenanță",
        "data_interventie_iso": date.today().isoformat(),
        "edit_fisa_id": None,
    }


def _init_sau_reseteaza_mnt_draft(tehnician_def: str) -> None:
    reset_draft("mnt_draft", _defaults_mentenanta(tehnician_def), "mnt_cnt")
    st.session_state["df_mnt_operatiuni"] = pd.DataFrame(columns=COLS_OPERATIUNI)
    st.session_state["mnt_editor_counter"] = st.session_state.get("mnt_editor_counter", 0) + 1
    st.session_state["mnt_salvat"] = False
    st.session_state["mnt_id_salvat"] = None
    st.session_state["mnt_pdf_bytes"] = None
    st.session_state["mnt_pdf_name"] = None


def _incarca_fisa_in_draft(fisa: dict, tehnician_def: str) -> None:
    chk = _parse_json_dict(fisa.get("checklist_json"))
    data_int_raw = fisa.get("data_interventie")
    data_iso = (
        data_int_raw.strftime("%Y-%m-%d")
        if hasattr(data_int_raw, "strftime")
        else (str(data_int_raw)[:10] if data_int_raw else date.today().isoformat())
    )
    draft_nou = _defaults_mentenanta(tehnician_def)
    draft_nou.update({
        "frecventa": str(chk.get("frecventa") or "Lunară"),
        "durata_zile_custom": int(chk.get("durata_zile_custom") or 30),
        "nivel_grila": str(fisa.get("nivel_grila") or NIVELE_GRILA[0]),
        "stare_initiala": str(fisa.get("stare_initiala") or STARI_INITIALE[0]),
        "stare_finala": str(fisa.get("stare_finala") or STARI_FINALE[0]),
        "punct_lucru": str(fisa.get("punct_lucru") or ""),
        "ore_functionare": str(fisa.get("ore_functionare") or ""),
        "ore_cumulate": str(fisa.get("ore_cumulate") or ""),
        "recomandari_iiot": str(fisa.get("recomandari_iiot") or ""),
        "tehnician": str(fisa.get("tehnician") or tehnician_def),
        "verificator": str(fisa.get("verificator") or "Client"),
        "functie_verificator": str(fisa.get("functie_verificator") or "Responsabil mentenanță"),
        "data_interventie_iso": data_iso,
        "edit_fisa_id": fisa.get("id"),
    })
    reset_draft("mnt_draft", draft_nou, "mnt_cnt")
    st.session_state["df_mnt_operatiuni"] = _extrage_df_din_checklist(chk)
    st.session_state["mnt_editor_counter"] = st.session_state.get("mnt_editor_counter", 0) + 1
    st.session_state["mnt_salvat"] = False
    st.session_state["mnt_pdf_bytes"] = None


@st.dialog("🛠️ Operațiuni & Checklist Mentenanță", width="large")
def _dialog_operatiuni_mentenanta(masina_nume: str, tip_masina: str, frecventa: str) -> None:
    base_df = _normalizare_df_operatiuni(st.session_state.get("df_mnt_operatiuni"))

    c_preset1, c_preset2 = st.columns(2)
    with c_preset1:
        if st.button("⚡ Încarcă praguri implicite", use_container_width=True, key="dlg_mnt_load_praguri"):
            rows = []
            for i, p in enumerate(PRAGURI_OPERATIUNI_IMPLICITE, start=1):
                rows.append({
                    "Ordine": i,
                    "Operațiune / Verificare": f"[{p['categorie_prag']}] {p['operatiune']}",
                    "Denumire parametru": p["parametru"],
                    "Valoare": p["valoare"],
                    "UM": p["um"],
                    "Piese necesare": p["piese"],
                    "Materiale consumabile": p["consumabile"],
                    "Documentație": p["documentatie"],
                    "Efectuat": False,
                })
            st.session_state["df_mnt_operatiuni"] = _normalizare_df_operatiuni(pd.DataFrame(rows))
            st.session_state["mnt_editor_counter"] = st.session_state.get("mnt_editor_counter", 0) + 1
            st.rerun()
    with c_preset2:
        if st.button("📚 Importă din catalog DB", use_container_width=True, key="dlg_mnt_load_cat"):
            try:
                cat_rows = incarca_catalog_operatiuni_db() or []
            except Exception:
                cat_rows = []
            if not cat_rows:
                st.info("Catalogul de operațiuni din DB este gol.")
            else:
                rows = []
                for i, op in enumerate(cat_rows[:40], start=1):
                    rows.append({
                        "Ordine": i,
                        "Operațiune / Verificare": str(op.get("operatiune") or ""),
                        "Denumire parametru": str(op.get("parametru") or ""),
                        "Valoare": str(op.get("valoare") or ""),
                        "UM": str(op.get("um") or ""),
                        "Piese necesare": formateaza_piese_text(op.get("piese_json")),
                        "Materiale consumabile": formateaza_consumabile_text(op.get("consumabile_json")),
                        "Documentație": formateaza_documentatii_text(op.get("documentatii_json")),
                        "Efectuat": False,
                    })
                st.session_state["df_mnt_operatiuni"] = _normalizare_df_operatiuni(pd.DataFrame(rows))
                st.session_state["mnt_editor_counter"] = st.session_state.get("mnt_editor_counter", 0) + 1
                st.rerun()

    st.caption(f"Fișă țintă: **{construieste_nume_fisa_masina(masina_nume, tip_masina, frecventa)}**")

    edited = st.data_editor(
        base_df,
        num_rows="dynamic",
        column_config={
            "Ordine": st.column_config.NumberColumn("Ord.", min_value=1, step=1, width="small"),
            "Operațiune / Verificare": st.column_config.TextColumn("Operațiune / Verificare", required=True, width="large"),
            "Denumire parametru": st.column_config.TextColumn("Parametru", width="medium"),
            "Valoare": st.column_config.TextColumn("Valoare", width="small"),
            "UM": st.column_config.TextColumn("UM", width="small"),
            "Piese necesare": st.column_config.TextColumn("Piese", width="medium"),
            "Materiale consumabile": st.column_config.TextColumn("Consumabile", width="medium"),
            "Documentație": st.column_config.TextColumn("Doc", width="medium"),
            "Efectuat": st.column_config.CheckboxColumn("OK", default=False, width="small"),
        },
        use_container_width=True,
        key=f"dlg_mnt_editor_{st.session_state.get('mnt_editor_counter', 0)}",
    )

    if st.button("💾 Salvează checklist-ul", type="primary", use_container_width=True):
        st.session_state["df_mnt_operatiuni"] = _normalizare_df_operatiuni(edited)
        st.rerun()


def render_mentenanta() -> None:
    st.subheader("🛡️ Fișă de Mentenanță Preventivă & Audit Tehnic")

    if toast_msg := st.session_state.pop("_mnt_toast_msg", None):
        st.toast(toast_msg)

    setari = _get_setari_cached()
    tehnician_def = str(setari.get("tehnician_implicit") or "Tehnician Nexus").strip()

    init_draft("mnt_draft", _defaults_mentenanta(tehnician_def), "mnt_cnt")
    st.session_state.setdefault("mnt_salvat", False)
    st.session_state.setdefault("mnt_id_salvat", None)
    st.session_state.setdefault("mnt_pdf_bytes", None)
    st.session_state.setdefault("mnt_pdf_name", None)

    firme_db = _get_firme_cached()
    firme_dict = {
        str(f.get("nume_firma") or "").strip(): f
        for f in firme_db
        if isinstance(f, dict) and str(f.get("nume_firma") or "").strip()
    }
    if not firme_dict:
        st.warning("⚠️ Adăugați mai întâi cel puțin o firmă în modulul 'Firme'.")
        return

    if st.session_state["mnt_salvat"]:
        fid_s = st.session_state.get("mnt_id_salvat")
        st.success(f"✅ Fișa de mentenanță preventivă #{fid_s} a fost salvată cu succes.")
        c1, c2 = st.columns([1.6, 1.4])
        with c1:
            if st.session_state.get("mnt_pdf_bytes"):
                st.download_button(
                    label="📥 Descarcă PDF Mentenanță",
                    data=st.session_state["mnt_pdf_bytes"],
                    file_name=st.session_state.get("mnt_pdf_name") or f"Mentenanta_{fid_s}.pdf",
                    mime="application/pdf",
                    type="primary",
                    use_container_width=True,
                )
        with c2:
            if st.button("➕ Fișă nouă de mentenanță", use_container_width=True):
                _init_sau_reseteaza_mnt_draft(tehnician_def)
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

    if not firma_obj:
        st.info("ℹ️ Selectează o firmă din **Bara de context globală** de sus pentru a completa fișa de mentenanță.")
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

    sel_masina = str((match_masina or {}).get("denumire") or ctx_masina or OPT_MASINA_IMPLICIT).strip()
    masina_obj_id = (match_masina or {}).get("id")
    tip_masina = str((match_masina or {}).get("tip_masina") or (match_masina or {}).get("model") or "").strip()
    producator_model = " ".join(
        p for p in [
            str((match_masina or {}).get("producator") or "").strip(),
            str((match_masina or {}).get("model") or "").strip(),
        ] if p
    )
    serie_fabricatie = str((match_masina or {}).get("serie_fabricatie") or (match_masina or {}).get("serie") or "").strip()
    nr_inventar = str((match_masina or {}).get("nr_inventar") or "").strip()

    draft = st.session_state["mnt_draft"]
    edit_fisa_id = draft.get("edit_fisa_id")

    top1, top2 = st.columns([4, 1], vertical_alignment="center")
    with top1:
        prefix_edit = f"Editare Fișa #{edit_fisa_id} | " if edit_fisa_id is not None else ""
        st.caption(f"{prefix_edit}Firmă: **{sel_firma}** | Utilaj: **{sel_masina}**")
    with top2:
        if st.button("❌ Anulare Fișă", key="btn_anulare_mnt_top", use_container_width=True):
            _init_sau_reseteaza_mnt_draft(tehnician_def)
            st.session_state["_mnt_toast_msg"] = "🗑️ Datele fișei de mentenanță au fost resetate."
            st.rerun()

    k_frec, _ = lega_camp("mnt_draft", "frecventa", "Lunară", "mnt", "mnt_cnt")
    k_nivel, _ = lega_camp("mnt_draft", "nivel_grila", NIVELE_GRILA[0], "mnt", "mnt_cnt")
    k_st_init, _ = lega_camp("mnt_draft", "stare_initiala", STARI_INITIALE[0], "mnt", "mnt_cnt")
    k_st_fin, _ = lega_camp("mnt_draft", "stare_finala", STARI_FINALE[0], "mnt", "mnt_cnt")
    k_punct, _ = lega_camp("mnt_draft", "punct_lucru", "", "mnt", "mnt_cnt")
    k_ore_f, _ = lega_camp("mnt_draft", "ore_functionare", "", "mnt", "mnt_cnt")
    k_ore_c, _ = lega_camp("mnt_draft", "ore_cumulate", "", "mnt", "mnt_cnt")
    k_iiot, _ = lega_camp("mnt_draft", "recomandari_iiot", "", "mnt", "mnt_cnt")
    k_tehn, _ = lega_camp("mnt_draft", "tehnician", tehnician_def, "mnt", "mnt_cnt")
    k_verif, _ = lega_camp("mnt_draft", "verificator", "Client", "mnt", "mnt_cnt")
    k_fverif, _ = lega_camp("mnt_draft", "functie_verificator", "Responsabil mentenanță", "mnt", "mnt_cnt")
    k_zile, _ = lega_camp("mnt_draft", "durata_zile_custom", 30, "mnt", "mnt_cnt", transform=lambda x: int(x or 30))

    c_left, c_right = st.columns([2.3, 1.1])
    with c_left:
        t_audit, t_iiot = st.tabs(["📋 Audit & Planificare", "📡 Recomandări IIoT"])
        with t_audit:
            p1, p2 = st.columns(2)
            frecventa = p1.selectbox(
                "Frecvență revizie",
                options=FRECVENTE_MENTENANTA,
                key=k_frec,
                on_change=sync_camp,
                args=("mnt_draft", k_frec, "frecventa"),
            )
            punct_lucru = p2.text_input(
                "Punct de lucru / Hală",
                key=k_punct,
                on_change=sync_camp,
                args=("mnt_draft", k_punct, "punct_lucru"),
            )
            o1, o2 = st.columns(2)
            ore_functionare = o1.text_input(
                "Ore funcționare",
                key=k_ore_f,
                on_change=sync_camp,
                args=("mnt_draft", k_ore_f, "ore_functionare"),
            )
            ore_cumulate = o2.text_input(
                "Ore cumulate",
                key=k_ore_c,
                on_change=sync_camp,
                args=("mnt_draft", k_ore_c, "ore_cumulate"),
            )
        with t_iiot:
            recomandari_iiot = st.text_area(
                "Recomandări IIoT / Observații tehnice",
                height=160,
                key=k_iiot,
                on_change=sync_camp,
                args=("mnt_draft", k_iiot, "recomandari_iiot"),
            )

    with c_right:
        nivel_grila = st.selectbox(
            "Nivel grilă",
            options=NIVELE_GRILA,
            key=k_nivel,
            on_change=sync_camp,
            args=("mnt_draft", k_nivel, "nivel_grila"),
        )
        stare_initiala = st.selectbox(
            "Stare inițială",
            options=STARI_INITIALE,
            key=k_st_init,
            on_change=sync_camp,
            args=("mnt_draft", k_st_init, "stare_initiala"),
        )
        stare_finala = st.selectbox(
            "Stare finală",
            options=STARI_FINALE,
            key=k_st_fin,
            on_change=sync_camp,
            args=("mnt_draft", k_st_fin, "stare_finala"),
        )
        tehnician = st.text_input(
            "Tehnician",
            key=k_tehn,
            on_change=sync_camp,
            args=("mnt_draft", k_tehn, "tehnician"),
        )
        verificator = st.text_input(
            "Verificat de",
            key=k_verif,
            on_change=sync_camp,
            args=("mnt_draft", k_verif, "verificator"),
        )
        functie_verificator = st.text_input(
            "Funcție verificator",
            key=k_fverif,
            on_change=sync_camp,
            args=("mnt_draft", k_fverif, "functie_verificator"),
        )

    df_op = _normalizare_df_operatiuni(st.session_state.get("df_mnt_operatiuni"))
    nr_ok = int(df_op["Efectuat"].sum()) if not df_op.empty else 0

    data_int_curr = date.today()
    try:
        data_int_curr = date.fromisoformat(str(draft.get("data_interventie_iso") or "")[:10])
    except ValueError:
        pass
    urmatoarea_rev = _calculeaza_urmatoarea_revizie(data_int_curr, frecventa, int(st.session_state.get(k_zile) or 30))

    a1, a2, a3 = st.columns([1.4, 2.2, 0.9])
    with a1:
        if st.button(f"🛠️ Operațiuni ({len(df_op)} · {nr_ok} OK)", use_container_width=True):
            _dialog_operatiuni_mentenanta(sel_masina, tip_masina, frecventa)
    with a2:
        salveaza_mnt = st.button("💾 Salvează Fișa Mentenanță & PDF", type="primary", use_container_width=True)
    with a3:
        if st.button("❌ Anulare", key="btn_anulare_mnt_jos", use_container_width=True):
            _init_sau_reseteaza_mnt_draft(tehnician_def)
            st.rerun()

    if salveaza_mnt:
        operatiuni_lista = []
        for idx, r in df_op.iterrows():
            den_op = str(r.get("Operațiune / Verificare") or "").strip()
            if not den_op:
                continue
            operatiuni_lista.append({
                "Ordine": int(r.get("Ordine") or (idx + 1)),
                "Operațiune / Verificare": den_op,
                "Denumire parametru": str(r.get("Denumire parametru") or "").strip(),
                "Valoare": str(r.get("Valoare") or "").strip(),
                "UM": str(r.get("UM") or "").strip(),
                "Piese necesare": str(r.get("Piese necesare") or "").strip(),
                "Materiale consumabile": str(r.get("Materiale consumabile") or "").strip(),
                "Documentație": str(r.get("Documentație") or "").strip(),
                "Efectuat": bool(r.get("Efectuat", False)),
            })

        checklist_payload = {
            "frecventa": frecventa,
            "durata_zile_custom": int(st.session_state.get(k_zile) or 30),
            "operatiuni": operatiuni_lista,
        }

        payload = {
            "firma_id": firma_obj.get("id"),
            "masina_id": masina_obj_id,
            "firma_nume": sel_firma,
            "masina_nume": sel_masina,
            "punct_lucru": punct_lucru.strip(),
            "producator_model": producator_model,
            "serie_fabricatie": serie_fabricatie,
            "nr_inventar": nr_inventar,
            "ore_functionare": ore_functionare.strip(),
            "ore_cumulate": ore_cumulate.strip(),
            "nivel_grila": nivel_grila,
            "stare_initiala": stare_initiala,
            "stare_finala": stare_finala,
            "checklist_json": checklist_payload,
            "recomandari_iiot": recomandari_iiot.strip(),
            "tehnician": tehnician.strip(),
            "verificator": verificator.strip(),
            "functie_verificator": functie_verificator.strip(),
            "data_interventie": data_int_curr,
            "urmatoarea_revizie": urmatoarea_rev,
        }

        fid = MentenantaRepository.insert(payload)
        if not fid:
            st.error("⚠️ Nu s-a putut salva fișa de mentenanță.")
            return

        pdf_bytes = genereaza_pdf_mentenanta({
            "id": fid,
            "firma": sel_firma,
            "masina": sel_masina,
            "punct_lucru": punct_lucru.strip(),
            "producator_model": producator_model,
            "serie_fabricatie": serie_fabricatie,
            "nr_inventar": nr_inventar,
            "ore_functionare": ore_functionare.strip(),
            "ore_cumulate": ore_cumulate.strip(),
            "nivel_grila": nivel_grila,
            "stare_initiala": stare_initiala,
            "stare_finala": stare_finala,
            "frecventa": frecventa,
            "operatiuni": operatiuni_lista,
            "recomandari_iiot": recomandari_iiot.strip(),
            "tehnician": tehnician.strip(),
            "verificator": verificator.strip(),
            "functie_verificator": functie_verificator.strip(),
            "data_interventie": data_int_curr,
            "urmatoarea_revizie": urmatoarea_rev,
        })

        _init_sau_reseteaza_mnt_draft(tehnician_def)
        st.session_state["mnt_id_salvat"] = fid
        st.session_state["mnt_pdf_bytes"] = pdf_bytes
        st.session_state["mnt_pdf_name"] = f"Mentenanta_{fid}_{re.sub(r'[^A-Za-z0-9_-]+', '_', sel_firma)}.pdf"
        st.session_state["mnt_salvat"] = True
        st.rerun()

    st.markdown("---")
    st.subheader("📂 Istoric Fișe Mentenanță Preventivă")

    are_masina_in_ctx = bool(match_masina)
    mod_filtru_ctx = st.radio(
        "Mod filtrare istoric",
        options=(
            ["Context actual (Firmă + Utilaj)", "Doar firma din context", "Toate fișele"]
            if are_masina_in_ctx
            else ["Firma din context", "Toate fișele"]
        ),
        horizontal=True,
        key="mnt_hist_mod_ctx",
    )

    fh1, fh2 = st.columns([2, 3], vertical_alignment="bottom")
    with fh1:
        opts_firma = ["Toate firmele"] + list(firme_dict.keys())
        default_f = sel_firma if mod_filtru_ctx != "Toate fișele" and sel_firma in firme_dict else "Toate firmele"
        idx_f = opts_firma.index(default_f) if default_f in opts_firma else 0
        filtru_firma = st.selectbox(
            "Filtrează după firmă",
            options=opts_firma,
            index=idx_f,
            disabled=(mod_filtru_ctx != "Toate fișele"),
            key="mnt_hist_filtru_firma",
        )
    with fh2:
        filtru_txt = st.text_input(
            "Caută după utilaj, tehnician sau recomandări",
            key="mnt_hist_filtru_txt",
        ).strip().lower()

    firma_tinta_id = firma_obj.get("id")
    firma_tinta_norm = sel_firma.strip().lower()
    masina_tinta_id = match_masina.get("id") if match_masina else None
    masina_tinta_norm = sel_masina.strip().lower() if are_masina_in_ctx else ""

    fise_istoric = MentenantaRepository.get_all() or []
    fise_filtrate = []
    for row in fise_istoric:
        r_fid = row.get("firma_id")
        r_fnorm = str(row.get("firma_nume") or "").strip().lower()
        r_mid = row.get("masina_id")
        r_mnorm = str(row.get("masina_nume") or "").strip().lower()

        if mod_filtru_ctx == "Context actual (Firmă + Utilaj)":
            ok_ctx = (
                (firma_tinta_id is not None and r_fid == firma_tinta_id) or (r_fnorm == firma_tinta_norm)
            ) and (
                (masina_tinta_id is not None and r_mid == masina_tinta_id)
                or (bool(masina_tinta_norm) and r_mnorm == masina_tinta_norm)
            )
        elif mod_filtru_ctx in ("Doar firma din context", "Firma din context"):
            ok_ctx = (firma_tinta_id is not None and r_fid == firma_tinta_id) or (r_fnorm == firma_tinta_norm)
        else:
            ok_ctx = (filtru_firma == "Toate firmele") or (row.get("firma_nume") == filtru_firma)

        blob = " ".join(
            str(row.get(k) or "")
            for k in ("id", "firma_nume", "masina_nume", "tehnician", "stare_finala", "recomandari_iiot")
        ).lower()
        if ok_ctx and (not filtru_txt or filtru_txt in blob):
            fise_filtrate.append(row)

    if not fise_filtrate:
        st.info("Nu există fișe de mentenanță recurente salvate pentru filtrul selectat.")
        return

    for row in fise_filtrate[:50]:
        fid = row.get("id")
        chk = _parse_json_dict(row.get("checklist_json"))
        frec_r = chk.get("frecventa") or "Lunară"
        titlu_exp = (
            f"🛡️ Fișa #{fid} | {row.get('firma_nume') or '-'} — {row.get('masina_nume') or '-'} "
            f"| {frec_r} | {row.get('data_interventie') or ''}"
        )
        with st.expander(titlu_exp, expanded=False):
            st.write(
                f"**Stare:** {row.get('stare_initiala') or '-'} → {row.get('stare_finala') or '-'} "
                f"| **Următoarea revizie:** {row.get('urmatoarea_revizie') or '-'}"
            )
            st.write(f"**Tehnician:** {row.get('tehnician') or '-'} | **Verificat de:** {row.get('verificator') or '-'}")
            if row.get("recomandari_iiot"):
                st.text(row["recomandari_iiot"])

            df_r = _extrage_df_din_checklist(chk)
            if not df_r.empty:
                st.dataframe(df_r, use_container_width=True, hide_index=True)

            b1, b2 = st.columns([2, 1])
            with b1:
                if st.button("✏️ Încarcă în editor", key=f"mnt_load_{fid}", use_container_width=True):
                    _incarca_fisa_in_draft(row, tehnician_def)
                    st.rerun()
            with b2:
                pdf_r = genereaza_pdf_mentenanta({
                    "id": fid,
                    "firma": row.get("firma_nume") or "",
                    "masina": row.get("masina_nume") or "",
                    "punct_lucru": row.get("punct_lucru") or "",
                    "producator_model": row.get("producator_model") or "",
                    "serie_fabricatie": row.get("serie_fabricatie") or "",
                    "nr_inventar": row.get("nr_inventar") or "",
                    "ore_functionare": row.get("ore_functionare") or "",
                    "ore_cumulate": row.get("ore_cumulate") or "",
                    "nivel_grila": row.get("nivel_grila") or "",
                    "stare_initiala": row.get("stare_initiala") or "",
                    "stare_finala": row.get("stare_finala") or "",
                    "frecventa": frec_r,
                    "operatiuni": df_r.to_dict(orient="records") if not df_r.empty else [],
                    "recomandari_iiot": row.get("recomandari_iiot") or "",
                    "tehnician": row.get("tehnician") or "",
                    "verificator": row.get("verificator") or "",
                    "functie_verificator": row.get("functie_verificator") or "",
                    "data_interventie": row.get("data_interventie") or date.today(),
                    "urmatoarea_revizie": row.get("urmatoarea_revizie"),
                })
                st.download_button(
                    label=f"⬇️ PDF #{fid}",
                    data=pdf_r,
                    file_name=f"Mentenanta_{fid}.pdf",
                    mime="application/pdf",
                    key=f"mnt_pdf_{fid}",
                    use_container_width=True,
                )