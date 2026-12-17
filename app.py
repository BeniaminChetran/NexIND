# -----------------------------------------
# ---- app.py (Meniu 2 Niveluri)
# -----------------------------------------

import base64
import hashlib
import hmac
import importlib
import json
import os
import time
import traceback

from dotenv import load_dotenv
from PIL import Image
import streamlit as st
import streamlit.components.v1 as components

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_WIN_PATH = os.path.join(BASE_DIR, "Nexind.ico")
ICON_ANDROID_PATH = os.path.join(BASE_DIR, "Nexind_android.png")
SESSION_STORAGE_KEY = "nexind_cmms_auth_token_v1"
SESSION_TTL_DAYS = 14


@st.cache_resource
def _incarca_iconita_pagina(android_path: str, win_path: str):
    for p in (android_path, win_path):
        if p and os.path.isfile(p):
            try:
                with Image.open(p) as im:
                    im.load()
                    return im.copy()
            except Exception:
                continue
    return "⚙️"


@st.cache_resource
def _incarca_android_logo_b64(android_path: str) -> str | None:
    if not android_path or not os.path.isfile(android_path):
        return None
    try:
        with Image.open(android_path) as im:
            im.load()
        with open(android_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None


PAGE_ICON = _incarca_iconita_pagina(ICON_ANDROID_PATH, ICON_WIN_PATH)
ANDROID_LOGO_B64 = _incarca_android_logo_b64(ICON_ANDROID_PATH)

st.set_page_config(
    page_title="NexInd CMMS Enterprise Dashboard",
    page_icon=PAGE_ICON,
    layout="wide",
    initial_sidebar_state="collapsed",
)

if ANDROID_LOGO_B64 is not None:
    try:
        st.logo(ICON_ANDROID_PATH)
    except Exception:
        pass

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


# ---------------------------------------------------------
# PERSISTENȚĂ SESIUNE PE DISPOZITIV (LOCALSTORAGE + URL)
# ---------------------------------------------------------

def _obtine_parola_sesiune() -> str:
    try:
        from repositories.setari_repository import SetariRepository
        setari = SetariRepository.get_setari() or {}
        return str(setari.get("pass") or "").strip()
    except Exception:
        return str(os.getenv("DASHBOARD_PASS") or "").strip()


def _obtine_cheie_sesiune() -> bytes:
    secret = str(os.getenv("SESSION_SECRET_KEY") or "").strip()
    if not secret:
        parola = _obtine_parola_sesiune()
        secret = f"nexind-cmms-session-{parola or 'default'}"
    return secret.encode("utf-8")


def _genereaza_token_sesiune(zile_valabilitate: int = SESSION_TTL_DAYS) -> str:
    payload = {
        "exp": int(time.time()) + int(zile_valabilitate * 86400),
        "v": 1,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64_payload = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(
        _obtine_cheie_sesiune(),
        b64_payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{b64_payload}.{sig}"


def _valideaza_token_sesiune(token: str | None) -> bool:
    if not token or not isinstance(token, str) or "." not in token:
        return False
    try:
        b64_payload, sig = token.split(".", 1)
        sig_asteptata = hmac.new(
            _obtine_cheie_sesiune(),
            b64_payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(sig, sig_asteptata):
            return False

        padding = "=" * (-len(b64_payload) % 4)
        payload_json = base64.urlsafe_b64decode((b64_payload + padding).encode("ascii")).decode("utf-8")
        payload = json.loads(payload_json)
        return int(payload.get("exp") or 0) > int(time.time())
    except Exception:
        return False


def _sincronizeaza_local_storage(token_de_salvat: str | None = None, sterge: bool = False) -> None:
    """
    - sterge=True: șterge token-ul din localStorage și curăță parametrul ?s= din URL.
    - token_de_salvat: salvează token-ul în localStorage și îl pune în URL (?s=...).
    - ambele False/None: dacă există token în localStorage și lipsește din URL, îl atașează și reîncarcă.
    """
    payload_js = json.dumps({
        "key": SESSION_STORAGE_KEY,
        "token": token_de_salvat or "",
        "clear": bool(sterge),
    })
    components.html(
        f"""
        <script>
        (function() {{
            try {{
                const cfg = {payload_js};
                const win = window.parent;
                const url = new URL(win.location.href);

                if (cfg.clear) {{
                    win.localStorage.removeItem(cfg.key);
                    if (url.searchParams.has("s")) {{
                        url.searchParams.delete("s");
                        win.history.replaceState(null, "", url.toString());
                    }}
                    return;
                }}

                if (cfg.token) {{
                    win.localStorage.setItem(cfg.key, cfg.token);
                    if (url.searchParams.get("s") !== cfg.token) {{
                        url.searchParams.set("s", cfg.token);
                        win.history.replaceState(null, "", url.toString());
                    }}
                    return;
                }}

                const saved = win.localStorage.getItem(cfg.key);
                const current = url.searchParams.get("s");
                if (saved && current !== saved) {{
                    url.searchParams.set("s", saved);
                    win.location.replace(url.toString());
                }}
            }} catch (e) {{
                console.warn("NexInd session storage:", e);
            }}
        }})();
        </script>
        """,
        height=0,
        width=0,
    )


def _log_off():
    st.session_state["sesiune_logata"] = False
    st.session_state["is_unlocked"] = False
    st.session_state["preturi_deblocate"] = False
    st.session_state["logout_explicit"] = True
    st.session_state["_pending_clear_local_storage"] = True
    st.session_state.pop("_pending_save_token", None)
    try:
        if "s" in st.query_params:
            del st.query_params["s"]
    except Exception:
        pass
    st.rerun()


def _asigura_autentificare_sesiune() -> bool:
    if st.session_state.pop("_pending_clear_local_storage", False):
        _sincronizeaza_local_storage(sterge=True)

    pending_token = st.session_state.pop("_pending_save_token", None)
    if pending_token:
        _sincronizeaza_local_storage(token_de_salvat=pending_token)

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

    if not st.session_state.get("logout_explicit", False):
        token_url = st.query_params.get("s")
        if _valideaza_token_sesiune(token_url):
            st.session_state["sesiune_logata"] = True
            st.session_state["is_unlocked"] = True
            st.session_state["preturi_deblocate"] = True
            st.session_state["_pending_save_token"] = token_url
            return True

        # Dacă token-ul a fost invalid/expirat în URL, îl curățăm
        if token_url:
            try:
                del st.query_params["s"]
            except Exception:
                pass
            _sincronizeaza_local_storage(sterge=True)
        elif not st.session_state.get("_checked_local_storage_once", False):
            # Încercăm o singură dată recuperarea automată din localStorage (util când se deschide link-ul scurt)
            st.session_state["_checked_local_storage_once"] = True
            _sincronizeaza_local_storage()

    st.title("🛠️ NexInd CMMS")
    st.caption(
        f"Autentificare persistentă pe dispozitiv ({SESSION_TTL_DAYS} zile). "
        "Rămâi conectat când blochezi ecranul sau bagi aplicația în bară, până la **Log off**."
    )

    with st.form("form_login_sesiune_unica", clear_on_submit=True):
        parola_introdusa = st.text_input("Parolă acces", type="password")
        tine_minte = st.checkbox(f"Ține-mă conectat pe acest dispozitiv ({SESSION_TTL_DAYS} zile)", value=True)
        submit_login = st.form_submit_button("🔓 Intră în aplicație", type="primary")
        if submit_login:
            if parola_introdusa == parola_salvata:
                st.session_state["sesiune_logata"] = True
                st.session_state["is_unlocked"] = True
                st.session_state["preturi_deblocate"] = True
                st.session_state["logout_explicit"] = False
                st.session_state["_checked_local_storage_once"] = False

                if tine_minte:
                    token_nou = _genereaza_token_sesiune(zile_valabilitate=SESSION_TTL_DAYS)
                    st.session_state["_pending_save_token"] = token_nou
                    try:
                        st.query_params["s"] = token_nou
                    except Exception:
                        pass
                else:
                    st.session_state["_pending_clear_local_storage"] = True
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


def render_import_date_masini():
    from config import db_cursor
    from services.import_masini_service import MODURI_CONFLICT_MASINA, importa_date_masina

    st.subheader("📥 SistemAdmin — Import Date Mașini")
    st.caption(
        "Importă utilaje, parametri tehnici, subansambluri, piese și parametri preventivi din JSON, "
        "fără a suprascrie mașini asemănătoare."
    )

    with db_cursor() as c:
        c.execute("SELECT id, nume_firma FROM firme ORDER BY nume_firma ASC, id ASC")
        firme_rows = [dict(r) for r in (c.fetchall() or [])]

    if not firme_rows:
        st.warning("⚠️ Nu există nicio firmă în baza de date (`firme`).")
        return

    opt_firme = {f"{r['nume_firma']} (ID {r['id']})": int(r["id"]) for r in firme_rows}
    col_f, col_m = st.columns([2.0, 1.4])
    with col_f:
        firma_sel = st.selectbox("Firmă țintă", options=list(opt_firme.keys()), key="sysadm_import_firma")
        firma_id = opt_firme[firma_sel]
    with col_m:
        mod_conflict = st.selectbox(
            "La mașină existentă",
            options=list(MODURI_CONFLICT_MASINA),
            index=0,
            key="sysadm_import_mod_conflict",
            help="'sar' = nu suprascrie; 'eroare' = oprește; 'actualizeaza' = actualizează parametrii și adaugă lipsurile; 'nou' = inserează separat.",
        )

    uploaded_json = st.file_uploader("Încarcă fișier JSON (.json)", type=["json"], key="sysadm_import_file")
    if uploaded_json is not None:
        try:
            st.session_state["sysadm_import_json_txt"] = uploaded_json.getvalue().decode("utf-8")
        except Exception as exc:
            st.error(f"⚠️ Nu s-a putut citi fișierul: {exc}")

    if "sysadm_import_json_txt" not in st.session_state:
        st.session_state["sysadm_import_json_txt"] = json.dumps(
            {
                "masina": {
                    "denumire": "Presă hidraulică Bussmann HP M 100 / HPM 100 (100 tf)",
                    "tip_masina": "W. Bussmann KG. München — HP M 100 / HPM 100",
                    "serie": "Fabr. 0291 (1955)",
                    "parametri_tehnici": {"Forță maximă presare": "100 t", "Cursă berbec": "400 mm"},
                },
                "structura": [],
            },
            ensure_ascii=False,
            indent=2,
        )

    json_txt = st.text_area(
        "Conținut JSON",
        value=st.session_state["sysadm_import_json_txt"],
        height=260,
        key="sysadm_import_editor",
    )

    if st.button("🚀 Importă Mașina", type="primary", key="sysadm_btn_import_masina"):
        try:
            payload = json.loads(json_txt)
            rez = importa_date_masina(firma_id=firma_id, data=payload, mod_conflict_override=mod_conflict)
            if rez["actiune"] == "sarit":
                st.info(
                    f"ℹ️ Nu s-a suprascris nimic: există deja mașina **ID {rez['masina_id']}** "
                    f"({rez['denumire_masina']} | serie: `{rez['serie']}`)."
                )
            else:
                st.success(
                    f"✅ Import ({rez['actiune']}): **{rez['denumire_masina']}** (ID **{rez['masina_id']}**)."
                )
        except Exception as exc:
            st.error(f"⚠️ Eroare la import: {exc}")


MENIU_STRUCTURA = {
    "📈 0. DashBoard": {
        "✅ De făcut & Teren": ("pages.de_facut", "render_de_facut"),
        "📊 Indicatori & Analiză": ("pages.dashboard", "render_dashboard"),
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
        "🧾 Audit Mașină": ("pages.audit_masina", "render_audit_masina"),
        "📋 Istoric": ("pages.istoric", "render_istoric"),
        "🔮 Predicții": ("pages.predictii", "render_predictii"),
    },
    "💼 3. Oferte & Comercial": {
        "💼 Oferte de preț": ("pages.oferte", "render_oferte"),
        "📜 Istoric Oferte & Comenzi": ("pages.istoric_oferte_comenzi", "render_istoric_oferte_comenzi"),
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
        "📥 Import date mașini": ("__local__", "render_import_date_masini"),
    },
}

CATEGORII_LISTA = list(MENIU_STRUCTURA.keys())

if not _asigura_autentificare_sesiune():
    st.stop()

c_title, c_logout = st.columns([5.2, 0.8], vertical_alignment="center")
with c_title:
    st.title("🛠️ NexInd CMMS")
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
        handler = globals().get(func_name)
        if not callable(handler):
            raise AttributeError(f"Funcția locală '{func_name}' nu există în app.py.")
        handler()
    else:
        handler = _incarca_handler_pagina(mod_path, func_name)
        handler()
except Exception as exc:
    st.error(f"❌ Eroare la încărcarea modulului **{submeniu_sel}**: `{exc}`")
    with st.expander("Detalii tehnice (Traceback)"):
        st.code(traceback.format_exc(), language="python")