# ----------------------------------------------------------
# ------- pages/audit_masina.py ----------------------------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime
from typing import Any
import streamlit as st

from repositories.audit_masina_repository import (
    DOMENII_AUDIT_IMPLICITE,
    OPT_NIVEL_RISC,
    OPT_PRIORITATE_MASURA,
    OPT_RESPONSABIL_MASURA,
    OPT_STARE_DOMENIU,
    OPT_STARE_GENERALA,
    AuditMasinaRepository,
    curata_linii_hash,
    payload_audit_implicit,
)
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from utils.generator_raport_audit import genereaza_pdf_raport_audit

K_DATA = "_aud_draft_data"
K_ID = "_aud_draft_id"
K_MODAL = "_aud_modal"
K_PDF_BYTES = "_aud_pdf_bytes"
K_PDF_NAME = "_aud_pdf_name"
K_MSG = "_aud_msg"
K_BOOTSTRAPPED = "_aud_bootstrapped"


def _audit_nou_gol() -> dict[str, Any]:
    return payload_audit_implicit(
        nr_raport=f"AUD-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        data_raport=date.today().isoformat(),
    )


def _init_audit_activ() -> dict[str, Any]:
    """
    La prima intrare în sesiune (sau după o pauză >60 min în care s-a reinițializat sesiunea):
    - dacă există un audit lăsat INCOMPLET în DB, îl încarcă automat ca să continui exact de unde ai rămas;
    - altfel pregătește direct un audit nou fără să te oblige să apeși vreun buton.
    """
    if not st.session_state.get(K_BOOTSTRAPPED, False):
        st.session_state[K_BOOTSTRAPPED] = True
        ultimul_incomp = AuditMasinaRepository.get_ultimul_audit_incomplet()
        if ultimul_incomp:
            st.session_state[K_DATA] = ultimul_incomp.get("date_dict") or _audit_nou_gol()
            st.session_state[K_ID] = int(ultimul_incomp["id"])
        else:
            st.session_state[K_DATA] = _audit_nou_gol()
            st.session_state[K_ID] = None

    if K_DATA not in st.session_state:
        st.session_state[K_DATA] = _audit_nou_gol()
    st.session_state.setdefault(K_ID, None)
    st.session_state.setdefault(K_MODAL, None)
    st.session_state.setdefault(K_PDF_BYTES, None)
    st.session_state.setdefault(K_PDF_NAME, "Raport_Audit.pdf")
    return st.session_state[K_DATA]


def _salveaza_incomplet_in_db(data_audit: dict[str, Any]) -> None:
    info = data_audit.get("info") or {}
    firma_nume = str(info.get("beneficiar") or "").strip()
    masina_nume = str(info.get("echipament") or "").strip()

    firma_id, _ = AuditMasinaRepository.gaseste_sau_creeaza_firma_incompleta(firma_nume)
    masina_id, _ = AuditMasinaRepository.gaseste_sau_creeaza_masina_incompleta(
        firma_id=firma_id,
        denumire_masina=masina_nume,
        model_serie=str(info.get("model_serie") or "").strip(),
        locatie_sectie=str(info.get("locatie_sectie") or "").strip(),
    )

    nou_id = AuditMasinaRepository.salveaza_sau_actualizeaza_audit(
        audit_id=st.session_state.get(K_ID),
        firma_id=firma_id,
        masina_id=masina_id,
        firma_nume=firma_nume,
        masina_nume=masina_nume,
        date_audit=data_audit,
        este_incomplet=True,
    )
    st.session_state[K_ID] = nou_id
    st.session_state[K_PDF_BYTES] = None


# ---------------- CALLBACKS (ZERO RERUN INUTIL) ----------------

def _cb_deschide_modal(modal_name: str) -> None:
    st.session_state[K_MODAL] = modal_name


