# ----------------------------------
# -------pages/activitati.py--------
# ----------------------------------

import json
import logging
import threading
from datetime import datetime
from urllib.parse import quote
import pandas as pd
import streamlit as st
from repositories.documentatie_repository import DocumentatieRepository
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.piese_repository import (
    PieseRepository,
    normalizeaza_cuvinte_incrucisate,
    normalizeaza_text_compact,
)
from repositories.reparatii_repository import ReparatiiRepository
from repositories.setari_repository import SetariRepository
from services.email_service import trimite_email_raport
from services.pdf_service import genereaza_pdf
from services.sync_service import background_sync_task
from utils.context_selectie import aplica_context_la_tab, seteaza_context_selectie
from utils.draft_state import init_draft, lega_camp, reset_draft, sync_camp, widget_key

logger = logging.getLogger(__name__)

OPT_FIRMA_IMPLICIT = "-- Alege firma --"
OPT_MASINA_IMPLICIT = "Nicio mașină"
OPT_SUB_IMPLICIT = "General"
OPT_EROARE_IMPLICIT = "Niciunul"
OPT_PIESA_IMPLICIT = "-- Alege piesa --"

STATUS_CIORNA = "Ciornă"
STATUS_VERIFICAT = "Verificat / PDF emis"
STATUS_REVIZUIT = "Revizuit"

_fragment = getattr(st, "fragment", lambda fn: fn)
_dialog = getattr(st, "dialog", None)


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


@st.cache_data(ttl=30, show_spinner=False)
def _get_documentatie_cached() -> list[dict]:
    try:
        return DocumentatieRepository.get_all() or []
    except Exception as exc:
        logger.warning("Eroare la citirea documentației din cache: %s", exc)
        return []


@st.cache_data(ttl=30, show_spinner=False)
def _get_oferte_cached() -> list[dict]:
    for mod_path, cls_name in [
        ("repositories.oferte_repository", "OferteRepository"),
        ("repositories.oferte_pret_repository", "OfertePretRepository"),
        ("repositories.comercial_repository", "OferteRepository"),
    ]:
        try:
            mod = __import__(mod_path, fromlist=[cls_name])
            repo = getattr(mod, cls_name, None)
            if repo and hasattr(repo, "get_all"):
                res = repo.get_all()
                if isinstance(res, list):
                    return res
        except Exception as exc:
            logger.debug("Repository oferte indisponibil (%s.%s): %s", mod_path, cls_name, exc)
            continue
    return []


def _km_pozitiv(val) -> float:
    if val is None or str(val).strip() == "":
        return 0.0
    try:
        p = float(val)
        return p if p > 0.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _extrage_email_client(firma_obj: dict) -> str:
    if not firma_obj:
        return ""
    for k in ("email_client", "email", "mail", "adresa_email"):
        val = str(firma_obj.get(k) or "").strip()
        if val:
            return val
    return ""


def _defaults_activitati(tehnician_def: str) -> dict:
    return {
        "sel_firma": OPT_FIRMA_IMPLICIT,
        "sel_masina": OPT_MASINA_IMPLICIT,
        "sel_sub": OPT_SUB_IMPLICIT,
        "titlu_lucrare": "Intervenție tehnică",
        "simptom": "",
        "defect": "",
        "cod_eroare": OPT_EROARE_IMPLICIT,
        "solutie": "",
        "durata_min": 60,
        "tip_interventie": "reparatie",
        "stare_fin": "Funcțională",
        "tehnician": tehnician_def,
        "verificator": "Client",
        "optimizari": "",
        "ultima_firma": OPT_FIRMA_IMPLICIT,
        "edit_rec_id": None,
        "revizie_nr": 1,
        "modificat_dupa_verificare": False,
    }


def _reseteaza_stare_raport_salvat() -> None:
    st.session_state["raport_salvat"] = False
    st.session_state["raport_locked"] = False
    st.session_state["raport_draft_editabil"] = True
    st.session_state["status_raport"] = STATUS_CIORNA
    st.session_state["ultimul_id_salvat"] = None
    st.session_state["ultimul_pdf_bytes"] = None
    st.session_state["ultim_pdf_name"] = None
    st.session_state["ultim_email_client"] = ""
    st.session_state["ultim_firma_raport"] = ""
    st.session_state["ultim_masina_raport"] = ""
    st.session_state["ultim_titlu_raport"] = ""
    st.session_state["email_raport_trimis"] = False


