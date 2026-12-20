# -----------------------------------------
# ---- app.py (Meniu Mobil/Tabletă + Curs BNR post-login)
# -----------------------------------------

import base64
import hashlib
import hmac
import importlib
import json
import os
import traceback

from dotenv import load_dotenv
from PIL import Image
import streamlit as st
import streamlit.components.v1 as components

from services.curs_bnr import verifica_si_cere_curs_bnr_post_login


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
    :root {
        --nexind-font: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    html, body, [class*="css"], .stMarkdown, .stTextInput input,
    .stSelectbox div, .stTextArea textarea, [data-testid="stHeader"] {
        font-family: var(--nexind-font) !important;
        font-size: 1.05rem !important;
        line-height: 1.45 !important;
    }
    h1, [data-testid="stHeading"] h1 {
        font-size: 2.25rem !important;
    }
    h2, h3, [data-testid="stSubheader"] {
        font-size: 1.5rem !important;
    }
    [data-testid="stSidebar"],
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="collapsedControl"] {
        display: none !important;
    }
    /* Ascunde checkbox-ul "Timpi" dacă este randat din sub-module */
    [data-testid="stCheckbox"]:has(label:has-text("Timpi")) {
        display: none !important;
    }
    /* Golden rules: ierarhie clară, suprafețe curate, aliniere compactă */
    .nexind-nav-label {
        font-size: 0.9rem !important;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        opacity: 0.78;
        margin: 10px 0 6px 0;
    }
    .nexind-context-wrap {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 12px;
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-radius: 10px;
        background: rgba(15, 23, 42, 0.35);
    }
    .nexind-context-caption {
        font-size: 1.02rem !important;
        font-weight: 600;
        opacity: 0.9;
        white-space: nowrap;
    }
    div[data-testid="stPills"] > div {
        flex-wrap: nowrap !important;
        overflow-x: auto !important;
        padding-bottom: 4px;
        gap: 6px;
        -webkit-overflow-scrolling: touch;
    }
    div[data-testid="stPills"] button {
        white-space: nowrap !important;
        flex: 0 0 auto !important;
        font-size: 1rem !important;
        font-weight: 500 !important;
        border-radius: 8px !important;
    }
    .stButton > button,
    [data-testid="stPopover"] > button {
        border-radius: 8px !important;
        font-size: 1rem !important;
        font-weight: 500 !important;
        white-space: nowrap !important;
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
# PERSISTENȚĂ SESIUNE (PAROLĂ ACCES PROGRAM DIN DB)
# ---------------------------------------------------------

def _obtine_parola_acces_program() -> str:
    try:
        from repositories.setari_repository import SetariRepository
        setari = SetariRepository.get_setari() or {}
        return str(setari.get("parola_acces_program") or "").strip()
    except Exception:
        return str(os.getenv("DASHBOARD_PASS") or "").strip()


def _obtine_parola_blocare_sistem() -> str:
    try:
        from repositories.setari_repository import SetariRepository
        setari = SetariRepository.get_setari() or {}
        return str(
            setari.get("parola_blocare_sistem")
            or setari.get("pass")
            or ""
        ).strip()
    except Exception:
        return ""


def _obtine_cheie_sesiune() -> bytes:
    secret = str(os.getenv("SESSION_SECRET_KEY") or "").strip()
    if not secret:
        parola = _obtine_parola_acces_program()
        secret = f"nexind-cmms-session-{parola or 'default'}"
    return secret.encode("utf-8")


def _genereaza_token_sesiune(zile_valabilitate: int = SESSION_TTL_DAYS) -> str:
    payload = {
        "exp": int(os.environ.get("NEXIND_NOW_OVERRIDE", 0)) or int(__import__("time").time()) + int(zile_valabilitate * 86400),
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
        return int(payload.get("exp") or 0) > int(__import__("time").time())
    except Exception:
        return False


def _sincronizeaza_local_storage(token_de_salvat: str | None = None, sterge: bool = False) -> None:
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


def _asigura_autentificare_sesiune() -> bool:
    if st.session_state.pop("_pending_clear_local_storage", False):
        _sincronizeaza_local_storage(sterge=True)

    pending_token = st.session_state.pop("_pending_save_token", None)
    if pending_token:
        _sincronizeaza_local_storage(token_de_salvat=pending_token)

    if st.session_state.get("sesiune_logata", False):
        return True

    parola_acces = _obtine_parola_acces_program()
    if not parola_acces:
        st.session_state["sesiune_logata"] = True
        return True

    if not st.session_state.get("logout_explicit", False):
        token_url = st.query_params.get("s")
        if _valideaza_token_sesiune(token_url):
            st.session_state["sesiune_logata"] = True
            st.session_state["_pending_save_token"] = token_url
            return True

        if token_url:
            try:
                del st.query_params["s"]
            except Exception:
                pass
            _sincronizeaza_local_storage(sterge=True)
        elif not st.session_state.get("_checked_local_storage_once", False):
            st.session_state["_checked_local_storage_once"] = True
            _sincronizeaza_local_storage()

    st.title("🛠️ NexInd CMMS")
    st.caption(
        f"Autentificare acces program ({SESSION_TTL_DAYS} zile). "
        "Rămâi conectat până la **Log off**."
    )

    with st.form("form_login_sesiune_unica", clear_on_submit=True):
        parola_introdusa = st.text_input("Parolă acces program", type="password")
        tine_minte = st.checkbox(f"Ține-mă conectat pe acest dispozitiv ({SESSION_TTL_DAYS} zile)", value=True)
        submit_login = st.form_submit_button("🔓 Intră în aplicație", type="primary")
        if submit_login:
            if parola_introdusa == parola_acces:
                st.session_state["sesiune_logata"] = True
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
    st.subheader("🔐 SistemAdmin — Blocare / Deblocare Sistem")
    parola_blocare = _obtine_parola_blocare_sistem()

    if not parola_blocare:
        st.warning(
            "⚠️ Nu există nicio parolă de blocare/deblocare configurată în baza de date (`parola_blocare_sistem`). "
            "Poți seta una în **SistemAdmin → Setări**."
        )

    if st.session_state.get("is_unlocked", False):
        st.success("🔓 **Sistem deblocat** — Ai acces la elementele protejate pe această sesiune.")
        st.button(
            "🔒 Blochează elementele protejate",
            type="primary",
            on_click=_blocheaza_sesiune,
        )
    else:
        st.info("🔒 **Elemente protejate blocate** — Introdu parola de blocare/deblocare pentru a debloca.")
        with st.form("form_deblocare_admin", clear_on_submit=True):
            parola_introdusa = st.text_input("Parolă blocare / deblocare sistem", type="password")
            submit_unlock = st.form_submit_button("🔓 Deblochează", type="primary")
            if submit_unlock:
                if not parola_blocare:
                    st.error("Nu este definită o parolă de blocare/deblocare în Setări.")
                elif parola_introdusa == parola_blocare:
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
        )

    uploaded_json = st.file_uploader("Încarcă fișier JSON (.json)", type=["json"], key="sysadm_import_file")
    if uploaded_json is not None:
        try:
            st.session_state["sysadm_import_json_txt"] = uploaded_json.getvalue().decode("utf-8")
        except Exception as exc:
            st.error(f"⚠️ Nu s-a putut citi fișierul: {exc}")

    if "sysadm_import_json_txt" not in st.session_state:
        st.session_state["sysadm_import_json_txt"] = json.dumps(
            {"masina": {"denumire": "", "tip_masina": "", "serie": "", "parametri_tehnici": {}}, "structura": []},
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


# ---------------------------------------------------------
# BARA DE CONTEXT: BUTOANE DINAMICE FIRMĂ & UTILAJ (FĂRĂ "SCHIMBĂ CONTEXT")
# ---------------------------------------------------------

@st.cache_data(ttl=120)
def _incarca_firme_context_db() -> list[dict]:
    from config import db_cursor
    with db_cursor() as cur:
        cur.execute("SELECT id, nume_firma FROM firme ORDER BY nume_firma ASC, id ASC")
        rows = cur.fetchall() or []
    return [dict(r) if not isinstance(r, dict) else r for r in rows]


@st.cache_data(ttl=120)
def _incarca_utilaje_context_db(firma_id: int | None) -> list[dict]:
    from config import db_cursor
    with db_cursor() as cur:
        if firma_id is not None:
            cur.execute(
                """
                SELECT id, denumire, firma_id
                FROM masini
                WHERE firma_id = %s
                ORDER BY denumire ASC, id ASC
                """,
                (int(firma_id),),
            )
        else:
            cur.execute("SELECT id, denumire, firma_id FROM masini ORDER BY denumire ASC, id ASC")
        rows = cur.fetchall() or []
    return [dict(r) if not isinstance(r, dict) else r for r in rows]


def _render_bara_context_dinamica() -> None:
    firme = _incarca_firme_context_db()
    firma_id_ctx = st.session_state.get("ctx_firma_id")
    utilaj_id_ctx = st.session_state.get("ctx_utilaj_id")

    firma_map = {int(f["id"]): str(f["nume_firma"]) for f in firme}
    if firma_id_ctx is not None and int(firma_id_ctx) not in firma_map:
        firma_id_ctx = None
        st.session_state["ctx_firma_id"] = None

    utilaje = _incarca_utilaje_context_db(int(firma_id_ctx) if firma_id_ctx is not None else None)
    utilaj_map = {int(m["id"]): str(m["denumire"]) for m in utilaje}
    if utilaj_id_ctx is not None and int(utilaj_id_ctx) not in utilaj_map:
        utilaj_id_ctx = None
        st.session_state["ctx_utilaj_id"] = None

    lbl_firma = f"🏢 {firma_map[int(firma_id_ctx)]}" if firma_id_ctx is not None else "🏢 Toate firmele"
    lbl_utilaj = f"⚙️ {utilaj_map[int(utilaj_id_ctx)]}" if utilaj_id_ctx is not None else "⚙️ Toate utilajele"

    st.markdown('<div class="nexind-context-wrap">', unsafe_allow_html=True)
    c_lbl, c_f, c_dot, c_u = st.columns([1.2, 2.2, 0.15, 2.4], vertical_alignment="center")
    c_lbl.markdown('<span class="nexind-context-caption">Context activ:</span>', unsafe_allow_html=True)

    with c_f:
        if hasattr(st, "popover"):
            with st.popover(lbl_firma, use_container_width=True):
                opt_f = [None] + [int(f["id"]) for f in firme]
                sel_f = st.radio(
                    "Firmă",
                    options=opt_f,
                    index=opt_f.index(int(firma_id_ctx)) if firma_id_ctx is not None and int(firma_id_ctx) in opt_f else 0,
                    format_func=lambda fid: "Toate firmele" if fid is None else firma_map.get(fid, f"#{fid}"),
                    key="ctx_radio_firma",
                )
                if sel_f != firma_id_ctx:
                    st.session_state["ctx_firma_id"] = sel_f
                    st.session_state["ctx_utilaj_id"] = None
                    st.rerun()
        else:
            opt_f = [None] + [int(f["id"]) for f in firme]
            sel_f = st.selectbox(
                lbl_firma,
                options=opt_f,
                index=opt_f.index(int(firma_id_ctx)) if firma_id_ctx is not None and int(firma_id_ctx) in opt_f else 0,
                format_func=lambda fid: "Toate firmele" if fid is None else firma_map.get(fid, f"#{fid}"),
                key="ctx_sel_firma_fallback",
                label_visibility="collapsed",
            )
            if sel_f != firma_id_ctx:
                st.session_state["ctx_firma_id"] = sel_f
                st.session_state["ctx_utilaj_id"] = None
                st.rerun()

    c_dot.markdown("•")

    with c_u:
        if hasattr(st, "popover"):
            with st.popover(lbl_utilaj, use_container_width=True):
                opt_u = [None] + [int(m["id"]) for m in utilaje]
                sel_u = st.radio(
                    "Utilaj",
                    options=opt_u,
                    index=opt_u.index(int(utilaj_id_ctx)) if utilaj_id_ctx is not None and int(utilaj_id_ctx) in opt_u else 0,
                    format_func=lambda mid: "Toate utilajele" if mid is None else utilaj_map.get(mid, f"#{mid}"),
                    key="ctx_radio_utilaj",
                )
                if sel_u != utilaj_id_ctx:
                    st.session_state["ctx_utilaj_id"] = sel_u
                    st.rerun()
        else:
            opt_u = [None] + [int(m["id"]) for m in utilaje]
            sel_u = st.selectbox(
                lbl_utilaj,
                options=opt_u,
                index=opt_u.index(int(utilaj_id_ctx)) if utilaj_id_ctx is not None and int(utilaj_id_ctx) in opt_u else 0,
                format_func=lambda mid: "Toate utilajele" if mid is None else utilaj_map.get(mid, f"#{mid}"),
                key="ctx_sel_utilaj_fallback",
                label_visibility="collapsed",
            )
            if sel_u != utilaj_id_ctx:
                st.session_state["ctx_utilaj_id"] = sel_u
                st.rerun()

    st.markdown("</div>", unsafe_allow_html=True)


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
        "🧮 Simulator Prețuri Vânzare": ("pages.simulator_preturi", "render_simulator_preturi"),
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

verifica_si_cere_curs_bnr_post_login()

c_title, c_logout = st.columns([5.2, 0.8], vertical_alignment="center")
with c_title:
    st.title("🛠️ NexInd CMMS")
with c_logout:
    st.button("🚪 Log off", use_container_width=True, key="btn_app_log_off", on_click=_log_off)

_render_bara_context_dinamica()

st.markdown("---")

if st.session_state.get("nav_categorie_principala") not in CATEGORII_LISTA:
    st.session_state["nav_categorie_principala"] = CATEGORII_LISTA[0]

st.markdown('<div class="nexind-nav-label">Meniu Principal</div>', unsafe_allow_html=True)
if hasattr(st, "pills"):
    categorie_sel = st.pills(
        "Meniu Principal",
        options=CATEGORII_LISTA,
        selection_mode="single",
        key="nav_categorie_principala",
        label_visibility="collapsed",
    ) or CATEGORII_LISTA[0]
else:
    cols_cat = st.columns(len(CATEGORII_LISTA))
    for idx, cat in enumerate(CATEGORII_LISTA):
        activ = st.session_state["nav_categorie_principala"] == cat
        if cols_cat[idx].button(
            cat,
            key=f"btn_cat_{idx}",
            type="primary" if activ else "secondary",
            use_container_width=True,
        ):
            st.session_state["nav_categorie_principala"] = cat
            st.rerun()
    categorie_sel = st.session_state["nav_categorie_principala"]

submeniuri = MENIU_STRUCTURA[categorie_sel]
submeniuri_lista = list(submeniuri.keys())
if st.session_state.get("nav_submeniu_activ") not in submeniuri_lista:
    st.session_state["nav_submeniu_activ"] = submeniuri_lista[0]

st.markdown('<div class="nexind-nav-label">Sub-modul</div>', unsafe_allow_html=True)
if hasattr(st, "pills"):
    submeniu_sel = st.pills(
        "Sub-modul",
        options=submeniuri_lista,
        selection_mode="single",
        key="nav_submeniu_activ",
        label_visibility="collapsed",
    ) or submeniuri_lista[0]
else:
    submeniu_sel = st.selectbox(
        "Sub-modul",
        options=submeniuri_lista,
        key="nav_submeniu_activ",
        label_visibility="collapsed",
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
    st.error(f"❌ Eroare la încărcarea modulului **{submeniu_sel}**: {exc}")
    with st.expander("Detalii tehnice (traceback)", expanded=False):
        st.code(traceback.format_exc())