def _cb_marcheaza_complet() -> None:
    """
    Finalizează auditul curent ca COMPLET și pregătește automat terenul
    pentru următorul audit nou.
    """
    data_audit = _init_audit_activ()
    _salveaza_incomplet_in_db(data_audit)
    aid = st.session_state.get(K_ID)
    if aid is not None:
        AuditMasinaRepository.seteaza_stare_incomplet(int(aid), False)

    st.session_state[K_DATA] = _audit_nou_gol()
    st.session_state[K_ID] = None
    st.session_state[K_MODAL] = None
    st.session_state[K_PDF_BYTES] = None
    st.session_state[K_MSG] = (
        "success",
        f"✅ Auditul #{aid} a fost marcat **COMPLET**. Poți începe direct un audit nou.",
    )


def _cb_audit_nou_optional() -> None:
    st.session_state[K_DATA] = _audit_nou_gol()
    st.session_state[K_ID] = None
    st.session_state[K_MODAL] = None
    st.session_state[K_PDF_BYTES] = None
    st.session_state[K_MSG] = ("info", "🆕 S-a deschis o fișă nouă de audit.")


def _cb_redeschide_incomplet(au_id: int, loaded_dict: dict[str, Any]) -> None:
    """
    Dacă ai apăsat din greșeală 'Marchează complet', redeschide auditul ca INCOMPLET.
    """
    AuditMasinaRepository.seteaza_stare_incomplet(au_id, True)
    st.session_state[K_DATA] = loaded_dict
    st.session_state[K_ID] = au_id
    st.session_state[K_MODAL] = None
    st.session_state[K_PDF_BYTES] = None
    st.session_state[K_MSG] = ("warning", f"↩️ Auditul #{au_id} a fost redeschis ca **INCOMPLET** pentru editare.")


def _cb_pregateste_pdf() -> None:
    data_audit = _init_audit_activ()
    info = data_audit.get("info") or {}
    st.session_state[K_PDF_BYTES] = genereaza_pdf_raport_audit(data_audit)
    st.session_state[K_PDF_NAME] = (
        f"Raport_Audit_{(info.get('echipament') or 'Echipament').replace(' ', '_')}_"
        f"{info.get('nr_raport') or 'draft'}.pdf"
    )


def _cb_sterge_audit(au_id: int) -> None:
    AuditMasinaRepository.sterge_audit(au_id)
    if st.session_state.get(K_ID) == au_id:
        st.session_state[K_DATA] = _audit_nou_gol()
        st.session_state[K_ID] = None
    st.session_state[K_MSG] = ("warning", f"🗑️ Auditul #{au_id} a fost șters.")


# ---------------- FERESTRE POP-UP (@st.dialog, DOAR SALVARE + X) ----------------

@st.dialog("1. Informații Generale & Reclamații Operatori")
def _dlg_info(data_audit: dict[str, Any]) -> None:
    info = dict(data_audit.get("info") or {})

    firme_db = FirmeRepository.get_all() or []
    firme_map = {
        str(f["nume_firma"]).strip(): int(f["id"])
        for f in firme_db
        if str(f.get("nume_firma") or "").strip()
    }
    firme_opt = ["— Scriu manual / Firmă nouă —", *sorted(firme_map.keys(), key=str.lower)]

    firma_dd = st.selectbox("Firmă existentă (opțional)", options=firme_opt, key="dlg_f_dd")
    if firma_dd != "— Scriu manual / Firmă nouă —" and not info.get("beneficiar"):
        info["beneficiar"] = firma_dd

    beneficiar = st.text_input("Beneficiar / Client", value=str(info.get("beneficiar") or ""))

    fid_match = next(
        (fid for nume, fid in firme_map.items() if nume.lower() == beneficiar.strip().lower()),
        None,
    )
    masini_opt = ["— Scriu manual / Mașină nouă —"]
    masini_lista: list[dict[str, Any]] = []
    if fid_match is not None:
        masini_lista = MasiniRepository.get_by_firma(fid_match) or []
        masini_opt.extend([str(m.get("denumire") or "") for m in masini_lista if m.get("denumire")])

    m_dd = st.selectbox("Mașină existentă (opțional)", options=masini_opt, key="dlg_m_dd")
    if m_dd != "— Scriu manual / Mașină nouă —" and not info.get("echipament"):
        m_obj = next((m for m in masini_lista if str(m.get("denumire") or "") == m_dd), {})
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

    reclamatii_op = st.text_area(
        "🗣️ Probleme reclamate de operatori (câte o problemă pe linie, începe fiecare cu #)",
        value=str(info.get("reclamatii_operatori") or ""),
        placeholder="# Vibrații puternice la pornire\n# Eroare intermitentă la schimbarea programului",
        height=110,
    )

    if st.button("💾 Salvează", type="primary", use_container_width=True):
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
            "reclamatii_operatori": curata_linii_hash(reclamatii_op),
        }
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Informațiile generale și reclamațiile operatorilor au fost salvate.")