def _init_sau_reseteaza_act_draft(tehnician_def: str) -> None:
    reset_draft("act_draft", _defaults_activitati(tehnician_def), "act_cnt")
    st.session_state["df_piese_editor"] = pd.DataFrame(
        columns=["Piesa", "Cantitate", "Tip", "Furnizor"]
    )
    st.session_state["act_editor_counter"] = st.session_state.get("act_editor_counter", 0) + 1
    st.session_state.pop("_act_ctx_aplicat", None)
    st.session_state.pop("act_piesa_selectata_catalog", None)
    st.session_state.pop("_act_cod_eroare_pending", None)
    st.session_state["_act_open_cod_eroare_dlg"] = False
    st.session_state["raport_draft_editabil"] = True
    st.session_state["raport_locked"] = False
    st.session_state["status_raport"] = STATUS_CIORNA


def _parse_piese_json(raw) -> list[dict]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            items = json.loads(raw)
        except Exception:
            items = []
    else:
        items = []

    rez = []
    for it in items:
        if not isinstance(it, dict):
            continue
        rez.append(
            {
                "Piesa": it.get("Piesa") or it.get("piesa") or "",
                "Cantitate": float(it.get("Cantitate") or it.get("cantitate") or 1.0),
                "Tip": it.get("Tip") or it.get("tip") or "Inlocuita",
                "Furnizor": it.get("Furnizor") or it.get("furnizor") or "Depozit",
            }
        )
    return rez


def _incarca_raport_in_draft(raport: dict, tehnician_def: str, pentru_revizie: bool = True) -> None:
    rev_curenta = int(raport.get("revizie_nr") or 1)
    rev_noua = rev_curenta + 1 if pentru_revizie else rev_curenta
    draft_nou = _defaults_activitati(tehnician_def)
    draft_nou.update(
        {
            "sel_firma": str(raport.get("firma") or OPT_FIRMA_IMPLICIT),
            "sel_masina": str(raport.get("masina") or OPT_MASINA_IMPLICIT),
            "sel_sub": str(raport.get("subansamblu") or OPT_SUB_IMPLICIT),
            "titlu_lucrare": str(raport.get("titlu_lucrare") or "Intervenție tehnică"),
            "simptom": str(raport.get("simptom") or ""),
            "defect": str(raport.get("defect") or ""),
            "cod_eroare": str(raport.get("cod_eroare") or OPT_EROARE_IMPLICIT),
            "solutie": str(raport.get("solutie") or ""),
            "durata_min": int(raport.get("durata_min") or 60),
            "tip_interventie": str(raport.get("tip_interventie") or "reparatie"),
            "stare_fin": str(raport.get("stare_fin") or "Funcțională"),
            "tehnician": str(raport.get("tehnician_nume") or tehnician_def),
            "verificator": str(raport.get("verificator_nume") or "Client"),
            "optimizari": str(raport.get("optimizari") or ""),
            "ultima_firma": str(raport.get("firma") or OPT_FIRMA_IMPLICIT),
            "edit_rec_id": raport.get("id"),
            "revizie_nr": rev_noua,
            "modificat_dupa_verificare": bool(pentru_revizie),
        }
    )
    reset_draft("act_draft", draft_nou, "act_cnt")
    piese_rows = _parse_piese_json(raport.get("piese_json"))
    st.session_state["df_piese_editor"] = (
        pd.DataFrame(piese_rows)
        if piese_rows
        else pd.DataFrame(columns=["Piesa", "Cantitate", "Tip", "Furnizor"])
    )
    st.session_state["act_editor_counter"] = st.session_state.get("act_editor_counter", 0) + 1
    st.session_state["raport_salvat"] = False
    st.session_state["raport_locked"] = False
    st.session_state["raport_draft_editabil"] = True
    st.session_state["status_raport"] = STATUS_REVIZUIT if pentru_revizie else STATUS_CIORNA
    st.session_state["raport_revizie"] = rev_noua
    st.session_state["ultimul_pdf_bytes"] = None
    st.session_state["ultim_pdf_name"] = None
    st.session_state["email_raport_trimis"] = False
    st.session_state["_act_warning_revizie"] = (
        "Raport deja verificat — modificarea va genera o revizie nouă."
        if pentru_revizie
        else ""
    )


