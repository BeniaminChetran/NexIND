# ----------------------------------
# ------- pages/activitati.py --------
# ----------------------------------

from datetime import datetime
import json
import logging
import threading
import pandas as pd
import streamlit as st

from repositories.documentatie_repository import DocumentatieRepository
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.piese_repository import PieseRepository, normalizeaza_text_compact
from repositories.reparatii_repository import ReparatiiRepository
from repositories.setari_repository import SetariRepository
from services.email_service import trimite_email_raport
from services.pdf_service import genereaza_pdf
from services.sync_service import background_sync_task
from utils.context_selectie import get_context_activ
from utils.draft_state import init_draft, lega_camp, reset_draft, sync_camp


logger = logging.getLogger(__name__)

OPT_FIRMA_IMPLICIT = "-- Alege firma --"
OPT_MASINA_IMPLICIT = "Nicio mașină"
OPT_SUB_IMPLICIT = "General"
OPT_EROARE_IMPLICIT = "Niciunul"

STATUS_CIORNA = "Ciornă"
STATUS_VERIFICAT = "Verificat / PDF emis"
STATUS_REVIZUIT = "Revizuit"

PIESE_COLUMNS = ["Piesa", "Cantitate", "Tip", "Furnizor", "Status_date"]
TIPURI_PIESA = ["Înlocuită", "Verificată", "Curățată", "Reglată"]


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
def _get_oferte_cached() -> list[dict]:
    for mod_path, cls_name in (
        ("repositories.oferte_repository", "OferteRepository"),
        ("repositories.oferte_pret_repository", "OfertePretRepository"),
        ("repositories.comercial_repository", "OferteRepository"),
    ):
        try:
            mod = __import__(mod_path, fromlist=[cls_name])
            repo = getattr(mod, cls_name, None)
            if repo and hasattr(repo, "get_all"):
                res = repo.get_all()
                if isinstance(res, list):
                    return res
        except Exception as exc:
            logger.debug("Repository oferte indisponibil (%s.%s): %s", mod_path, cls_name, exc)
    return []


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
    for k, v in {
        "raport_salvat": False,
        "raport_locked": False,
        "raport_draft_editabil": True,
        "status_raport": STATUS_CIORNA,
        "ultimul_id_salvat": None,
        "ultimul_pdf_bytes": None,
        "ultim_pdf_name": None,
        "ultim_email_client": "",
        "ultim_firma_raport": "",
        "ultim_masina_raport": "",
        "ultim_titlu_raport": "",
        "email_raport_trimis": False,
    }.items():
        st.session_state[k] = v


def _init_sau_reseteaza_act_draft(tehnician_def: str) -> None:
    reset_draft("act_draft", _defaults_activitati(tehnician_def), "act_cnt")
    st.session_state["df_piese_editor"] = pd.DataFrame(columns=PIESE_COLUMNS)
    st.session_state["act_editor_counter"] = st.session_state.get("act_editor_counter", 0) + 1
    st.session_state.pop("_act_ctx_aplicat", None)
    st.session_state.pop("_act_ctx_version", None)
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
        furn = str(it.get("Furnizor") or it.get("furnizor") or "Depozit").strip() or "Depozit"
        status_date = str(
            it.get("Status_date")
            or it.get("status_date")
            or ("De completat la birou" if "birou" in furn.lower() or "incomplet" in furn.lower() else "Complet")
        )
        rez.append({
            "Piesa": it.get("Piesa") or it.get("piesa") or "",
            "Cantitate": float(it.get("Cantitate") or it.get("cantitate") or 1.0),
            "Tip": it.get("Tip") or it.get("tip") or "Înlocuită",
            "Furnizor": furn,
            "Status_date": status_date,
        })
    return rez


def _normalizare_df_piese(df_raw) -> pd.DataFrame:
    if not isinstance(df_raw, pd.DataFrame) or df_raw.empty:
        return pd.DataFrame(columns=PIESE_COLUMNS)
    df = df_raw.copy()
    for col in PIESE_COLUMNS:
        if col not in df.columns:
            if col == "Cantitate":
                df[col] = 1.0
            elif col == "Tip":
                df[col] = "Înlocuită"
            elif col == "Furnizor":
                df[col] = "Depozit"
            elif col == "Status_date":
                df[col] = "Complet"
            else:
                df[col] = ""
    return df[PIESE_COLUMNS]