@st.dialog("2. Mecanică (Câte un subansamblu/reper pe linie cu #)")
def _dlg_mecanica(data_audit: dict[str, Any]) -> None:
    mec = dict(data_audit.get("mecanica") or {})
    st.caption("Începe fiecare linie cu `#` (ex: `# ghidaj axa X - distrus`). Rândurile goale se elimină automat la salvare.")
    sub_stare = st.text_area(
        "Subansambluri, axe, ghidaje, role & lubrifiere (# reper - stare)",
        value=str(mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere") or ""),
        placeholder="# ghidaj axa X - distrus\n# brosa - nu se deschide la apasarea butonului, se deschide doar din program",
        height=130,
    )
    jocuri = st.text_area(
        "Măsurători jocuri / toleranțe (#)",
        value=str(mec.get("masuratori_jocuri") or ""),
        height=80,
    )
    comp = st.text_area(
        "Comportament în funcționare / zgomote / vibrații (#)",
        value=str(mec.get("comportament_functionare") or ""),
        height=80,
    )

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["mecanica"] = {
            "subansambluri_stare": curata_linii_hash(sub_stare),
            "masuratori_jocuri": curata_linii_hash(jocuri),
            "comportament_functionare": curata_linii_hash(comp),
        }
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Mecanică a fost salvată.")


@st.dialog("3. Electric / IR (Câte un reper/tablou pe linie cu #)")
def _dlg_electric(data_audit: dict[str, Any]) -> None:
    el = dict(data_audit.get("electric") or {})
    st.caption("Începe fiecare linie cu `#` (ex: `# tablou distributie ax cu came - cleme slabite`). Rândurile goale se elimină la salvare.")
    tablouri = st.text_area(
        "Tablouri, circuite, componente & zone fierbinți (# reper - stare)",
        value=str(el.get("tablouri_componente") or el.get("zone_fierbinti") or ""),
        placeholder="# tablou distributie ax cu came - contacte oxidate\n# contactor KM2 - supraincalzit",
        height=130,
    )
    temp_ir = st.text_area(
        "Temperaturi IR / măsurători electrice (#)",
        value=str(el.get("temperaturi_ir") or ""),
        height=80,
    )
    conf = st.text_area(
        "Protecții, siguranță & observații (#)",
        value=str(el.get("conformitate_siguranta") or ""),
        height=80,
    )

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["electric"] = {
            "tablouri_componente": curata_linii_hash(tablouri),
            "temperaturi_ir": curata_linii_hash(temp_ir),
            "conformitate_siguranta": curata_linii_hash(conf),
        }
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Electric / IR a fost salvată.")


@st.dialog("4. Automatizare (PLC, Ladder Diagram & Variatoare)")
def _dlg_automatizare(data_audit: dict[str, Any]) -> None:
    auto = dict(data_audit.get("automatizare") or {})
    plc = st.text_area("Diagnosticare PLC (#)", value=str(auto.get("diagnostic_plc") or ""), height=85)
    var = st.text_area("Diagnosticare Variatoare (#)", value=str(auto.get("diagnostic_variatoare") or ""), height=85)
    rec = st.text_area("Recomandări diagnoză (#)", value=str(auto.get("recomandari_diagnoza") or ""), height=85)

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["automatizare"] = {
            "diagnostic_plc": curata_linii_hash(plc),
            "diagnostic_variatoare": curata_linii_hash(var),
            "recomandari_diagnoza": curata_linii_hash(rec),
        }
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Automatizare a fost salvată.")


@st.dialog("5. Putere de Rezervă (UPS) & Infrastructură IT")
def _dlg_ups_it(data_audit: dict[str, Any]) -> None:
    ups = dict(data_audit.get("ups_it") or {})
    cont = st.text_area("Continuitate alimentare / UPS (#)", value=str(ups.get("continuitate_ups") or ""), height=95)
    net = st.text_area("Conectivitate și rețea (#)", value=str(ups.get("conectivitate_retea") or ""), height=95)

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["ups_it"] = {
            "continuitate_ups": curata_linii_hash(cont),
            "conectivitate_retea": curata_linii_hash(net),
        }
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea UPS & IT a fost salvată.")


@st.dialog("6. Plan de Măsuri Corective & Recomandări")
def _dlg_masuri(data_audit: dict[str, Any]) -> None:
    masuri_c = list(data_audit.get("masuri_corective") or [])
    while len(masuri_c) < 5:
        masuri_c.append({
            "nr": len(masuri_c) + 1,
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
                m_txt = st.text_input(f"Măsură #{i + 1}", value=str(item.get("masura") or ""), key=f"m_txt_{i}")
            with c_p:
                p_cur = item.get("prioritate") if item.get("prioritate") in OPT_PRIORITATE_MASURA else OPT_PRIORITATE_MASURA[0]
                p_val = st.selectbox("Prioritate", options=list(OPT_PRIORITATE_MASURA), index=list(OPT_PRIORITATE_MASURA).index(p_cur), key=f"m_pr_{i}")
            with c_t:
                t_val = st.text_input("Termen", value=str(item.get("termen") or ""), key=f"m_tr_{i}")
            with c_r:
                r_cur = item.get("responsabil") if item.get("responsabil") in OPT_RESPONSABIL_MASURA else OPT_RESPONSABIL_MASURA[2]
                r_val = st.selectbox("Responsabil", options=list(OPT_RESPONSABIL_MASURA), index=list(OPT_RESPONSABIL_MASURA).index(r_cur), key=f"m_rs_{i}")
            rez_masuri.append({
                "nr": i + 1,
                "masura": m_txt.strip(),
                "prioritate": p_val,
                "termen": t_val.strip(),
                "responsabil": r_val,
            })

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["masuri_corective"] = rez_masuri
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Măsurile corective au fost salvate.")


@st.dialog("7. Rezumat & Scor de Stare Tehnică")
def _dlg_rezumat(data_audit: dict[str, Any]) -> None:
    domenii_actuale = list(data_audit.get("rezumat_domenii") or DOMENII_AUDIT_IMPLICITE)
    noi_domenii: list[dict[str, str]] = []

    for idx, dom in enumerate(domenii_actuale):
        st.markdown(f"**{dom.get('domeniu') or f'Domeniu {idx + 1}'}**")
        d1, d2, d3 = st.columns([1.1, 1.1, 2.2])
        with d1:
            st_val = dom.get("stare") if dom.get("stare") in OPT_STARE_DOMENIU else "Bună"
            stare = st.selectbox("Stare", options=list(OPT_STARE_DOMENIU), index=list(OPT_STARE_DOMENIU).index(st_val), key=f"d_st_{idx}")
        with d2:
            r_val = dom.get("risc") if dom.get("risc") in OPT_NIVEL_RISC else "Scăzut"
            risc = st.selectbox("Risc", options=list(OPT_NIVEL_RISC), index=list(OPT_NIVEL_RISC).index(r_val), key=f"d_rk_{idx}")
        with d3:
            obs = st.text_input("Observație cheie", value=str(dom.get("observatie") or ""), key=f"d_ob_{idx}")
        noi_domenii.append({
            "domeniu": str(dom.get("domeniu") or f"Domeniu {idx + 1}"),
            "stare": stare,
            "risc": risc,
            "observatie": obs.strip(),
        })

    if st.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["rezumat_domenii"] = noi_domenii
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Rezumatul și scorul au fost salvate.")


@st.dialog("8. Concluzii Finale, Opțiuni A / B & Semnături")
def _dlg_concluzii(data_audit: dict[str, Any]) -> None:
    conc = dict(data_audit.get("concluzii") or {})
    opt_a = st.text_area("Opțiunea A: Intervenții punctuale imediate", value=str(conc.get("optiunea_a") or ""), height=105)
    opt_b = st.text_area("Opțiunea B: Proiect pilot de modernizare și monitorizare", value=str(conc.get("optiunea_b") or ""), height=105)

    s1, s2 = st.columns(2)
    with s1:
        st.markdown("**Elaborat / Auditor Tehnic**")
        aud_nume = st.text_input("Nume și prenume", value=str(conc.get("auditor_nume") or ""))
        aud_func = st.text_input("Funcția", value=str(conc.get("auditor_functie") or ""))
        aud_semn = st.text_input("Data și semnătura", value=str(conc.get("auditor_data_semnatura") or ""))
    with s2:
        st.markdown("**Acceptat / Beneficiar**")
        ben_nume = st.text_input("Nume și prenume ", value=str(conc.get("beneficiar_nume") or ""))
        ben_func = st.text_input("Funcția ", value=str(conc.get("beneficiar_functie") or ""))
        ben_semn = st.text_input("Data și semnătura ", value=str(conc.get("beneficiar_data_semnatura") or ""))

    if st.button("💾 Salvează", type="primary", use_container_width=True):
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
        st.session_state[K_DATA] = data_audit
        _salveaza_incomplet_in_db(data_audit)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Concluziile și semnăturile au fost salvate.")


def _randare_modal_daca_e_activ(data_audit: dict[str, Any]) -> None:
    m = st.session_state.get(K_MODAL)
    if not m:
        return
    if m == "info":
        _dlg_info(data_audit)
    elif m == "mecanica":
        _dlg_mecanica(data_audit)
    elif m == "electric":
        _dlg_electric(data_audit)
    elif m == "automatizare":
        _dlg_automatizare(data_audit)
    elif m == "ups_it":
        _dlg_ups_it(data_audit)
    elif m == "masuri":
        _dlg_masuri(data_audit)
    elif m == "rezumat":
        _dlg_rezumat(data_audit)
    elif m == "concluzii":
        _dlg_concluzii(data_audit)


# ---------------- PAGINA PRINCIPALĂ ----------------

def render_audit_masina() -> None:
    st.subheader("🧾 Raport Audit Tehnic & Diagnosticare Echipament")
    data_audit = _init_audit_activ()

    msg = st.session_state.pop(K_MSG, None)
    if msg:
        lvl, txt = msg
        if lvl == "success":
            st.success(txt)
        elif lvl == "warning":
            st.warning(txt)
        else:
            st.info(txt)

    info = data_audit.get("info") or {}
    aid_curent = st.session_state.get(K_ID)

    top_c1, top_c2, top_c3 = st.columns([3.0, 1.4, 1.1], vertical_alignment="center")
    with top_c1:
        st.caption(
            f"🟡 **Audit în lucru (INCOMPLET)** {'#' + str(aid_curent) if aid_curent else '(nou)'} • "
            "Rămâne deschis până apeși **Marchează Complet**."
        )
    with top_c2:
        st.button(
            "✅ Marchează Complet",
            type="primary",
            use_container_width=True,
            key="b_aud_complet",
            on_click=_cb_marcheaza_complet,
        )
    with top_c3:
        st.button(
            "🆕 Fișă Nouă",
            use_container_width=True,
            key="b_aud_nou_opt",
            help="Opțional: începe o altă fișă lăsând-o pe cea curentă în așteptare",
            on_click=_cb_audit_nou_optional,
        )

    st.markdown(
        f"**Beneficiar:** {info.get('beneficiar') or '_necompletat_'} | "
        f"**Echipament:** {info.get('echipament') or '_necompletat_'} | "
        f"**Nr. Raport:** {info.get('nr_raport') or '-'} | "
        f"**Status:** {info.get('status_general') or '-'}"
    )

    if info.get("reclamatii_operatori"):
        st.info(f"**🗣️ Reclamații operatori:**\n{info['reclamatii_operatori']}")

    st.markdown("### 🧩 Secțiuni Audit")

    b1, b2, b3, b4 = st.columns(4)
    b1.button("1️⃣ Informații & Operatori", use_container_width=True, key="m_info", on_click=_cb_deschide_modal, args=("info",))
    b2.button("2️⃣ Mecanică", use_container_width=True, key="m_mec", on_click=_cb_deschide_modal, args=("mecanica",))
    b3.button("3️⃣ Electric / IR", use_container_width=True, key="m_el", on_click=_cb_deschide_modal, args=("electric",))
    b4.button("4️⃣ PLC & Variatoare", use_container_width=True, key="m_auto", on_click=_cb_deschide_modal, args=("automatizare",))

    b5, b6, b7, b8 = st.columns(4)
    b5.button("5️⃣ UPS & Rețea IT", use_container_width=True, key="m_ups", on_click=_cb_deschide_modal, args=("ups_it",))
    b6.button("6️⃣ Măsuri Corective", use_container_width=True, key="m_mas", on_click=_cb_deschide_modal, args=("masuri",))
    b7.button("7️⃣ Rezumat & Scor", use_container_width=True, key="m_rez", on_click=_cb_deschide_modal, args=("rezumat",))
    b8.button("8️⃣ Concluzii & Semnături", use_container_width=True, key="m_conc", on_click=_cb_deschide_modal, args=("concluzii",))

    st.markdown("---")
    c_gen, c_dl = st.columns([1.4, 2.0], vertical_alignment="center")
    c_gen.button("📄 Generează PDF", use_container_width=True, key="b_gen_pdf", on_click=_cb_pregateste_pdf)
    if st.session_state.get(K_PDF_BYTES):
        c_dl.download_button(
            label="⬇️ Descarcă Raport PDF",
            data=st.session_state[K_PDF_BYTES],
            file_name=st.session_state[K_PDF_NAME],
            mime="application/pdf",
            type="primary",
            use_container_width=True,
            key="b_dl_pdf",
        )

    st.markdown("---")
    with st.expander("📂 Istoric Audituri (Incomplete & Complete)", expanded=False):
        lista_audit = AuditMasinaRepository.get_lista_audituri(limit=30)
        if lista_audit:
            for au in lista_audit:
                au_id = int(au["id"])
                este_inc_row = bool(au.get("este_incomplet", True))
                tag_inc = " 🟡 [INCOMPLET]" if este_inc_row else " ✅ [COMPLET]"
                titlu_au = (
                    f"#{au_id} • {au.get('firma_nume') or 'Fără firmă'} — "
                    f"{au.get('masina_nume') or 'Fără mașină'} ({au.get('nr_raport') or '-'}){tag_inc}"
                )
                with st.expander(titlu_au, expanded=False):
                    st.caption(f"Data audit: {au.get('data_audit')} | Status: {au.get('status_general')}")
                    c_load, c_del = st.columns([2, 1])
                    btn_txt = "✏️ Continuă completarea" if este_inc_row else "↩️ Redeschide ca INCOMPLET"
                    c_load.button(
                        btn_txt,
                        key=f"a_load_{au_id}",
                        use_container_width=True,
                        on_click=_cb_redeschide_incomplet,
                        args=(au_id, au.get("date_dict") or _audit_nou_gol()),
                    )
                    c_del.button(
                        "🗑️ Șterge",
                        key=f"a_del_{au_id}",
                        use_container_width=True,
                        on_click=_cb_sterge_audit,
                        args=(au_id,),
                    )
        else:
            st.info("Nu există încă audituri înregistrate.")

    _randare_modal_daca_e_activ(data_audit)