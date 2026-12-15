# ----------------------------------------------------------
# ------- pages/audit_masina.py ----------------------------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime
from typing import Any
import pandas as pd
import streamlit as st

from repositories.audit_masina_repository import (
    DOMENII_AUDIT_IMPLICITE,
    OPT_NIVEL_RISC,
    OPT_PRIORITATE_MASURA,
    OPT_RESPONSABIL_MASURA,
    OPT_STARE_DOMENIU,
    OPT_STARE_GENERALA,
    AuditMasinaRepository,
    payload_audit_implicit,
)
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from utils.generator_raport_audit import genereaza_pdf_raport_audit

SESSION_AUDIT_DATA_KEY = "_audit_masina_draft_data"
SESSION_AUDIT_ID_KEY = "_audit_masina_draft_id"
SESSION_AUDIT_INCOMPLET_KEY = "_audit_masina_draft_incomplet"
SESSION_MODAL_KEY = "_audit_masina_active_modal"


def _initializare_si_autosave_draft() -> dict[str, Any]:
    AuditMasinaRepository.ensure_tables()
    if SESSION_AUDIT_DATA_KEY not in st.session_state:
        nr_default = f"AUD-{datetime.now().strftime('%Y%m%d-%H%M')}"
        st.session_state[SESSION_AUDIT_DATA_KEY] = payload_audit_implicit(
            nr_raport=nr_default,
            data_raport=date.today().isoformat(),
        )
    st.session_state.setdefault(SESSION_AUDIT_ID_KEY, None)
    st.session_state.setdefault(SESSION_AUDIT_INCOMPLET_KEY, True)
    return st.session_state[SESSION_AUDIT_DATA_KEY]


def _autosave_in_db(data_audit: dict[str, Any]) -> None:
    """
    Autosave la nivel de pagină: asigură firma și mașina (marcându-le incomplete dacă nu existau)
    și salvează ciorna auditului fără a cere câmpuri obligatorii.
    """
    info = data_audit.get("info") or {}
    firma_nume = str(info.get("beneficiar") or "").strip()
    masina_nume = str(info.get("echipament") or "").strip()
    model_serie = str(info.get("model_serie") or "").strip()
    locatie = str(info.get("locatie_sectie") or "").strip()

    firma_id, firma_noua_incomp = AuditMasinaRepository.gaseste_sau_creeaza_firma_incompleta(firma_nume)
    masina_id, masina_noua_incomp = AuditMasinaRepository.gaseste_sau_creeaza_masina_incompleta(
        firma_id=firma_id,
        denumire_masina=masina_nume,
        model_serie=model_serie,
        locatie_sectie=locatie,
    )

    este_incomplet = bool(
        firma_noua_incomp
        or masina_noua_incomp
        or not firma_nume
        or not masina_nume
        or st.session_state.get(SESSION_AUDIT_INCOMPLET_KEY, True)
    )

    audit_id_curent = st.session_state.get(SESSION_AUDIT_ID_KEY)
    nou_id = AuditMasinaRepository.salveaza_sau_actualizeaza_audit(
        audit_id=audit_id_curent,
        firma_id=firma_id,
        masina_id=masina_id,
        firma_nume=firma_nume,
        masina_nume=masina_nume,
        date_audit=data_audit,
        este_incomplet=este_incomplet,
    )
    st.session_state[SESSION_AUDIT_ID_KEY] = nou_id
    st.session_state[SESSION_AUDIT_INCOMPLET_KEY] = este_incomplet


# ---------------- FERESTRE POP-UP (@st.dialog) PER SECȚIUNE ----------------

