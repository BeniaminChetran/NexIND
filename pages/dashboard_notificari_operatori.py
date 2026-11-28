# -----------------------------------------
# ---- pages/dashboard_notificari_operatori.py
# -----------------------------------------

import importlib
import importlib.util
import os
import sys
import streamlit as st

APP_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MOD_OP_ROOT = os.path.join(APP_ROOT, "ModOpApp")

for _p in (APP_ROOT, MOD_OP_ROOT):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)


def _incarca_repo_operatori():
    try:
        return importlib.import_module("repositories.operatori_repository")
    except ModuleNotFoundError:
        pass

    repo_path = os.path.join(MOD_OP_ROOT, "repositories", "operatori_repository.py")
    if os.path.isfile(repo_path):
        spec = importlib.util.spec_from_file_location("mod_op_operatori_repository", repo_path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

    return None


def render_notificari_sesizari_dashboard() -> None:
    repo_mod = _incarca_repo_operatori()
    if repo_mod is None:
        return

    ses_repo = repo_mod.SesizariOperatoriRepository
    statusuri_rapide = getattr(
        repo_mod,
        "OPTIUNI_STATUS_RAPID_DASHBOARD",
        ("Preluat", "În așteptare", "Rezolvat"),
    )

    try:
        toate = ses_repo.get_sesizari_recente(limit=50) or []
    except Exception:
        return

    statusuri_inchise = {"Rezolvat", "Închisă"}
    deschise = [s for s in toate if str(s.get("status_sesizare") or "Nouă") not in statusuri_inchise]

    if not deschise:
        return

    nr_noi = sum(1 for s in deschise if str(s.get("status_sesizare") or "Nouă") == "Nouă")
    nr_asteptare = sum(1 for s in deschise if str(s.get("status_sesizare") or "") == "În așteptare")
    nr_explicatii = sum(1 for s in deschise if str(s.get("cerere_explicatii") or "").strip())

    col_n1, col_n2 = st.columns([4.2, 1.0], vertical_alignment="center")
    with col_n1:
        detalii_extra = []
        if nr_noi:
            detalii_extra.append(f"**{nr_noi}** noi")
        if nr_asteptare:
            detalii_extra.append(f"**{nr_asteptare}** în așteptare")
        if nr_explicatii:
            detalii_extra.append(f"**{nr_explicatii}** cu cerere explicații")
        extra_txt = f" ({' • '.join(detalii_extra)})" if detalii_extra else ""
        st.warning(
            f"🔔 **Notificare Operatori Teren:** Ai **{len(deschise)}** sesizări/cereri active{extra_txt}."
        )
    with col_n2:
        if st.button("🔄 Refresh", key="dash_op_btn_refresh", use_container_width=True):
            ses_repo.get_sesizari_recente.clear()
            st.rerun()

    with st.expander(f"📋 Gestionează sesizările active ({len(deschise)})", expanded=True):
        for s in deschise[:15]:
            sid = int(s["id"])
            status_act = str(s.get("status_sesizare") or "Nouă")
            urg = str(s.get("grad_urgenta") or "Mediu")
            data_txt = str(s.get("data_creare") or "")[:16]
            cod_txt = f" • Cod: `{s['cod_eroare']}`" if str(s.get("cod_eroare") or "").strip() else ""

            st.markdown(
                f"**#{sid}** — **{s.get('masina_nume')}** ({s.get('firma_nume')}) • "
                f"Operator: **{s.get('operator_nume')}** • Status: **`{status_act}`** • "
                f"Urgență: **{urg}**{cod_txt} • *{data_txt}*"
            )
            st.write(f"**Manifestare:** {s.get('manifestare')}")
            if str(s.get("cerere_explicatii") or "").strip():
                st.info(f"**Cerere explicații:** {s.get('cerere_explicatii')}")

            c_b1, c_b2, c_b3, c_nota = st.columns([1.0, 1.1, 1.0, 2.5], vertical_alignment="center")
            nota_key = f"dash_op_nota_{sid}"
            with c_nota:
                nota_val = st.text_input(
                    "Răspuns / Notă (opțional)",
                    value=str(s.get("raspuns_birou") or ""),
                    key=nota_key,
                    placeholder="Instrucțiune scurtă pentru operator...",
                    label_visibility="collapsed",
                )

            def _seteaza(st_target: str, _sid: int = sid, _nota: str = nota_val):
                ses_repo.actualizeaza_status_sesizare(
                    sesizare_id=_sid,
                    status_nou=st_target,
                    raspuns_birou=_nota if _nota.strip() else None,
                )

            with c_b1:
                if st.button(
                    "👀 Preluat",
                    key=f"dash_op_preluat_{sid}",
                    use_container_width=True,
                    disabled=(status_act == statusuri_rapide[0]),
                ):
                    _seteaza(statusuri_rapide[0])
                    st.rerun()

            with c_b2:
                if st.button(
                    "⏳ În așteptare",
                    key=f"dash_op_asteptare_{sid}",
                    use_container_width=True,
                    disabled=(status_act == statusuri_rapide[1]),
                ):
                    _seteaza(statusuri_rapide[1])
                    st.rerun()

            with c_b3:
                if st.button(
                    "✅ Rezolvat",
                    key=f"dash_op_rezolvat_{sid}",
                    type="primary",
                    use_container_width=True,
                ):
                    _seteaza(statusuri_rapide[2])
                    st.rerun()

            st.markdown("---")