def _cb_deblocheaza_pentru_corectura(tehnician_def: str) -> None:
    rid = st.session_state.get("ultimul_id_salvat")
    raport = ReparatiiRepository.get_by_id(int(rid)) if rid is not None else None
    if raport:
        _incarca_raport_in_draft(raport, tehnician_def, pentru_revizie=True)
    else:
        st.session_state["raport_salvat"] = False
        st.session_state["raport_locked"] = False
        st.session_state["raport_draft_editabil"] = True
        st.session_state["status_raport"] = STATUS_REVIZUIT
        st.session_state["ultimul_pdf_bytes"] = None
        st.session_state["ultim_pdf_name"] = None
        st.session_state["raport_revizie"] = int(st.session_state.get("raport_revizie", 1)) + 1


def _cb_anulare_activitate(tehnician_def: str) -> None:
    _reseteaza_stare_raport_salvat()
    _init_sau_reseteaza_act_draft(tehnician_def)
    st.session_state["_act_toast_msg"] = "🗑️ Datele activității au fost resetate."


def _cb_activitate_noua(tehnician_def: str) -> None:
    _reseteaza_stare_raport_salvat()
    _init_sau_reseteaza_act_draft(tehnician_def)


def _render_ecran_raport_salvat(tehnician_def: str) -> None:
    rid_s = st.session_state["ultimul_id_salvat"]
    rev_s = int(st.session_state.get("raport_revizie", 1))
    status_s = st.session_state.get("status_raport", STATUS_VERIFICAT)

    st.success(f"✅ Raportul #{rid_s} (Rev. {rev_s} — {status_s}) este salvat.")
    if st.session_state.get("raport_locked"):
        st.warning(
            f"🔒 Raportul (Rev. {rev_s}) este verificat/generat. "
            "Dacă ai greșit ceva, deblochează-l pentru a corecta și a regenera PDF-ul."
        )

    oferte_gasite = _cauta_oferte_asociate(
        firma=st.session_state.get("ultim_firma_raport", ""),
        masina=st.session_state.get("ultim_masina_raport", ""),
        titlu=st.session_state.get("ultim_titlu_raport", ""),
    )
    oferta_selectata = None
    include_oferta_in_mail = False
    if oferte_gasite:
        opt_of = list(range(len(oferte_gasite)))
        idx_of = st.selectbox(
            "Selectează oferta asociată",
            options=opt_of,
            format_func=lambda i: _format_eticheta_oferta(oferte_gasite[i], i),
            key="act_sel_oferta_asociata",
        )
        oferta_selectata = oferte_gasite[idx_of]
        include_oferta_in_mail = st.checkbox(
            "📎 Include detaliile ofertei selectate în emailul către client",
            value=True,
            key="act_include_oferta_mail",
        )

    col_act1, col_act2, col_act3, col_act4 = st.columns([1.3, 1.4, 1.7, 1.2])
    with col_act1:
        st.button(
            "✏️ Modifică / Corectează",
            use_container_width=True,
            on_click=_cb_deblocheaza_pentru_corectura,
            args=(tehnician_def,),
        )
    with col_act2:
        if st.session_state.get("ultimul_pdf_bytes"):
            st.download_button(
                label="📥 Descarcă PDF",
                data=st.session_state["ultimul_pdf_bytes"],
                file_name=st.session_state.get("ultim_pdf_name") or f"Raport_{rid_s}_rev{rev_s}.pdf",
                mime="application/pdf",
                type="secondary",
                use_container_width=True,
            )
    with col_act3:
        if not st.session_state.get("email_raport_trimis"):
            if st.button("✅ Confirmă Verificarea & Trimite Email", type="primary", use_container_width=True):
                corp_mail = f"Vă atașăm raportul de intervenție #{rid_s} (Rev. {rev_s})."
                if include_oferta_in_mail and oferta_selectata:
                    det_of = _format_eticheta_oferta(oferta_selectata, 0)
                    corp_mail += f"\n\nOfertă asociată: {det_of}"
                ok_mail, info_mail = trimite_email_raport(
                    destinatar_client=st.session_state.get("ultim_email_client", ""),
                    subiect=f"Raport #{rid_s} (Rev. {rev_s}) - {st.session_state.get('ultim_firma_raport', '')}",
                    corp_mesaj=corp_mail,
                    pdf_bytes=st.session_state["ultimul_pdf_bytes"],
                    nume_fisier=st.session_state.get("ultim_pdf_name") or f"Raport_{rid_s}_rev{rev_s}.pdf",
                )
                if ok_mail:
                    ReparatiiRepository.marcheaza_verificat(int(rid_s), verificat_de=tehnician_def)
                    st.session_state["email_raport_trimis"] = True
                    st.session_state["status_raport"] = STATUS_VERIFICAT
                    st.session_state["raport_locked"] = True
                    st.session_state["raport_draft_editabil"] = False
                    st.session_state["_email_trimis_info"] = info_mail
                else:
                    st.error(f"⚠️ Eroare la trimiterea emailului: {info_mail}")
    with col_act4:
        st.button(
            "➕ Activitate nouă",
            use_container_width=True,
            on_click=_cb_activitate_noua,
            args=(tehnician_def,),
        )