@st.dialog("1. Informații Generale Raport (Autosave)")
def _dialog_info_generale(data_audit: dict[str, Any]) -> None:
    info = dict(data_audit.get("info") or {})

    firme_db = FirmeRepository.get_all() or []
    firme_existente = sorted(
        {str(f["nume_firma"]).strip() for f in firme_db if str(f.get("nume_firma") or "").strip()},
        key=lambda x: x.lower(),
    )

    st.caption("Poți alege o firmă existentă sau scrie direct una nouă — dacă lipsește, se va crea ca **INCOMPLET**.")
    if firme_existente:
        firma_aleasa_dd = st.selectbox(
            "Alege firmă existentă (opțional)",
            options=["— Scriu manual / Firmă nouă —", *firme_existente],
            key="audit_dlg_firma_dd",
        )
        if firma_aleasa_dd != "— Scriu manual / Firmă nouă —" and not info.get("beneficiar"):
            info["beneficiar"] = firma_aleasa_dd

    beneficiar = st.text_input("Beneficiar / Client", value=str(info.get("beneficiar") or ""))

    masini_existente: list[dict[str, Any]] = []
    if beneficiar.strip():
        firma_match = next(
            (f for f in firme_db if str(f.get("nume_firma") or "").strip().lower() == beneficiar.strip().lower()),
            None,
        )
        if firma_match:
            masini_existente = MasiniRepository.get_by_firma(int(firma_match["id"])) or []

    if masini_existente:
        opt_m = ["— Scriu manual / Mașină nouă —"] + [str(m.get("denumire") or "") for m in masini_existente if m.get("denumire")]
        m_dd = st.selectbox("Alege mașină existentă (opțional)", options=opt_m, key="audit_dlg_masina_dd")
        if m_dd != "— Scriu manual / Mașină nouă —" and not info.get("echipament"):
            m_obj = next((m for m in masini_existente if str(m.get("denumire") or "") == m_dd), {})
            info["echipament"] = m_dd
            if not info.get("model_serie"):
                info["model_serie"] = f"{m_obj.get('tip_masina') or ''} / {m_obj.get('serie') or ''}".strip(" /")
            if not info.get("locatie_sectie"):
                info["locatie_sectie"] = str(m_obj.get("locatie_utilaj") or "")

    c1, c2 = st.columns(2)
    with c1:
        nr_raport = st.text_input("Nr. Raport", value=str(info.get("nr_raport") or ""))
        echipament = st.text_input("Echipament auditat", value=str(info.get("echipament") or ""))
        locatie_sectie = st.text_input("Locație / Secție", value=str(info.get("locatie_sectie") or ""))
        echipa_audit = st.text_input("Echipa de audit", value=str(info.get("echipa_audit") or ""))
    with c2:
        data_raport = st.text_input("Data raport", value=str(info.get("data_raport") or date.today().isoformat()))
        model_serie = st.text_input("Model / Serie", value=str(info.get("model_serie") or ""))
        referinta_fisa = st.text_input("Referință Fișă Audit", value=str(info.get("referinta_fisa") or "FA-MEC-01"))
        st_idx = OPT_STARE_GENERALA.index(info["status_general"]) if info.get("status_general") in OPT_STARE_GENERALA else 0
        status_general = st.selectbox("Status general utilaj", options=list(OPT_STARE_GENERALA), index=st_idx)

    if st.button("💾 Salvează Secțiunea", type="primary", use_container_width=True):
        data_audit["info"] = {
            "beneficiar": beneficiar.strip(),
            "nr_raport": nr_raport.strip(),
            "data_raport": data_raport.strip(),
            "echipament": echipament.strip(),
            "model_serie": model_serie.strip(),
            "locatie_sectie": locatie_sectie.strip(),
            "referinta_fisa": referinta_fisa.strip(),
            "echipa_audit": echipa_audit.strip(),
            "status_general": status_general,
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("2. Rezumat Executiv & Scor de Stare Tehnică")
def _dialog_rezumat_domenii(data_audit: dict[str, Any]) -> None:
    domenii_actuale = list(data_audit.get("rezumat_domenii") or DOMENII_AUDIT_IMPLICITE)
    noi_domenii: list[dict[str, str]] = []

    for idx, dom in enumerate(domenii_actuale):
        st.markdown(f"**{dom.get('domeniu') or f'Domeniu {idx + 1}'}**")
        d1, d2, d3 = st.columns([1.1, 1.1, 2.2])
        with d1:
            st_val = dom.get("stare") if dom.get("stare") in OPT_STARE_DOMENIU else "Bună"
            stare = st.selectbox(
                "Stare generală",
                options=list(OPT_STARE_DOMENIU),
                index=list(OPT_STARE_DOMENIU).index(st_val),
                key=f"dlg_dom_stare_{idx}",
            )
        with d2:
            r_val = dom.get("risc") if dom.get("risc") in OPT_NIVEL_RISC else "Scăzut"
            risc = st.selectbox(
                "Nivel risc",
                options=list(OPT_NIVEL_RISC),
                index=list(OPT_NIVEL_RISC).index(r_val),
                key=f"dlg_dom_risc_{idx}",
            )
        with d3:
            obs = st.text_input(
                "Observație cheie",
                value=str(dom.get("observatie") or ""),
                key=f"dlg_dom_obs_{idx}",
            )
        noi_domenii.append({
            "domeniu": str(dom.get("domeniu") or f"Domeniu {idx + 1}"),
            "stare": stare,
            "risc": risc,
            "observatie": obs.strip(),
        })

    if st.button("💾 Salvează Rezumatul", type="primary", use_container_width=True):
        data_audit["rezumat_domenii"] = noi_domenii
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("3.1. Mecanică Generală, Ghidaje & Cutie de Viteze")
def _dialog_mecanica(data_audit: dict[str, Any]) -> None:
    mec = dict(data_audit.get("mecanica") or {})
    ulei = st.text_area(
        "Stare ulei și lubrifiere (nivel, aspect, impurități/așchii)",
        value=str(mec.get("ulei_lubrifiere") or ""),
        height=85,
    )
    jocuri = st.text_area(
        "Măsurători jocuri / comparator (joc flanc roți dințate, joc axial/radial arbore)",
        value=str(mec.get("masuratori_jocuri") or ""),
        height=85,
    )
    comp = st.text_area(
        "Comportament în funcționare (zgomote/bătăi pe trepte, ghidaje, șuruburi, universal)",
        value=str(mec.get("comportament_functionare") or ""),
        height=85,
    )
    if st.button("💾 Salvează Secțiunea Mecanică", type="primary", use_container_width=True):
        data_audit["mecanica"] = {
            "ulei_lubrifiere": ulei.strip(),
            "masuratori_jocuri": jocuri.strip(),
            "comportament_functionare": comp.strip(),
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("3.2. Tablou Electric & Concluzii Termoviziune (IR)")
def _dialog_electric(data_audit: dict[str, Any]) -> None:
    el = dict(data_audit.get("electric") or {})
    zone = st.text_area(
        "Zone fierbinți identificate (siguranțe, contactoare, cleme, variatoare, poziție schemă)",
        value=str(el.get("zone_fierbinti") or ""),
        height=85,
    )
    temp_ir = st.text_area(
        "Temperaturi înregistrate / Termoviziune IR (T max măsurată vs referință, °C)",
        value=str(el.get("temperaturi_ir") or ""),
        height=85,
    )
    conf = st.text_area(
        "Conformitate electrică și siguranță (E-Stop, ventilație tablou, împământare)",
        value=str(el.get("conformitate_siguranta") or ""),
        height=85,
    )
    if st.button("💾 Salvează Secțiunea Electric / IR", type="primary", use_container_width=True):
        data_audit["electric"] = {
            "zone_fierbinti": zone.strip(),
            "temperaturi_ir": temp_ir.strip(),
            "conformitate_siguranta": conf.strip(),
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("3.3. Automatizare (PLC, Ladder Diagram & Variatoare)")
def _dialog_automatizare(data_audit: dict[str, Any]) -> None:
    auto = dict(data_audit.get("automatizare") or {})
    plc = st.text_area(
        "Diagnosticare PLC (model PLC, cod sursă Ladder, rutine logare/istoric erori)",
        value=str(auto.get("diagnostic_plc") or ""),
        height=85,
    )
    var = st.text_area(
        "Diagnosticare Variatoare (erori extrase, parametri, stare comunicație)",
        value=str(auto.get("diagnostic_variatoare") or ""),
        height=85,
    )
    rec = st.text_area(
        "Recomandări diagnoză (blocuri alarmare/istoric PLC, backup-uri)",
        value=str(auto.get("recomandari_diagnoza") or ""),
        height=85,
    )
    if st.button("💾 Salvează Secțiunea Automatizare", type="primary", use_container_width=True):
        data_audit["automatizare"] = {
            "diagnostic_plc": plc.strip(),
            "diagnostic_variatoare": var.strip(),
            "recomandari_diagnoza": rec.strip(),
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("3.4. Putere de Rezervă (UPS) & Infrastructură IT")
def _dialog_ups_it(data_audit: dict[str, Any]) -> None:
    ups = dict(data_audit.get("ups_it") or {})
    cont = st.text_area(
        "Continuitate alimentare (stare baterii UPS, protecții supratensiune, stabilitate tensiune)",
        value=str(ups.get("continuitate_ups") or ""),
        height=95,
    )
    net = st.text_area(
        "Conectivitate și rețea (rețea industrială, integrare SCADA/MES, securizare acces)",
        value=str(ups.get("conectivitate_retea") or ""),
        height=95,
    )
    if st.button("💾 Salvează Secțiunea UPS & IT", type="primary", use_container_width=True):
        data_audit["ups_it"] = {
            "continuitate_ups": cont.strip(),
            "conectivitate_retea": net.strip(),
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("4. Plan de Măsuri Corective & Recomandări")
def _dialog_masuri_corective(data_audit: dict[str, Any]) -> None:
    masuri_c = list(data_audit.get("masuri_corective") or [])
    while len(masuri_c) < 5:
        idx_n = len(masuri_c) + 1
        masuri_c.append({
            "nr": idx_n,
            "masura": "",
            "prioritate": "Urgent (0-7 zile)",
            "termen": "",
            "responsabil": "Client / Furnizor",
        })

    rez_masuri: list[dict[str, Any]] = []
    for i, item in enumerate(masuri_c):
        with st.container(border=True):
            c_m, c_p, c_t, c_r = st.columns([2.2, 1.2, 1.0, 1.1])
            with c_m:
                m_txt = st.text_input(f"Măsură #{i + 1}", value=str(item.get("masura") or ""), key=f"dlg_m_txt_{i}")
            with c_p:
                p_cur = item.get("prioritate") if item.get("prioritate") in OPT_PRIORITATE_MASURA else OPT_PRIORITATE_MASURA[0]
                p_val = st.selectbox("Prioritate", options=list(OPT_PRIORITATE_MASURA), index=list(OPT_PRIORITATE_MASURA).index(p_cur), key=f"dlg_m_pr_{i}")
            with c_t:
                t_val = st.text_input("Termen propus", value=str(item.get("termen") or ""), key=f"dlg_m_tr_{i}")
            with c_r:
                r_cur = item.get("responsabil") if item.get("responsabil") in OPT_RESPONSABIL_MASURA else OPT_RESPONSABIL_MASURA[2]
                r_val = st.selectbox("Responsabil", options=list(OPT_RESPONSABIL_MASURA), index=list(OPT_RESPONSABIL_MASURA).index(r_cur), key=f"dlg_m_rs_{i}")
            rez_masuri.append({
                "nr": i + 1,
                "masura": m_txt.strip(),
                "prioritate": p_val,
                "termen": t_val.strip(),
                "responsabil": r_val,
            })

    if st.button("💾 Salvează Măsurile Corective", type="primary", use_container_width=True):
        data_audit["masuri_corective"] = rez_masuri
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


@st.dialog("5. Concluzii Finale, Opțiuni A / B & Semnături")
def _dialog_concluzii(data_audit: dict[str, Any]) -> None:
    conc = dict(data_audit.get("concluzii") or {})
    opt_a = st.text_area("Opțiunea A: Intervenții punctuale imediate", value=str(conc.get("optiunea_a") or ""), height=105)
    opt_b = st.text_area("Opțiunea B: Proiect pilot de modernizare și monitorizare", value=str(conc.get("optiunea_b") or ""), height=105)

    s1, s2 = st.columns(2)
    with s1:
        st.markdown("**Elaborat / Auditor Tehnic**")
        aud_nume = st.text_input("Nume și prenume auditor", value=str(conc.get("auditor_nume") or ""))
        aud_func = st.text_input("Funcția auditor", value=str(conc.get("auditor_functie") or ""))
        aud_semn = st.text_input("Data și semnătura auditor", value=str(conc.get("auditor_data_semnatura") or ""))
    with s2:
        st.markdown("**Acceptat / Beneficiar**")
        ben_nume = st.text_input("Nume și prenume beneficiar", value=str(conc.get("beneficiar_nume") or ""))
        ben_func = st.text_input("Funcția beneficiar", value=str(conc.get("beneficiar_functie") or ""))
        ben_semn = st.text_input("Data și semnătura beneficiar", value=str(conc.get("beneficiar_data_semnatura") or ""))

    if st.button("💾 Salvează Concluziile", type="primary", use_container_width=True):
        data_audit["concluzii"] = {
            **conc,
            "optiunea_a": opt_a,
            "optiunea_b": opt_b,
            "auditor_nume": aud_nume.strip(),
            "auditor_functie": aud_func.strip(),
            "auditor_data_semnatura": aud_semn.strip(),
            "beneficiar_nume": ben_nume.strip(),
            "beneficiar_functie": ben_func.strip(),
            "beneficiar_data_semnatura": ben_semn.strip(),
        }
        st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
        _autosave_in_db(data_audit)
        st.session_state[SESSION_MODAL_KEY] = None
        st.rerun()


def _deschide_modal_activ(data_audit: dict[str, Any]) -> None:
    modal = st.session_state.get(SESSION_MODAL_KEY)
    if modal == "info":
        _dialog_info_generale(data_audit)
    elif modal == "rezumat":
        _dialog_rezumat_domenii(data_audit)
    elif modal == "mecanica":
        _dialog_mecanica(data_audit)
    elif modal == "electric":
        _dialog_electric(data_audit)
    elif modal == "automatizare":
        _dialog_automatizare(data_audit)
    elif modal == "ups_it":
        _dialog_ups_it(data_audit)
    elif modal == "masuri":
        _dialog_masuri_corective(data_audit)
    elif modal == "concluzii":
        _dialog_concluzii(data_audit)


# ---------------- PAGINA PRINCIPALĂ AUDIT MAȘINĂ ----------------

def render_audit_masina() -> None:
    st.subheader("🧾 Raport Audit Tehnic & Diagnosticare Echipament")
    data_audit = _initializare_si_autosave_draft()

    # Autosave continuu la fiecare randare / interacțiune în pagină
    _autosave_in_db(data_audit)

    info = data_audit.get("info") or {}
    este_incomp = bool(st.session_state.get(SESSION_AUDIT_INCOMPLET_KEY, True))

    top_c1, top_c2, top_c3 = st.columns([3.2, 1.2, 1.2], vertical_alignment="center")
    with top_c1:
        st.caption(
            "💾 **Autosave activ:** Câmpurile rămân completate chiar dacă ieși din pagină. "
            "Firma și mașina nouă se salvează ca **INCOMPLET** pentru revizuire ulterioară."
        )
    with top_c2:
        if st.button("🆕 Audit Nou", use_container_width=True, key="audit_btn_nou"):
            nr_nou = f"AUD-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            st.session_state[SESSION_AUDIT_DATA_KEY] = payload_audit_implicit(nr_raport=nr_nou)
            st.session_state[SESSION_AUDIT_ID_KEY] = None
            st.session_state[SESSION_AUDIT_INCOMPLET_KEY] = True
            st.rerun()
    with top_c3:
        marcat_label = "✅ Marchează Complet" if este_incomp else "⚠️ Marchează Incomplet"
        if st.button(marcat_label, use_container_width=True, key="audit_btn_toggle_incomplet"):
            st.session_state[SESSION_AUDIT_INCOMPLET_KEY] = not este_incomp
            _autosave_in_db(data_audit)
            st.rerun()

    if este_incomp:
        st.warning(
            "⚠️ **Audit / Înregistrare marcată INCOMPLET** — poți continua oricând completarea fără câmpuri obligatorii blocante."
        )

    # Bară rapidă de completare directă Firmă & Mașină (fără a deschide pop-up dacă ești pe fugă)
    with st.container(border=True):
        q1, q2, q3 = st.columns([1.6, 1.6, 1.0], vertical_alignment="bottom")
        with q1:
            f_val = st.text_input(
                "Firmă / Beneficiar (rapid)",
                value=str(info.get("beneficiar") or ""),
                placeholder="Scrie numele firmei...",
                key="audit_quick_firma",
            )
        with q2:
            m_val = st.text_input(
                "Mașină / Echipament (rapid)",
                value=str(info.get("echipament") or ""),
                placeholder="Scrie denumirea utilajului...",
                key="audit_quick_masina",
            )
        with q3:
            if st.button("💾 Salvează Rapid", type="primary", use_container_width=True, key="audit_btn_quick_save"):
                data_audit["info"]["beneficiar"] = f_val.strip()
                data_audit["info"]["echipament"] = m_val.strip()
                st.session_state[SESSION_AUDIT_DATA_KEY] = data_audit
                _autosave_in_db(data_audit)
                st.success("✅ Salvat (cu marcare INCOMPLET dacă firma/mașina nu existau sau lipseau detalii).")
                st.rerun()

    st.markdown("### 🧩 Completează Secțiunile (fereastră pop-up dedicată)")

    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("1️⃣ Informații Generale", use_container_width=True, key="open_modal_info"):
            st.session_state[SESSION_MODAL_KEY] = "info"
            st.rerun()
    with b2:
        if st.button("2️⃣ Rezumat & Scor Domenii", use_container_width=True, key="open_modal_rezumat"):
            st.session_state[SESSION_MODAL_KEY] = "rezumat"
            st.rerun()
    with b3:
        if st.button("3.1️⃣ Mecanică & Cutie Viteze", use_container_width=True, key="open_modal_mec"):
            st.session_state[SESSION_MODAL_KEY] = "mecanica"
            st.rerun()
    with b4:
        if st.button("3.2️⃣ Electric & Termoviziune", use_container_width=True, key="open_modal_el"):
            st.session_state[SESSION_MODAL_KEY] = "electric"
            st.rerun()

    b5, b6, b7, b8 = st.columns(4)
    with b5:
        if st.button("3.3️⃣ PLC & Variatoare", use_container_width=True, key="open_modal_auto"):
            st.session_state[SESSION_MODAL_KEY] = "automatizare"
            st.rerun()
    with b6:
        if st.button("3.4️⃣ UPS & Rețea IT", use_container_width=True, key="open_modal_ups"):
            st.session_state[SESSION_MODAL_KEY] = "ups_it"
            st.rerun()
    with b7:
        if st.button("4️⃣ Plan Măsuri Corective", use_container_width=True, key="open_modal_masuri"):
            st.session_state[SESSION_MODAL_KEY] = "masuri"
            st.rerun()
    with b8:
        if st.button("5️⃣ Concluzii & Semnături", use_container_width=True, key="open_modal_conc"):
            st.session_state[SESSION_MODAL_KEY] = "concluzii"
            st.rerun()

    # Previzualizare compactă a datelor completate până acum
    st.markdown("---")
    st.markdown("#### 📋 Previzualizare Raport Curent")
    st.markdown(
        f"**Beneficiar:** {info.get('beneficiar') or '_necompletat_'} | "
        f"**Echipament:** {info.get('echipament') or '_necompletat_'} | "
        f"**Nr. Raport:** {info.get('nr_raport') or '-'} | "
        f"**Status:** {info.get('status_general') or '-'}"
    )

    dom_df = pd.DataFrame(data_audit.get("rezumat_domenii") or [])
    if not dom_df.empty:
        st.dataframe(dom_df, hide_index=True, use_container_width=True)

    # Export EXCLUSIV PDF
    st.markdown("---")
    pdf_bytes = genereaza_pdf_raport_audit(data_audit)
    nume_pdf = f"Raport_Audit_{(info.get('echipament') or 'Echipament').replace(' ', '_')}_{info.get('nr_raport') or 'draft'}.pdf"
    st.download_button(
        label="📄 Exportă Raport PDF",
        data=pdf_bytes,
        file_name=nume_pdf,
        mime="application/pdf",
        type="primary",
        key="audit_btn_export_pdf",
    )

    # Istoric audituri salvate / incomplete
    st.markdown("---")
    st.markdown("#### 📂 Audituri Salvate / Incomplete")
    lista_audit = AuditMasinaRepository.get_lista_audituri(limit=30)
    if lista_audit:
        for au in lista_audit:
            au_id = int(au["id"])
            tag_inc = " ⚠️ [INCOMPLET]" if au.get("este_incomplet") else " ✅ [COMPLET]"
            titlu_au = (
                f"#{au_id} • {au.get('firma_nume') or 'Fără firmă'} — "
                f"{au.get('masina_nume') or 'Fără mașină'} ({au.get('nr_raport') or '-'}){tag_inc}"
            )
            with st.expander(titlu_au, expanded=False):
                st.caption(f"Data audit: {au.get('data_audit')} | Status general: {au.get('status_general')}")
                c_load, c_del = st.columns([2, 1])
                if c_load.button("✏️ Continuă completarea", key=f"audit_load_{au_id}", use_container_width=True):
                    st.session_state[SESSION_AUDIT_DATA_KEY] = au.get("date_dict") or payload_audit_implicit()
                    st.session_state[SESSION_AUDIT_ID_KEY] = au_id
                    st.session_state[SESSION_AUDIT_INCOMPLET_KEY] = bool(au.get("este_incomplet", True))
                    st.rerun()
                if c_del.button("🗑️ Șterge", key=f"audit_del_{au_id}", use_container_width=True):
                    AuditMasinaRepository.sterge_audit(au_id)
                    if st.session_state.get(SESSION_AUDIT_ID_KEY) == au_id:
                        st.session_state[SESSION_AUDIT_ID_KEY] = None
                    st.rerun()
    else:
        st.info("Nu există încă audituri înregistrate.")

    _deschide_modal_activ(data_audit)