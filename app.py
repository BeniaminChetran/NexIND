# -----------------------------------------
# ---- app.py (Meniu 2 Niveluri)
# -----------------------------------------

import base64
import importlib
import os
import traceback

from dotenv import load_dotenv
from PIL import Image
import streamlit as st
import streamlit.components.v1 as components

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_WIN_PATH = os.path.join(BASE_DIR, "Nexind.ico")
ICON_ANDROID_PATH = os.path.join(BASE_DIR, "Nexind_android.png")


@st.cache_resource
def _incarca_iconita_pagina(android_path: str, win_path: str):
    if os.path.isfile(android_path):
        return Image.open(android_path)
    if os.path.isfile(win_path):
        return Image.open(win_path)
    return "⚙️"


@st.cache_resource
def _incarca_android_logo_b64(android_path: str) -> str | None:
    if not os.path.isfile(android_path):
        return None
    with open(android_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


PAGE_ICON = _incarca_iconita_pagina(ICON_ANDROID_PATH, ICON_WIN_PATH)
ANDROID_LOGO_B64 = _incarca_android_logo_b64(ICON_ANDROID_PATH)

st.set_page_config(
    page_title="NexInd CMMS Enterprise Dashboard",
    page_icon=PAGE_ICON,
    layout="wide",
    initial_sidebar_state="collapsed",
)

if ANDROID_LOGO_B64 is not None:
    st.logo(ICON_ANDROID_PATH)

st.markdown(
    """
    <style>
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="collapsedControl"] {
            display: none !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def _injecteaza_script_ui_unic(b64_png: str | None) -> None:
    icon_script = ""
    if b64_png:
        data_uri = f"data:image/png;base64,{b64_png}"
        icon_script = f"""
            const head = doc.head;
            if (!doc.querySelector('link[data-nexind-icon="1"]')) {{
                doc.querySelectorAll('link[rel*="icon"], link[rel="apple-touch-icon"]').forEach(el => el.remove());
                ['icon', 'shortcut icon', 'apple-touch-icon'].forEach(relType => {{
                    const link = doc.createElement('link');
                    link.rel = relType;
                    link.type = 'image/png';
                    link.href = '{data_uri}';
                    link.setAttribute('data-nexind-icon', '1');
                    head.appendChild(link);
                }});
            }}
        """

    components.html(
        f"""
        <script>
        (function() {{
            try {{
                const doc = window.parent.document;
                {icon_script}
                let rafId = null;

                function applyAttr() {{
                    rafId = null;
                    doc.querySelectorAll('[data-testid="stSelectbox"] input:not([data-nexind-autofill-blocked="1"])').forEach(inp => {{
                        inp.dataset.nexindAutofillBlocked = "1";
                        inp.setAttribute('autocomplete', 'off');
                        inp.setAttribute('data-lpignore', 'true');
                        inp.setAttribute('data-1p-ignore', 'true');
                        inp.setAttribute('data-form-type', 'other');
                    }});
                }}

                function scheduleApplyAttr() {{
                    if (rafId === null) {{
                        rafId = window.parent.requestAnimationFrame(applyAttr);
                    }}
                }}

                applyAttr();
                if (!window.parent.__nexindSelectboxObserver && doc.body) {{
                    window.parent.__nexindSelectboxObserver = new MutationObserver(scheduleApplyAttr);
                    window.parent.__nexindSelectboxObserver.observe(doc.body, {{ childList: true, subtree: true }});
                }}
            }} catch (e) {{
                console.warn("NexInd UI init:", e);
            }}
        }})();
        </script>
        """,
        height=0,
        width=0,
    )


if not st.session_state.get("_nexind_ui_init_done", False):
    _injecteaza_script_ui_unic(ANDROID_LOGO_B64)
    st.session_state["_nexind_ui_init_done"] = True


@st.cache_resource
def _incarca_handler_pagina(module_path: str, func_name: str):
    mod = importlib.import_module(module_path)
    if not hasattr(mod, func_name):
        raise AttributeError(f"Modulul '{module_path}' nu definește funcția '{func_name}'.")
    return getattr(mod, func_name)


def _obtine_parola_sesiune() -> str:
    try:
        from repositories.setari_repository import SetariRepository
        setari = SetariRepository.get_setari() or {}
        return str(setari.get("pass") or "").strip()
    except Exception:
        return str(os.getenv("DASHBOARD_PASS") or "").strip()


def _log_off():
    st.session_state["sesiune_logata"] = False
    st.session_state["is_unlocked"] = False
    st.session_state["preturi_deblocate"] = False
    st.rerun()


def _asigura_autentificare_sesiune() -> bool:
    """Cere autentificarea o singură dată pe sesiune (sau după Log off)."""
    if st.session_state.get("sesiune_logata", False):
        st.session_state["is_unlocked"] = True
        st.session_state["preturi_deblocate"] = True
        return True

    parola_salvata = _obtine_parola_sesiune()
    if not parola_salvata:
        st.session_state["sesiune_logata"] = True
        st.session_state["is_unlocked"] = True
        st.session_state["preturi_deblocate"] = True
        return True

    st.title("🛠️ NexInd CMMS Dashboard")
    st.caption("Autentificare unică pe sesiune. Rămâi conectat până apeși **Log off**.")

    with st.form("form_login_sesiune_unica", clear_on_submit=True):
        parola_introdusa = st.text_input("Parolă acces", type="password")
        submit_login = st.form_submit_button("🔓 Intră în aplicație", type="primary")
        if submit_login:
            if parola_introdusa == parola_salvata:
                st.session_state["sesiune_logata"] = True
                st.session_state["is_unlocked"] = True
                st.session_state["preturi_deblocate"] = True
                st.rerun()
            else:
                st.error("❌ Parolă incorectă.")

    return False


def _blocheaza_sesiune():
    st.session_state["is_unlocked"] = False
    st.session_state["preturi_deblocate"] = False
    st.toast("🔒 Elementele protejate au fost blocate.")


def render_deblocare():
    from repositories.setari_repository import SetariRepository

    st.subheader("🔐 SistemAdmin — Stare Sesiune & Deblocare")
    setari = SetariRepository.get_setari()
    parola_salvata = str(setari.get("pass") or "").strip()

    if not parola_salvata:
        st.warning(
            "⚠️ Nu există nicio parolă configurată în baza de date (`setari.pass`). "
            "Poți seta una în **SistemAdmin → Setări**."
        )

    if st.session_state.get("is_unlocked", False):
        st.success("🔓 **Sesiune activă și deblocată** — Ai acces complet pe această sesiune.")
        st.button(
            "🔒 Blochează elementele protejate",
            type="primary",
            on_click=_blocheaza_sesiune,
        )
    else:
        st.info("🔒 **Elemente protejate blocate** — Introdu parola pentru a debloca.")
        with st.form("form_deblocare_admin", clear_on_submit=True):
            parola_introdusa = st.text_input("Parolă administrator", type="password")
            submit_unlock = st.form_submit_button("🔓 Deblochează", type="primary")
            if submit_unlock:
                if not parola_salvata:
                    st.error("Nu este definită o parolă în Setări.")
                elif parola_introdusa == parola_salvata:
                    st.session_state["is_unlocked"] = True
                    st.session_state["preturi_deblocate"] = True
                    st.rerun()
                else:
                    st.error("❌ Parolă incorectă!")


MENIU_STRUCTURA = {
    "📈 0. DashBoard": {
        "📊 Indicatori & Analiză": ("pages.dashboard", "render_dashboard"),
        "✅ De făcut & Teren": ("pages.de_facut", "render_de_facut"),
    },
    "🚨 1. Diagnostic & Documentație": {
        "🛠️ Asistent Defecte": ("pages.asistent_defecte", "render_page"),
        "📚 Index & Căutare Docs (GDrive)": ("pages.documentatie_gdrive", "render_documentatie_gdrive"),
        "📄 Documentații": ("pages.documentatii", "render_documentatii"),
    },
    "🛠️ 2. Execuție & Rapoarte": {
        "📝 Intervenții": ("pages.activitati", "render_activitati"),
        "⚡ Reparații electronice": ("pages.reparatii_electronice", "render_reparatii_electronice"),
        "🛡️ Mentenanță preventivă": ("pages.mentenanta", "render_mentenanta"),
        "📊 Măsurători": ("pages.masuratori", "render_masuratori"),
        "📋 Istoric": ("pages.istoric", "render_istoric"),
        "🔮 Predicții": ("pages.predictii", "render_predictii"),
    },
    "💼 3. Oferte & Comercial": {
        "💼 Oferte de preț": ("pages.oferte", "render_oferte"),
        "🧮 Calculator Prețuri Vânzare": ("pages.simulator_preturi", "render_simulator_preturi"),
        "📦 Comenzi (Furnizori & Clienți)": ("pages.comenzi", "render_comenzi"),
    },
    "📦 4. Nomenclatoare & Stocuri": {
        "📦 Piese": ("pages.piese", "render_piese"),
        "🦾 Mașini": ("pages.masini", "render_masini"),
        "🏢 Firme": ("pages.firme", "render_firme"),
        "📋 Catalog & Fișe Tip Mentenanță": ("pages.fise_mentenanta", "render_fise_mentenanta"),
    },
    "🔐 SistemAdmin": {
        "🔑 Deblocare": ("__local__", "render_deblocare"),
        "⚙️ Setări": ("pages.setari", "render_setari"),
        "👷 Operatori & Sesizări": ("pages.admin_operatori_ui", "render_administrare_operatori_si_sesizari"),
    },
}

CATEGORII_LISTA = list(MENIU_STRUCTURA.keys())

if not _asigura_autentificare_sesiune():
    st.stop()

c_title, c_logout = st.columns([5.2, 0.8], vertical_alignment="center")
with c_title:
    st.title("🛠️ NexInd CMMS Dashboard")
with c_logout:
    st.button("🚪 Log off", use_container_width=True, key="btn_app_log_off", on_click=_log_off)

st.markdown("---")

if st.session_state.get("nav_categorie_principala") not in CATEGORII_LISTA:
    st.session_state["nav_categorie_principala"] = CATEGORII_LISTA[0]

col_cat, col_sub = st.columns([1.3, 1.7])
with col_cat:
    categorie_sel = st.selectbox(
        "Meniu Principal",
        options=CATEGORII_LISTA,
        key="nav_categorie_principala",
    )

submeniuri = MENIU_STRUCTURA[categorie_sel]
submeniuri_lista = list(submeniuri.keys())
if st.session_state.get("nav_submeniu_activ") not in submeniuri_lista:
    st.session_state["nav_submeniu_activ"] = submeniuri_lista[0]

with col_sub:
    submeniu_sel = st.selectbox(
        "Sub-modul",
        options=submeniuri_lista,
        key="nav_submeniu_activ",
    )

st.markdown("---")

mod_path, func_name = submeniuri[submeniu_sel]
try:
    if mod_path == "__local__":
        render_deblocare()
    else:
        handler = _incarca_handler_pagina(mod_path, func_name)
        handler()
except Exception as exc:
    st.error(f"❌ Eroare la încărcarea modulului **{submeniu_sel}**: `{exc}`")
    with st.expander("Detalii tehnice (Traceback)"):
        st.code(traceback.format_exc(), language="python")