def _incarca_raport_in_draft(raport: dict, tehnician_def: str, pentru_revizie: bool = True) -> None:
    rev_curenta = int(raport.get("revizie_nr") or 1)
    rev_noua = rev_curenta + 1 if pentru_revizie else rev_curenta
    draft_nou = _defaults_activitati(tehnician_def)
    draft_nou.update({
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
    })
    reset_draft("act_draft", draft_nou, "act_cnt")
    piese_rows = _parse_piese_json(raport.get("piese_json"))
    st.session_state["df_piese_editor"] = (
        pd.DataFrame(piese_rows, columns=PIESE_COLUMNS) if piese_rows else pd.DataFrame(columns=PIESE_COLUMNS)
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


def _cauta_oferte_asociate(firma: str) -> list[dict]:
    firma_low = str(firma or "").strip().lower()
    if not firma_low:
        return []
    return [
        of for of in _get_oferte_cached()
        if isinstance(of, dict)
        and firma_low in " ".join(str(of.get(k) or "") for k in ("firma", "nume_firma", "client", "denumire_firma")).lower()
    ]


def _format_eticheta_oferta(of: dict, idx: int) -> str:
    cod = of.get("numar") or of.get("cod") or of.get("nr_oferta") or of.get("id") or (idx + 1)
    titlu = of.get("titlu") or of.get("denumire") or of.get("obiect") or "Ofertă"
    return f"#{cod} — {titlu}"


@st.dialog("📂 Istoric Rapoarte Salvate")
def _dialog_istoric_rapoarte(tehnician_def: str) -> None:
    rapoarte = ReparatiiRepository.get_all() or []
    if not rapoarte:
        st.caption("Nu există rapoarte salvate.")
        return
    for rep in rapoarte[:25]:
        rid = rep.get("id")
        rev_nr = int(rep.get("revizie_nr") or 1)
        st_rep = rep.get("status_raport") or STATUS_CIORNA
        c1, c2 = st.columns([3.8, 1.4], vertical_alignment="center")
        with c1:
            st.write(f"**#{rid}** | {rep.get('firma') or '-'} — {rep.get('masina') or '-'} | Rev. {rev_nr} | *{st_rep}*")
        with c2:
            if st.button("✏️ Încarcă", key=f"dlg_edit_rep_{rid}", use_container_width=True):
                _incarca_raport_in_draft(rep, tehnician_def, pentru_revizie=st_rep == STATUS_VERIFICAT)
                st.rerun()


@st.dialog("🧩 Piese folosite la intervenție", width="large")
def _dialog_piese_interventie(editable: bool) -> None:
    base_df = _normalizare_df_piese(st.session_state.get("df_piese_editor"))
    catalog = _get_piese_detaliate_cached()

    if editable:
        mod_adaugare = st.radio(
            "Mod adăugare piesă",
            options=["Din catalogul de piese", "Date parțiale (de completat la birou)"],
            horizontal=True,
            key="dlg_piese_mod_adaugare",
        )

        if mod_adaugare == "Din catalogul de piese":
            if not catalog:
                st.info("Catalogul de piese este gol. Poți folosi varianta **Date parțiale (de completat la birou)**.")
            else:
                cautare = st.text_input("Filtrează după denumire / cod", key="dlg_piese_filter")
                filtrate = catalog
                if cautare.strip():
                    q = cautare.strip().lower()
                    filtrate = [
                        p for p in catalog
                        if q in " ".join(str(p.get(k) or "") for k in ("denumire", "cod", "cod_piesa", "producator")).lower()
                    ]
                if not filtrate:
                    st.caption("Nicio piesă nu corespunde filtrului.")
                else:
                    etichete = []
                    for p in filtrate[:100]:
                        den = str(p.get("denumire") or "").strip()
                        cod = str(p.get("cod") or p.get("cod_piesa") or "").strip()
                        etichete.append(f"{den} [{cod}]" if cod else den)

                    c1, c2, c3 = st.columns([3.0, 1.0, 1.3])
                    with c1:
                        idx_p = st.selectbox(
                            "Alege piesa din tabel",
                            options=list(range(len(filtrate))),
                            format_func=lambda i: etichete[i],
                            key="dlg_piese_cat_idx",
                        )
                    with c2:
                        cant_cat = st.number_input("Cantitate", min_value=0.1, value=1.0, step=1.0, key="dlg_piese_cat_cant")
                    with c3:
                        tip_cat = st.selectbox("Tip", options=TIPURI_PIESA, key="dlg_piese_cat_tip")

                    piesa_obj = filtrate[idx_p]
                    furn_cat = str(piesa_obj.get("furnizor") or piesa_obj.get("producator") or "Depozit").strip() or "Depozit"
                    if st.button("➕ Adaugă din catalog", use_container_width=True, key="dlg_btn_add_cat"):
                        row_nou = {
                            "Piesa": str(piesa_obj.get("denumire") or "").strip(),
                            "Cantitate": float(cant_cat),
                            "Tip": tip_cat,
                            "Furnizor": furn_cat,
                            "Status_date": "Complet",
                        }
                        st.session_state["df_piese_editor"] = pd.concat(
                            [base_df, pd.DataFrame([row_nou])],
                            ignore_index=True,
                        )
                        st.session_state["act_editor_counter"] = st.session_state.get("act_editor_counter", 0) + 1
                        st.rerun()
        else:
            c1, c2 = st.columns([2.5, 1.5])
            with c1:
                den_partial = st.text_input(
                    "Denumire / reper parțial *",
                    placeholder="ex: Rulment ax debitare (cod lipsă)",
                    key="dlg_piese_part_den",
                )
            with c2:
                cod_partial = st.text_input(
                    "Cod / notă rapidă (opțional)",
                    placeholder="ex: din poză / măsurătoare",
                    key="dlg_piese_part_cod",
                )
            c3, c4, c5 = st.columns([1.0, 1.3, 1.7])
            with c3:
                cant_partial = st.number_input("Cantitate", min_value=0.1, value=1.0, step=1.0, key="dlg_piese_part_cant")
            with c4:
                tip_partial = st.selectbox("Tip", options=TIPURI_PIESA, key="dlg_piese_part_tip")
            with c5:
                furn_partial = st.text_input(
                    "Furnizor (opțional)",
                    value="De completat la birou",
                    key="dlg_piese_part_furn",
                )
            bifa_birou = st.checkbox(
                "Marchează pentru completare ulterioară la birou",
                value=True,
                key="dlg_piese_part_birou",
            )
            if st.button("➕ Adaugă piesă parțială", use_container_width=True, key="dlg_btn_add_part"):
                if not den_partial.strip():
                    st.warning("Introdu măcar o denumire sau un reper pentru piesă.")
                else:
                    piesa_txt = den_partial.strip()
                    if cod_partial.strip():
                        piesa_txt = f"{piesa_txt} ({cod_partial.strip()})"
                    furn_txt = (furn_partial or "").strip() or "De completat la birou"
                    row_nou = {
                        "Piesa": piesa_txt,
                        "Cantitate": float(cant_partial),
                        "Tip": tip_partial,
                        "Furnizor": furn_txt,
                        "Status_date": "De completat la birou" if bifa_birou else "Complet",
                    }
                    st.session_state["df_piese_editor"] = pd.concat(
                        [base_df, pd.DataFrame([row_nou])],
                        ignore_index=True,
                    )
                    st.session_state["act_editor_counter"] = st.session_state.get("act_editor_counter", 0) + 1
                    st.rerun()

        st.markdown("---")

    edited = st.data_editor(
        base_df,
        num_rows="dynamic" if editable else "fixed",
        disabled=not editable,
        use_container_width=True,
        key=f"dlg_piese_editor_{st.session_state.get('act_editor_counter', 0)}",
    )
    if editable and st.button("💾 Salvează piesele", type="primary", use_container_width=True):
        st.session_state["df_piese_editor"] = _normalizare_df_piese(edited)
        st.rerun()


def _render_ecran_raport_salvat(tehnician_def: str) -> None:
    rid_s = st.session_state["ultimul_id_salvat"]
    rev_s = int(st.session_state.get("raport_revizie", 1))
    status_s = st.session_state.get("status_raport", STATUS_VERIFICAT)

    st.success(f"✅ Raportul #{rid_s} (Rev. {rev_s} — {status_s}) este salvat.")
    if st.session_state.get("raport_locked"):
        st.warning("🔒 Raportul este verificat/generat. Deblochează-l pentru corecții.")

    oferte_gasite = _cauta_oferte_asociate(st.session_state.get("ultim_firma_raport", ""))
    oferta_selectata = None
    include_oferta_in_mail = False
    if oferte_gasite:
        idx_of = st.selectbox(
            "Ofertă asociată",
            options=list(range(len(oferte_gasite))),
            format_func=lambda i: _format_eticheta_oferta(oferte_gasite[i], i),
            key="act_sel_oferta_asociata",
        )
        oferta_selectata = oferte_gasite[idx_of]
        include_oferta_in_mail = st.checkbox("Include oferta în email", value=True, key="act_include_oferta_mail")

    col_act1, col_act2, col_act3, col_act4 = st.columns([1.3, 1.4, 1.7, 1.2])
    with col_act1:
        st.button("✏️ Corectează", use_container_width=True, on_click=_cb_deblocheaza_pentru_corectura, args=(tehnician_def,))
    with col_act2:
        if st.session_state.get("ultimul_pdf_bytes"):
            st.download_button(
                label="📥 Descarcă PDF",
                data=st.session_state["ultimul_pdf_bytes"],
                file_name=st.session_state.get("ultim_pdf_name") or f"Raport_{rid_s}_rev{rev_s}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
    with col_act3:
        if not st.session_state.get("email_raport_trimis") and st.button(
            "✅ Confirmă & Trimite Email", type="primary", use_container_width=True
        ):
            corp_mail = f"Vă atașăm raportul de intervenție #{rid_s} (Rev. {rev_s})."
            if include_oferta_in_mail and oferta_selectata:
                corp_mail += f"\n\nOfertă asociată: {_format_eticheta_oferta(oferta_selectata, 0)}"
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
            else:
                st.error(f"⚠️ Eroare la trimiterea emailului: {info_mail}")
    with col_act4:
        st.button("➕ Activitate nouă", use_container_width=True, on_click=_cb_activitate_noua, args=(tehnician_def,))


def _ruleaza_sync_fundal(payload: dict) -> None:
    try:
        background_sync_task(payload)
    except Exception as exc:
        logger.exception("Eroare la sincronizarea în fundal pentru raportul #%s: %s", payload.get("id"), exc)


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
        return

    draft = st.session_state["act_draft"]
    is_editable = bool(st.session_state.get("raport_draft_editabil", True)) and not bool(
        st.session_state.get("raport_locked", False)
    )

    firme_db = _get_firme_cached()
    if not firme_db:
        st.warning("⚠️ Adăugați cel puțin o firmă în nomenclatorul de Firme.")
        return

    ctx_firma, ctx_firma_id, ctx_masina, ctx_masina_id, _ = get_context_activ()

    firma_obj = None
    if ctx_firma_id is not None:
        firma_obj = next(
            (f for f in firme_db if isinstance(f, dict) and f.get("id") == ctx_firma_id),
            None,
        )
    if firma_obj is None and ctx_firma:
        ctx_firma_norm = ctx_firma.strip().lower()
        firma_obj = next(
            (
                f for f in firme_db
                if isinstance(f, dict)
                and str(f.get("nume_firma") or "").strip().lower() == ctx_firma_norm
            ),
            None,
        )

    if not firma_obj:
        st.info("ℹ️ Selectează o firmă din **Bara de context globală** de sus pentru a completa raportul de intervenție.")
        _render_istoric_rapoarte_editabile(tehnician_def)
        return

    sel_firma = str(firma_obj.get("nume_firma") or ctx_firma or "").strip()
    email_client_sel = _extrage_email_client(firma_obj)
    masini_db = _get_masini_by_firma_cached(firma_obj.get("id"))

    # Rezolvăm utilajul direct din contextul global (fallback la draft dacă edităm un raport)
    match_masina = None
    if ctx_masina_id is not None:
        match_masina = next(
            (m for m in masini_db if isinstance(m, dict) and m.get("id") == ctx_masina_id and m.get("denumire")),
            None,
        )
    if match_masina is None and ctx_masina:
        ctx_masina_norm = ctx_masina.strip().lower()
        match_masina = next(
            (
                m for m in masini_db
                if isinstance(m, dict)
                and str(m.get("denumire") or "").strip().lower() == ctx_masina_norm
            ),
            None,
        )

    if match_masina:
        sel_masina = str(match_masina["denumire"]).strip()
    elif ctx_masina:
        sel_masina = ctx_masina.strip()
    elif draft.get("edit_rec_id") is not None and draft.get("sel_masina"):
        sel_masina = str(draft["sel_masina"]).strip()
    else:
        sel_masina = OPT_MASINA_IMPLICIT
    draft["sel_masina"] = sel_masina

    top_a1, top_a2 = st.columns([4, 1], vertical_alignment="center")
    with top_a1:
        st.caption(
            f"Firmă: **{sel_firma}** | Utilaj: **{sel_masina}** | "
            f"Status: **{st.session_state.get('status_raport', STATUS_CIORNA)}** | "
            f"Rev. **{int(draft.get('revizie_nr') or 1)}**"
        )
    with top_a2:
        st.button(
            "❌ Anulare Activitate",
            key="btn_anulare_act",
            use_container_width=True,
            on_click=_cb_anulare_activitate,
            args=(tehnician_def,),
        )

    k_sub, _ = lega_camp("act_draft", "sel_sub", OPT_SUB_IMPLICIT, "act", "act_cnt")
    k_titlu, _ = lega_camp("act_draft", "titlu_lucrare", "Intervenție tehnică", "act", "act_cnt")
    c_sub, c_titlu = st.columns([1.2, 2.8])
    with c_sub:
        sel_subansamblu = st.text_input(
            "Subansamblu",
            key=k_sub,
            disabled=not is_editable,
            on_change=sync_camp,
            args=("act_draft", k_sub, "sel_sub"),
        )
    with c_titlu:
        titlu_lucrare = st.text_input(
            "Titlu",
            key=k_titlu,
            disabled=not is_editable,
            on_change=sync_camp,
            args=("act_draft", k_titlu, "titlu_lucrare"),
        )

    t_det, t_fin = st.tabs(["📋 Constatări & Soluție", "⚙️ Detalii & Finalizare"])
    with t_det:
        k_simptom, _ = lega_camp("act_draft", "simptom", "", "act", "act_cnt")
        simptom = st.text_area("Simptom", key=k_simptom, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_simptom, "simptom"))
        k_defect, _ = lega_camp("act_draft", "defect", "", "act", "act_cnt")
        defect = st.text_area("Defect", key=k_defect, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_defect, "defect"))
        k_sol, _ = lega_camp("act_draft", "solutie", "", "act", "act_cnt")
        solutie = st.text_area("Activități efectuate", key=k_sol, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_sol, "solutie"))
        k_opt, _ = lega_camp("act_draft", "optimizari", "", "act", "act_cnt")
        optimizari = st.text_area("Recomandări", key=k_opt, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_opt, "optimizari"))

    with t_fin:
        c_dur, c_tip, c_stare = st.columns(3)
        k_dur, _ = lega_camp("act_draft", "durata_min", 60, "act", "act_cnt", transform=lambda x: int(x or 60))
        durata_min = c_dur.number_input("Durată (min)", step=15, key=k_dur, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_dur, "durata_min"))
        k_tip, _ = lega_camp("act_draft", "tip_interventie", "reparatie", "act", "act_cnt")
        tip_interventie = c_tip.selectbox("Tip", options=["reparatie", "diagnostic", "consultanta"], key=k_tip, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_tip, "tip_interventie"))
        k_stare, _ = lega_camp("act_draft", "stare_fin", "Funcțională", "act", "act_cnt")
        stare_fin = c_stare.selectbox("Stare finală", options=["Funcțională", "În testare", "Oprită / Necesar piese"], key=k_stare, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_stare, "stare_fin"))

        c_t1, c_t2 = st.columns(2)
        k_tehn, _ = lega_camp("act_draft", "tehnician", tehnician_def, "act", "act_cnt")
        tehnician = c_t1.text_input("Tehnician", key=k_tehn, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_tehn, "tehnician"))
        k_verif, _ = lega_camp("act_draft", "verificator", "Client", "act", "act_cnt")
        verificator = c_t2.text_input("Verificat de", key=k_verif, disabled=not is_editable, on_change=sync_camp, args=("act_draft", k_verif, "verificator"))

    df_piese = _normalizare_df_piese(st.session_state.get("df_piese_editor"))
    piese_valide = df_piese.to_dict(orient="records")
    nr_incomplete = int((df_piese["Status_date"] == "De completat la birou").sum()) if not df_piese.empty else 0

    a_piese, a_save = st.columns([1.4, 2.6])
    with a_piese:
        label_piese = f"🧩 Piese ({len(piese_valide)})" + (f" · {nr_incomplete} la birou" if nr_incomplete else "")
        if st.button(label_piese, use_container_width=True):
            _dialog_piese_interventie(is_editable)

    este_revizie_noua = draft.get("edit_rec_id") is not None
    label_btn_salvare = (
        f"📄 Regenerează PDF (Rev. {int(draft.get('revizie_nr') or 2)})"
        if este_revizie_noua
        else "💾 Salvează Activitatea & PDF"
    )

    with a_save:
        salveaza_click = st.button(label_btn_salvare, type="primary", use_container_width=True, disabled=not is_editable)

    if salveaza_click:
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

        pdf_bytes = genereaza_pdf({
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
        })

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
            args=({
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
            },),
            daemon=True,
        ).start()
        st.rerun()