def _render_istoric_rapoarte_editabile(tehnician_def: str) -> None:
    with st.expander("📂 Istoric Rapoarte Salvate (Editează / Revizie nouă)", expanded=False):
        rapoarte = ReparatiiRepository.get_all() or []
        if not rapoarte:
            st.caption("Nu există rapoarte salvate.")
            return
        for rep in rapoarte[:25]:
            rid = rep.get("id")
            rev_nr = int(rep.get("revizie_nr") or 1)
            st_rep = rep.get("status_raport") or STATUS_CIORNA
            c1, c2 = st.columns([4.0, 1.2], vertical_alignment="center")
            with c1:
                st.write(
                    f"**#{rid}** | {rep.get('firma') or '-'} — {rep.get('masina') or '-'} "
                    f"| Rev. {rev_nr} | *{st_rep}*"
                )
            with c2:
                st.button(
                    "✏️ Editează",
                    key=f"btn_edit_rep_{rid}",
                    use_container_width=True,
                    on_click=_incarca_raport_in_draft,
                    args=(rep, tehnician_def, st_rep == STATUS_VERIFICAT),
                )


def _cauta_oferte_asociate(firma: str, masina: str = "", titlu: str = "") -> list[dict]:
    firma_low = str(firma or "").strip().lower()
    if not firma_low:
        return []
    toate_oferte = _get_oferte_cached()
    return [
        of for of in toate_oferte
        if isinstance(of, dict)
        and firma_low in " ".join(str(of.get(k) or "") for k in ("firma", "nume_firma", "client", "denumire_firma")).lower()
    ]


def _format_eticheta_oferta(of: dict, idx: int) -> str:
    cod = of.get("numar") or of.get("cod") or of.get("nr_oferta") or of.get("id") or (idx + 1)
    titlu = of.get("titlu") or of.get("denumire") or of.get("obiect") or "Ofertă"
    return f"#{cod} — {titlu}"


def _ruleaza_sync_fundal(payload: dict) -> None:
    try:
        background_sync_task(payload)
    except Exception as exc:
        logger.exception("Eroare la sincronizarea în fundal pentru raportul #%s: %s", payload.get("id"), exc)


