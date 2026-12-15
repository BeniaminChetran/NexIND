# ----------------------------------------------------------
# ------- pages/audit_masina.py ----------------------------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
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

K_DATA = "_aud_draft_data"
K_ID = "_aud_draft_id"
K_INC = "_aud_draft_inc"
K_HASH = "_aud_last_hash"
K_MODAL = "_aud_modal"
K_PDF_BYTES = "_aud_pdf_bytes"
K_PDF_NAME = "_aud_pdf_name"
K_MSG = "_aud_msg"
K_DB_INIT = "_aud_db_init"


def _hash_payload(data_audit: dict[str, Any], inc: bool) -> str:
    raw = json.dumps({"d": data_audit, "inc": bool(inc)}, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _init_state() -> dict[str, Any]:
    if K_DATA not in st.session_state:
        st.session_state[K_DATA] = payload_audit_implicit(
            nr_raport=f"AUD-{datetime.now().strftime('%Y%m%d-%H%M')}",
            data_raport=date.today().isoformat(),
        )
    st.session_state.setdefault(K_ID, None)
    st.session_state.setdefault(K_INC, True)
    st.session_state.setdefault(K_HASH, "")
    st.session_state.setdefault(K_MODAL, None)
    st.session_state.setdefault(K_PDF_BYTES, None)
    st.session_state.setdefault(K_PDF_NAME, "Raport_Audit.pdf")
    return st.session_state[K_DATA]


def _persista_acum(data_audit: dict[str, Any], force: bool = False) -> None:
    este_inc = bool(st.session_state.get(K_INC, True))
    h_nou = _hash_payload(data_audit, este_inc)
    if not force and h_nou == st.session_state.get(K_HASH, ""):
        return

    if not st.session_state.get(K_DB_INIT, False):
        AuditMasinaRepository.ensure_tables()
        st.session_state[K_DB_INIT] = True

    info = data_audit.get("info") or {}
    firma_nume = str(info.get("beneficiar") or "").strip()
    masina_nume = str(info.get("echipament") or "").strip()

    firma_id, firma_noua = AuditMasinaRepository.gaseste_sau_creeaza_firma_incompleta(firma_nume)
    masina_id, masina_noua = AuditMasinaRepository.gaseste_sau_creeaza_masina_incompleta(
        firma_id=firma_id,
        denumire_masina=masina_nume,
        model_serie=str(info.get("model_serie") or "").strip(),
        locatie_sectie=str(info.get("locatie_sectie") or "").strip(),
    )

    if firma_noua or masina_noua or not firma_nume or not masina_nume:
        este_inc = True
        st.session_state[K_INC] = True

    nou_id = AuditMasinaRepository.salveaza_sau_actualizeaza_audit(
        audit_id=st.session_state.get(K_ID),
        firma_id=firma_id,
        masina_id=masina_id,
        firma_nume=firma_nume,
        masina_nume=masina_nume,
        date_audit=data_audit,
        este_incomplet=este_inc,
    )
    st.session_state[K_ID] = nou_id
    st.session_state[K_HASH] = _hash_payload(data_audit, este_inc)
    st.session_state[K_PDF_BYTES] = None


# ---------------- CALLBACKS RAPIDE (ZERO RERUN FORȚAT) ----------------

def _cb_set_modal(modal_name: str | None) -> None:
    st.session_state[K_MODAL] = modal_name


def _cb_audit_nou() -> None:
    st.session_state[K_DATA] = payload_audit_implicit(
        nr_raport=f"AUD-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        data_raport=date.today().isoformat(),
    )
    st.session_state[K_ID] = None
    st.session_state[K_INC] = True
    st.session_state[K_HASH] = ""
    st.session_state[K_MODAL] = None
    st.session_state[K_PDF_BYTES] = None
    st.session_state["aud_q_firma"] = ""
    st.session_state["aud_q_masina"] = ""
    st.session_state[K_MSG] = ("info", "🆕 Audit nou pregătit.")


def _cb_toggle_incomplet() -> None:
    data_audit = _init_state()
    st.session_state[K_INC] = not bool(st.session_state.get(K_INC, True))
    _persista_acum(data_audit, force=True)
    st.session_state[K_MSG] = ("success", "💾 Starea auditului a fost actualizată.")


def _cb_salvare_rapida() -> None:
    data_audit = _init_state()
    data_audit["info"]["beneficiar"] = str(st.session_state.get("aud_q_firma") or "").strip()
    data_audit["info"]["echipament"] = str(st.session_state.get("aud_q_masina") or "").strip()
    st.session_state[K_DATA] = data_audit
    _persista_acum(data_audit, force=True)
    st.session_state[K_MSG] = ("success", "✅ Salvat (marcat INCOMPLET dacă firma/mașina nu existau).")


def _cb_pregateste_pdf() -> None:
    data_audit = _init_state()
    info = data_audit.get("info") or {}
    st.session_state[K_PDF_BYTES] = genereaza_pdf_raport_audit(data_audit)
    st.session_state[K_PDF_NAME] = (
        f"Raport_Audit_{(info.get('echipament') or 'Echipament').replace(' ', '_')}_"
        f"{info.get('nr_raport') or 'draft'}.pdf"
    )


def _cb_incarca_audit(au_id: int, loaded_dict: dict[str, Any], inc_val: bool) -> None:
    st.session_state[K_DATA] = loaded_dict
    st.session_state[K_ID] = au_id
    st.session_state[K_INC] = inc_val
    st.session_state[K_HASH] = _hash_payload(loaded_dict, inc_val)
    st.session_state[K_MODAL] = None
    st.session_state[K_PDF_BYTES] = None
    info = loaded_dict.get("info") or {}
    st.session_state["aud_q_firma"] = str(info.get("beneficiar") or "")
    st.session_state["aud_q_masina"] = str(info.get("echipament") or "")
    st.session_state[K_MSG] = ("success", f"📂 Auditul #{au_id} a fost încărcat.")


def _cb_sterge_audit(au_id: int) -> None:
    AuditMasinaRepository.sterge_audit(au_id)
    if st.session_state.get(K_ID) == au_id:
        st.session_state[K_ID] = None
        st.session_state[K_HASH] = ""
    st.session_state[K_MSG] = ("warning", f"🗑️ Auditul #{au_id} a fost șters.")


# ---------------- FERESTRE POP-UP (@st.dialog) ----------------

@st.dialog("1. Informații Generale Raport")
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

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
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
        st.session_state[K_DATA] = data_audit
        st.session_state["aud_q_firma"] = beneficiar.strip()
        st.session_state["aud_q_masina"] = echipament.strip()
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Informațiile generale au fost salvate.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("2. Rezumat Executiv & Scor de Stare Tehnică")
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
        noi_domenii.append({"domeniu": str(dom.get("domeniu") or f"Domeniu {idx + 1}"), "stare": stare, "risc": risc, "observatie": obs.strip()})

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["rezumat_domenii"] = noi_domenii
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Rezumatul pe domenii a fost salvat.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("3.1. Mecanică Generală, Ghidaje & Cutie de Viteze")
def _dlg_mecanica(data_audit: dict[str, Any]) -> None:
    mec = dict(data_audit.get("mecanica") or {})
    ulei = st.text_area("Stare ulei și lubrifiere", value=str(mec.get("ulei_lubrifiere") or ""), height=85)
    jocuri = st.text_area("Măsurători jocuri / comparator", value=str(mec.get("masuratori_jocuri") or ""), height=85)
    comp = st.text_area("Comportament în funcționare", value=str(mec.get("comportament_functionare") or ""), height=85)

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["mecanica"] = {"ulei_lubrifiere": ulei.strip(), "masuratori_jocuri": jocuri.strip(), "comportament_functionare": comp.strip()}
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Mecanică a fost salvată.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("3.2. Tablou Electric & Concluzii Termoviziune (IR)")
def _dlg_electric(data_audit: dict[str, Any]) -> None:
    el = dict(data_audit.get("electric") or {})
    zone = st.text_area("Zone fierbinți identificate", value=str(el.get("zone_fierbinti") or ""), height=85)
    temp_ir = st.text_area("Temperaturi înregistrate / Termoviziune IR", value=str(el.get("temperaturi_ir") or ""), height=85)
    conf = st.text_area("Conformitate electrică și siguranță", value=str(el.get("conformitate_siguranta") or ""), height=85)

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["electric"] = {"zone_fierbinti": zone.strip(), "temperaturi_ir": temp_ir.strip(), "conformitate_siguranta": conf.strip()}
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Electric / IR a fost salvată.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("3.3. Automatizare (PLC, Ladder Diagram & Variatoare)")
def _dlg_automatizare(data_audit: dict[str, Any]) -> None:
    auto = dict(data_audit.get("automatizare") or {})
    plc = st.text_area("Diagnosticare PLC", value=str(auto.get("diagnostic_plc") or ""), height=85)
    var = st.text_area("Diagnosticare Variatoare", value=str(auto.get("diagnostic_variatoare") or ""), height=85)
    rec = st.text_area("Recomandări diagnoză", value=str(auto.get("recomandari_diagnoza") or ""), height=85)

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["automatizare"] = {"diagnostic_plc": plc.strip(), "diagnostic_variatoare": var.strip(), "recomandari_diagnoza": rec.strip()}
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea Automatizare a fost salvată.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("3.4. Putere de Rezervă (UPS) & Infrastructură IT")
def _dlg_ups_it(data_audit: dict[str, Any]) -> None:
    ups = dict(data_audit.get("ups_it") or {})
    cont = st.text_area("Continuitate alimentare / UPS", value=str(ups.get("continuitate_ups") or ""), height=95)
    net = st.text_area("Conectivitate și rețea", value=str(ups.get("conectivitate_retea") or ""), height=95)

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["ups_it"] = {"continuitate_ups": cont.strip(), "conectivitate_retea": net.strip()}
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Secțiunea UPS & IT a fost salvată.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("4. Plan de Măsuri Corective & Recomandări")
def _dlg_masuri(data_audit: dict[str, Any]) -> None:
    masuri_c = list(data_audit.get("masuri_corective") or [])
    while len(masuri_c) < 5:
        masuri_c.append({"nr": len(masuri_c) + 1, "masura": "", "prioritate": "Urgent (0-7 zile)", "termen": "", "responsabil": "Client / Furnizor"})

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
            rez_masuri.append({"nr": i + 1, "masura": m_txt.strip(), "prioritate": p_val, "termen": t_val.strip(), "responsabil": r_val})

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
        data_audit["masuri_corective"] = rez_masuri
        st.session_state[K_DATA] = data_audit
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Măsurile corective au fost salvate.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


@st.dialog("5. Concluzii Finale, Opțiuni A / B & Semnături")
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

    col_s, col_c = st.columns([2, 1])
    if col_s.button("💾 Salvează", type="primary", use_container_width=True):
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
        _persista_acum(data_audit, force=True)
        st.session_state[K_MODAL] = None
        st.session_state[K_MSG] = ("success", "✅ Concluziile și semnăturile au fost salvate.")
    col_c.button("✖ Închide", use_container_width=True, on_click=_cb_set_modal, args=(None,))


def _randare_modal_daca_e_activ(data_audit: dict[str, Any]) -> None:
    m = st.session_state.get(K_MODAL)
    if not m:
        return
    if m == "info":
        _dlg_info(data_audit)
    elif m == "rezumat":
        _dlg_rezumat(data_audit)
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
    elif m == "concluzii":
        _dlg_concluzii(data_audit)


# ---------------- PAGINA PRINCIPALĂ ----------------

def render_audit_masina() -> None:
    st.subheader("🧾 Raport Audit Tehnic & Diagnosticare Echipament")
    data_audit = _init_state()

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
    este_inc = bool(st.session_state.get(K_INC, True))

    top_c1, top_c2, top_c3 = st.columns([3.2, 1.2, 1.2], vertical_alignment="center")
    with top_c1:
        st.caption("💾 **Autosave în sesiune & la salvare** • Firma/mașina nouă se salvează ca **INCOMPLET**.")
    with top_c2:
        st.button("🆕 Audit Nou", use_container_width=True, key="b_aud_nou", on_click=_cb_audit_nou)
    with top_c3:
        st.button(
            "✅ Marchează Complet" if este_inc else "⚠️ Marchează Incomplet",
            use_container_width=True,
            key="b_aud_inc",
            on_click=_cb_toggle_incomplet,
        )

    if este_inc:
        st.warning("⚠️ **Audit / Înregistrare marcată INCOMPLET** — fără câmpuri obligatorii blocante.")

    st.session_state.setdefault("aud_q_firma", str(info.get("beneficiar") or ""))
    st.session_state.setdefault("aud_q_masina", str(info.get("echipament") or ""))

    with st.container(border=True):
        q1, q2, q3 = st.columns([1.6, 1.6, 1.0], vertical_alignment="bottom")
        q1.text_input("Firmă / Beneficiar", placeholder="Nume firmă...", key="aud_q_firma")
        q2.text_input("Mașină / Echipament", placeholder="Denumire utilaj...", key="aud_q_masina")
        q3.button("💾 Salvează Rapid", type="primary", use_container_width=True, key="b_aud_qsave", on_click=_cb_salvare_rapida)

    st.markdown("### 🧩 Secțiuni (fereastră pop-up)")

    b1, b2, b3, b4 = st.columns(4)
    b1.button("1️⃣ Informații Generale", use_container_width=True, key="m_info", on_click=_cb_set_modal, args=("info",))
    b2.button("2️⃣ Rezumat & Scor", use_container_width=True, key="m_rez", on_click=_cb_set_modal, args=("rezumat",))
    b3.button("3.1️⃣ Mecanică", use_container_width=True, key="m_mec", on_click=_cb_set_modal, args=("mecanica",))
    b4.button("3.2️⃣ Electric / IR", use_container_width=True, key="m_el", on_click=_cb_set_modal, args=("electric",))

    b5, b6, b7, b8 = st.columns(4)
    b5.button("3.3️⃣ PLC & Variatoare", use_container_width=True, key="m_auto", on_click=_cb_set_modal, args=("automatizare",))
    b6.button("3.4️⃣ UPS & Rețea IT", use_container_width=True, key="m_ups", on_click=_cb_set_modal, args=("ups_it",))
    b7.button("4️⃣ Măsuri Corective", use_container_width=True, key="m_mas", on_click=_cb_set_modal, args=("masuri",))
    b8.button("5️⃣ Concluzii & Semnături", use_container_width=True, key="m_conc", on_click=_cb_set_modal, args=("concluzii",))

    st.markdown("---")
    st.markdown(
        f"**Beneficiar:** {info.get('beneficiar') or '_necompletat_'} | "
        f"**Echipament:** {info.get('echipament') or '_necompletat_'} | "
        f"**Nr. Raport:** {info.get('nr_raport') or '-'} | "
        f"**Status:** {info.get('status_general') or '-'}"
    )

    dom_df = pd.DataFrame(data_audit.get("rezumat_domenii") or [])
    if not dom_df.empty:
        st.dataframe(dom_df, hide_index=True, use_container_width=True)

    # PDF generat DOAR când apeși butonul de pregătire
    st.markdown("---")
    c_gen, c_dl = st.columns([1.4, 2.0], vertical_alignment="center")
    c_gen.button("📄 Generează PDF", type="primary", use_container_width=True, key="b_gen_pdf", on_click=_cb_pregateste_pdf)
    if st.session_state.get(K_PDF_BYTES):
        c_dl.download_button(
            label="⬇️ Descarcă Raport PDF",
            data=st.session_state[K_PDF_BYTES],
            file_name=st.session_state[K_PDF_NAME],
            mime="application/pdf",
            use_container_width=True,
            key="b_dl_pdf",
        )

    # Lista audituri încărcată DOAR când deschizi expander-ul
    st.markdown("---")
    with st.expander("📂 Audituri Salvate / Incomplete", expanded=False):
        lista_audit = AuditMasinaRepository.get_lista_audituri(limit=25)
        if lista_audit:
            for au in lista_audit:
                au_id = int(au["id"])
                tag_inc = " ⚠️ [INCOMPLET]" if au.get("este_incomplet") else " ✅ [COMPLET]"
                titlu_au = (
                    f"#{au_id} • {au.get('firma_nume') or 'Fără firmă'} — "
                    f"{au.get('masina_nume') or 'Fără mașină'} ({au.get('nr_raport') or '-'}){tag_inc}"
                )
                with st.expander(titlu_au, expanded=False):
                    st.caption(f"Data audit: {au.get('data_audit')} | Status: {au.get('status_general')}")
                    c_load, c_del = st.columns([2, 1])
                    c_load.button(
                        "✏️ Continuă",
                        key=f"a_load_{au_id}",
                        use_container_width=True,
                        on_click=_cb_incarca_audit,
                        args=(au_id, au.get("date_dict") or payload_audit_implicit(), bool(au.get("este_incomplet", True))),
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