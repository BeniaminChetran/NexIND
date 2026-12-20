# -----------------------------------------
# ---- pages/admin_operatori_ui.py
# -----------------------------------------

from collections import defaultdict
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

from config import db_cursor

DEFAULT_MOD_OP_APP_URL = "https://modopapp-innnlsk9vmuatsw9gjfd86.streamlit.app"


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

    raise FileNotFoundError(
        "Nu am găsit 'repositories/operatori_repository.py'. "
        "Copiază fișierul în folderul 'repositories/' al aplicației principale."
    )


_REPO_MOD = _incarca_repo_operatori()
OPTIUNI_STATUS_SESIZARE = _REPO_MOD.OPTIUNI_STATUS_SESIZARE
OperatoriRepository = _REPO_MOD.OperatoriRepository
SesizariOperatoriRepository = _REPO_MOD.SesizariOperatoriRepository


def _get_firme_lista() -> list[dict]:
    with db_cursor() as cur:
        cur.execute("SELECT id, nume_firma FROM firme ORDER BY nume_firma ASC")
        rows = cur.fetchall() or []
    return [dict(r) if not isinstance(r, dict) else r for r in rows]


def _get_masini_by_firma(firma_id: int) -> list[dict]:
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, denumire, COALESCE(serie, '') AS serie
            FROM masini
            WHERE firma_id = %s
            ORDER BY denumire ASC
            """,
            (int(firma_id),),
        )
        rows = cur.fetchall() or []
    return [dict(r) if not isinstance(r, dict) else r for r in rows]


def _nume_utilizator_birou_curent() -> str:
    try:
        from utils.acces_conturi import get_cont_activ

        cont = get_cont_activ()
        return str(getattr(cont, "nume", "") or "Birou").strip()
    except Exception:
        return "Birou"


def _grupeaza_dupa_cheie(items: list[dict], cheie: str, fallback: str = "Nesetat") -> dict[str, list[dict]]:
    grupe: dict[str, list[dict]] = defaultdict(list)
    for it in items or []:
        if not isinstance(it, dict):
            continue
        val = str(it.get(cheie) or "").strip() or fallback
        grupe[val].append(it)
    return dict(sorted(grupe.items(), key=lambda kv: kv[0].lower()))


def render_administrare_operatori_si_sesizari() -> None:
    st.subheader("👷 Operatori, Alocări Mașini & Sesizări Teren")

    firme = _get_firme_lista()
    if not firme:
        st.warning("Nu există firme definite în baza de date.")
        return

    base_url_op = st.text_input(
        "🌐 URL aplicație ModOpApp",
        value=st.session_state.get("admin_mod_op_base_url", DEFAULT_MOD_OP_APP_URL),
        key="admin_mod_op_base_url",
    ).strip().rstrip("/")

    tab_aloc, tab_ses = st.tabs(["⚙️ Alocare Firmă & Mașini", "📩 Sesizări & Răspunsuri Birou"])

    with tab_aloc:
        operatori = OperatoriRepository.get_operatori_activi() or []

        with st.expander("➕ Adaugă / Editează operator & alocare mașini", expanded=False):
            op_optiuni = ["➕ Operator nou"] + [
                f"#{o['id']} — {o['nume']} ({o['firma_nume']})" for o in operatori
            ]
            sel_op = st.selectbox(
                "Alege operatorul pentru editare sau adaugă unul nou",
                options=op_optiuni,
                key="admin_op_sel_operator",
            )

            op_existent = None
            if sel_op != "➕ Operator nou":
                op_id_num = int(sel_op.split("—")[0].replace("#", "").strip())
                op_existent = next((o for o in operatori if int(o["id"]) == op_id_num), None)

            firma_map = {f"{f['nume_firma']} (#{f['id']})": int(f["id"]) for f in firme}
            firma_lbl_list = list(firma_map.keys())
            firma_id_map_inv = {v: k for k, v in firma_map.items()}

            firma_default_lbl = (
                firma_id_map_inv.get(int(op_existent["firma_id"]), firma_lbl_list[0])
                if op_existent
                else firma_lbl_list[0]
            )

            with st.form("form_alocare_operator_birou"):
                c1, c2 = st.columns(2)
                with c1:
                    nume = st.text_input(
                        "Nume operator *",
                        value=str(op_existent.get("nume") or "") if op_existent else "",
                        placeholder="ex: Ion Popescu",
                    )
                with c2:
                    telefon = st.text_input(
                        "Telefon (folosit și la conectarea rapidă) *",
                        value=str(op_existent.get("telefon") or "") if op_existent else "",
                        placeholder="ex: 0722123456",
                    )

                c3, c4 = st.columns(2)
                with c3:
                    firma_sel_lbl = st.selectbox(
                        "Firmă alocată *",
                        options=firma_lbl_list,
                        index=firma_lbl_list.index(firma_default_lbl),
                    )
                with c4:
                    cod_acces = st.text_input(
                        "Cod acces / PIN (opțional)",
                        value=str(op_existent.get("cod_acces") or "") if op_existent else "",
                        placeholder="lasă gol dacă nu ceri PIN",
                    )

                firma_id_sel = firma_map[firma_sel_lbl]
                masini_firma = _get_masini_by_firma(firma_id_sel)
                masina_lbl_to_id = {
                    (f"{m['denumire']} ({m['serie']})" if str(m.get("serie") or "").strip() else str(m["denumire"])): int(m["id"])
                    for m in masini_firma
                }
                masina_id_to_lbl = {v: k for k, v in masina_lbl_to_id.items()}

                alocate_curente_ids = op_existent.get("masini_alocate_ids", []) if op_existent else []
                default_masini_lbl = [
                    masina_id_to_lbl[mid] for mid in alocate_curente_ids if mid in masina_id_to_lbl
                ]

                masini_selectate_lbl = st.multiselect(
                    "Mașini alocate operatorului (gol = toate mașinile firmei)",
                    options=list(masina_lbl_to_id.keys()),
                    default=default_masini_lbl,
                )

                activ = st.checkbox(
                    "Operator activ",
                    value=bool(op_existent.get("activ", True)) if op_existent else True,
                )

                salveaza = st.form_submit_button("💾 Salvează alocarea", type="primary", use_container_width=True)
                if salveaza:
                    if not str(nume or "").strip():
                        st.error("Completează numele operatorului.")
                    else:
                        masini_ids_finale = [masina_lbl_to_id[lbl] for lbl in masini_selectate_lbl]
                        saved_id = OperatoriRepository.upsert_operator(
                            {
                                "id": int(op_existent["id"]) if op_existent else None,
                                "nume": nume.strip(),
                                "telefon": telefon.strip(),
                                "cod_acces": cod_acces.strip(),
                                "firma_id": firma_id_sel,
                                "masini_alocate_ids": masini_ids_finale,
                                "activ": activ,
                            }
                        )
                        link_personal = f"{base_url_op}/?op={saved_id}"
                        st.success(f"Alocarea a fost salvată (ID operator #{saved_id}).")
                        st.code(link_personal, language="text")

        with st.expander(f"🔗 Operatori activi configurați & Link-uri directe ({len(operatori)})", expanded=False):
            if not operatori:
                st.info("Nu există încă operatori activi.")
            else:
                masini_cache_firma: dict[int, dict[int, str]] = {}
                grupe_firme = _grupeaza_dupa_cheie(operatori, "firma_nume", fallback="Fără firmă")

                for firma_nume, ops_firma in grupe_firme.items():
                    with st.expander(f"🏢 {firma_nume} ({len(ops_firma)} operatori)", expanded=False):
                        for o in ops_firma:
                            op_id = o["id"]
                            alocate_ids = o.get("masini_alocate_ids") or []
                            nr_aloc = "Toate mașinile firmei" if not alocate_ids else f"{len(alocate_ids)} mașini"
                            with st.expander(f"👷 #{op_id} — {o['nume']} · {nr_aloc}", expanded=False):
                                with st.expander("📋 Date & Link direct operator", expanded=False):
                                    st.write(f"**Telefon:** {o.get('telefon') or '—'}")
                                    st.code(f"{base_url_op}/?op={op_id}", language="text")

                                with st.expander(f"🏭 Mașini alocate ({len(alocate_ids) if alocate_ids else 'Toate'})", expanded=False):
                                    if not alocate_ids:
                                        st.caption("Toate mașinile firmei sunt accesibile.")
                                    else:
                                        fid = int(o["firma_id"])
                                        if fid not in masini_cache_firma:
                                            m_rows = _get_masini_by_firma(fid)
                                            masini_cache_firma[fid] = {
                                                int(m["id"]): (
                                                    f"{m['denumire']} ({m['serie']})"
                                                    if str(m.get("serie") or "").strip()
                                                    else str(m["denumire"])
                                                )
                                                for m in m_rows
                                            }
                                        m_map = masini_cache_firma[fid]
                                        for mid in alocate_ids:
                                            st.markdown(f"- **{m_map.get(int(mid), f'Mașină #{mid}')}**")

    with tab_ses:
        sesizari = SesizariOperatoriRepository.get_sesizari_recente(limit=50) or []
        if not sesizari:
            st.info("Nu există sesizări trimise de operatori.")
            return

        utilizator_curent = _nume_utilizator_birou_curent()
        grupe_status = _grupeaza_dupa_cheie(sesizari, "status_sesizare", fallback="Nesetat")

        for status_nume, lista_ses in grupe_status.items():
            with st.expander(f"🚨 {status_nume} ({len(lista_ses)} sesizări)", expanded=False):
                for s in lista_ses:
                    s_id = s["id"]
                    header = (
                        f"#{s_id} • {s['firma_nume']} — {s['masina_nume']} • "
                        f"Operator: {s['operator_nume']} ({s['grad_urgenta']})"
                    )
                    with st.expander(header, expanded=False):
                        with st.expander("🧾 Detalii sesizare & manifestare", expanded=False):
                            st.write(f"**Stare mașină raportată:** {s.get('stare_masina')}")
                            if s.get("cod_eroare"):
                                st.write(f"**Cod eroare:** `{s['cod_eroare']}`")
                            st.write(f"**Manifestare:** {s.get('manifestare')}")
                            if s.get("cerere_explicatii"):
                                st.info(f"**Cerere explicații operator:** {s['cerere_explicatii']}")

                        with st.expander("💬 Răspuns & Instrucțiuni birou", expanded=False):
                            with st.form(f"form_rasp_ses_{s_id}"):
                                rasp = st.text_area(
                                    "Răspuns / Instrucțiuni birou",
                                    value=str(s.get("raspuns_birou") or ""),
                                    key=f"txt_rasp_{s_id}",
                                )
                                status_curent = str(s.get("status_sesizare") or "")
                                opt_status = list(OPTIUNI_STATUS_SESIZARE)
                                if status_curent and status_curent not in opt_status:
                                    opt_status.append(status_curent)
                                idx_st = opt_status.index(status_curent) if status_curent in opt_status else 0
                                status_nou = st.selectbox(
                                    "Status sesizare",
                                    options=opt_status,
                                    index=idx_st,
                                    key=f"sel_st_{s_id}",
                                )
                                if st.form_submit_button("Trimite răspuns", type="primary"):
                                    if status_nou == "Rezolvat":
                                        SesizariOperatoriRepository.rezolva_si_salveaza_in_activitati(
                                            sesizare_id=int(s_id),
                                            raspuns_birou=rasp,
                                            utilizator_birou=utilizator_curent,
                                            reactiveaza_masina=True,
                                        )
                                    else:
                                        SesizariOperatoriRepository.raspunde_la_sesizare(
                                            sesizare_id=int(s_id),
                                            raspuns_birou=rasp,
                                            status_nou=status_nou,
                                        )
                                    st.success("Răspunsul a fost salvat.")