def render_activitati() -> None:
    st.subheader("📝 Activități Zilnice & Raport Intervenție Tehnică")

    if toast_msg := st.session_state.pop("_act_toast_msg", None):
        st.toast(toast_msg)

    setari_act = _get_setari_cached()
    tehnician_def = setari_act.get("tehnician_implicit") or "Tehnician Nexus"

    init_draft("act_draft", _defaults_activitati(tehnician_def), "act_cnt")
    st.session_state.setdefault("raport_salvat", False)
    st.session_state.setdefault("raport_locked", False)
    st.session_state.setdefault("raport_draft_editabil", True)
    st.session_state.setdefault("raport_revizie", 1)
    st.session_state.setdefault("status_raport", STATUS_CIORNA)
    st.session_state.setdefault("email_raport_trimis", False)

    if st.session_state["raport_salvat"]:
        _render_ecran_raport_salvat(tehnician_def)
        _render_istoric_rapoarte_editabile(tehnician_def)
        return

    draft = st.session_state["act_draft"]
    is_editable = bool(st.session_state.get("raport_draft_editabil", True)) and not bool(
        st.session_state.get("raport_locked", False)
    )

    if warn_rev := st.session_state.pop("_act_warning_revizie", ""):
        st.warning(f"⚠️ {warn_rev}")

    if draft.get("edit_rec_id") is not None:
        st.info(
            f"✏️ **Editare raport #{draft.get('edit_rec_id')}** — "
            f"Revizia țintă: **Rev. {int(draft.get('revizie_nr') or 1)}** | "
            f"Status: **{st.session_state.get('status_raport', STATUS_REVIZUIT)}**"
        )

    firme_db = _get_firme_cached()
    if not firme_db:
        st.warning("⚠️ Adăugați cel puțin o firmă în tabul de Firme.")
        return

    firme_dict = {f["nume_firma"]: f for f in firme_db if isinstance(f, dict) and f.get("nume_firma")}
    optiuni_firme = [OPT_FIRMA_IMPLICIT] + list(firme_dict.keys())

    top_a1, top_a2 = st.columns([4, 1], vertical_alignment="center")
    with top_a1:
        st.caption(
            f"Status curent: **{st.session_state.get('status_raport', STATUS_CIORNA)}** | "
            f"Revizia: **Rev. {int(draft.get('revizie_nr') or 1)}**"
        )
    with top_a2:
        st.button(
            "❌ Anulare Activitate",
            key="btn_anulare_act",
            use_container_width=True,
            on_click=_cb_anulare_activitate,
            args=(tehnician_def,),
        )

    k_firma, _ = lega_camp("act_draft", "sel_firma", OPT_FIRMA_IMPLICIT, "act", "act_cnt")
    c_sel1, c_sel2, c_sel3 = st.columns(3)
    with c_sel1:
        sel_firma = st.selectbox(
            "1. Alege Firma",
            options=optiuni_firme,
            key=k_firma,
            disabled=not is_editable,
            on_change=sync_camp,
            args=("act_draft", k_firma, "sel_firma"),
        )

    if sel_firma == OPT_FIRMA_IMPLICIT:
        seteaza_context_selectie(firma=None, masina=None)
        _render_istoric_rapoarte_editabile(tehnician_def)
        return

    firma_obj = firme_dict[sel_firma]
    email_client_sel = _extrage_email_client(firma_obj)
    masini_db = _get_masini_by_firma_cached(firma_obj.get("id"))
    masini_nume = [m["denumire"] for m in masini_db if isinstance(m, dict) and m.get("denumire")] or [OPT_MASINA_IMPLICIT]

    k_masina, _ = lega_camp("act_draft", "sel_masina", OPT_MASINA_IMPLICIT, "act", "act_cnt")
    with c_sel2:
        sel_masina = st.selectbox(
            "2. Alege Mașina",
            options=masini_nume,
            key=k_masina,
            disabled=not is_editable,
            on_change=sync_camp,
            args=("act_draft", k_masina, "sel_masina"),
        )

    k_sub, _ = lega_camp("act_draft", "sel_sub", OPT_SUB_IMPLICIT, "act", "act_cnt")
    with c_sel3:
        sel_subansamblu = st.text_input(
            "3. Subansamblu",
            key=k_sub,
            disabled=not is_editable,
            on_change=sync_camp,
            args=("act_draft", k_sub, "sel_sub"),
        )

    k_titlu, _ = lega_camp("act_draft", "titlu_lucrare", "Intervenție tehnică", "act", "act_cnt")
    titlu_lucrare = st.text_input("Titlu", key=k_titlu, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_titlu, "titlu_lucrare"))

    k_simptom, _ = lega_camp("act_draft", "simptom", "", "act", "act_cnt")
    simptom = st.text_area("Simptom", key=k_simptom, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_simptom, "simptom"))

    k_defect, _ = lega_camp("act_draft", "defect", "", "act", "act_cnt")
    defect = st.text_area("Defect", key=k_defect, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_defect, "defect"))

    k_sol, _ = lega_camp("act_draft", "solutie", "", "act", "act_cnt")
    solutie = st.text_area("Activități efectuate", key=k_sol, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_sol, "solutie"))

    k_opt, _ = lega_camp("act_draft", "optimizari", "", "act", "act_cnt")
    optimizari = st.text_area("Recomandări", key=k_opt, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_opt, "optimizari"))

    c_dur, c_tip, c_stare = st.columns(3)
    k_dur, _ = lega_camp("act_draft", "durata_min", 60, "act", "act_cnt", transform=lambda x: int(x or 60))
    durata_min = c_dur.number_input("Durată (min)", step=15, key=k_dur, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_dur, "durata_min"))

    k_tip, _ = lega_camp("act_draft", "tip_interventie", "reparatie", "act", "act_cnt")
    tip_interventie = c_tip.selectbox("Tip", options=["reparatie", "diagnostic", "consultanta"], key=k_tip, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_tip, "tip_interventie"))

    k_stare, _ = lega_camp("act_draft", "stare_fin", "Funcțională", "act", "act_cnt")
    stare_fin = c_stare.selectbox("Stare Finală", options=["Funcțională", "În testare", "Oprită / Necesar piese"], key=k_stare, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_stare, "stare_fin"))

    c_t1, c_t2 = st.columns(2)
    k_tehn, _ = lega_camp("act_draft", "tehnician", tehnician_def, "act", "act_cnt")
    tehnician = c_t1.text_input("Tehnician", key=k_tehn, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_tehn, "tehnician"))

    k_verif, _ = lega_camp("act_draft", "verificator", "Client", "act", "act_cnt")
    verificator = c_t2.text_input("Verificat de", key=k_verif, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_verif, "verificator"))

    df_piese = st.session_state.get("df_piese_editor")
    piese_valide = df_piese.to_dict(orient="records") if isinstance(df_piese, pd.DataFrame) else []

    este_revizie_noua = draft.get("edit_rec_id") is not None
    label_btn_salvare = (
        f"📄 Regenerează PDF (Revizia {int(draft.get('revizie_nr') or 2)})"
        if este_revizie_noua
        else "💾 Salvează Activitatea & Generează PDF"
    )

    if st.button(label_btn_salvare, type="primary", use_container_width=True, disabled=not is_editable):
        rev_curenta = int(draft.get("revizie_nr") or 1)
        modificat_post_ver = bool(draft.get("modificat_dupa_verificare", False))
        status_nou = STATUS_REVIZUIT if modificat_post_ver else STATUS_CIORNA

        data_rep = {
            "firma": sel_firma,
            "masina": sel_masina,
            "subansamblu": sel_subansamblu,
            "defect": defect,
            "cod_eroare": draft.get("cod_eroare", OPT_EROARE_IMPLICIT),
            "piese_valide": piese_valide,
            "titlu_lucrare": titlu_lucrare,
            "simptom": simptom,
            "solutie": solutie,
            "stare_fin": stare_fin,
            "durata_min": durata_min,
            "optimizari": optimizari,
            "tehnician_nume": tehnician,
            "verificator_nume": verificator,
            "tip_interventie": tip_interventie,
            "revizie_nr": rev_curenta,
            "modificat_dupa_verificare": modificat_post_ver,
            "status_raport": status_nou,
        }

        if este_revizie_noua:
            rid = int(draft["edit_rec_id"])
            ReparatiiRepository.update(rid, data_rep)
        else:
            rid = ReparatiiRepository.insert(data_rep)

        if not rid:
            st.error("⚠️ Nu s-a putut salva raportul în baza de date.")
            return

        pdf_bytes = genereaza_pdf(
            {
                "id": rid,
                "revizie_nr": rev_curenta,
                "client": sel_firma,
                "masina": sel_masina,
                "subansamblu": sel_subansamblu,
                "durata": durata_min,
                "stare_finala": stare_fin,
                "titlu": titlu_lucrare,
                "simptom": simptom,
                "defect": defect,
                "solutie": solutie,
                "optimizari": optimizari,
                "tehnician": tehnician,
                "verificator": verificator,
                "data": datetime.now(),
                "tip_interventie": tip_interventie,
            }
        )

        st.session_state["ultimul_id_salvat"] = rid
        st.session_state["raport_revizie"] = rev_curenta
        st.session_state["status_raport"] = status_nou
        st.session_state["ultimul_pdf_bytes"] = pdf_bytes
        st.session_state["ultim_pdf_name"] = f"Raport_{rid}_rev{rev_curenta}.pdf"
        st.session_state["ultim_email_client"] = email_client_sel
        st.session_state["ultim_firma_raport"] = sel_firma
        st.session_state["ultim_masina_raport"] = sel_masina
        st.session_state["ultim_titlu_raport"] = titlu_lucrare
        st.session_state["email_raport_trimis"] = False
        st.session_state["raport_locked"] = True
        st.session_state["raport_draft_editabil"] = False
        st.session_state["raport_salvat"] = True

        threading.Thread(
            target=_ruleaza_sync_fundal,
            args=(
                {
                    "status": "nefacturat",
                    "id": str(rid),
                    "revizie": rev_curenta,
                    "data": datetime.now().strftime("%Y-%m-%d"),
                    "tip_interventie": tip_interventie,
                    "ora": f"{durata_min} min",
                    "firma": sel_firma,
                    "masina": sel_masina,
                    "tehnician": tehnician,
                    "verificator": verificator,
                },
            ),
            daemon=True,
        ).start()
        st.rerun()

    _render_istoric_rapoarte_editabile(tehnician_def)
