# ----------------------------------
# --- pages/fise_mentenanta.py -----
# ----------------------------------

import json
import re
from collections import defaultdict
from pathlib import Path
import pandas as pd
import streamlit as st
from config import db_cursor
from repositories.masini_repository import MasiniRepository
from repositories.piese_repository import PieseRepository

OPT_SISTEM_NOU = "➕ Alt sistem (introdu manual)..."
OPT_FRECVENTA_NOUA = "➕ Altă frecvență (introdu manual)..."
OPT_STATUS_NOU = "➕ Alt status (introdu manual)..."
OPT_UM_NOUA = "➕ Altă UM..."


def construieste_nume_fisa_masina(denumire_masina: str, tip_masina: str, frecventa: str) -> str:
    parti = [
        str(denumire_masina or "").strip(),
        str(tip_masina or "").strip(),
        str(frecventa or "").strip(),
    ]
    valide = [p for p in parti if p]
    return " - ".join(valide) if valide else "Fișă Mentenanță"


@st.cache_resource
def _asigura_tabele_fise_si_catalog() -> bool:
    """Rulează DDL-ul o singură dată pe durata de viață a procesului serverului."""
    with db_cursor() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS fise_mentenanta_tip_masina (
                id SERIAL PRIMARY KEY,
                denumire_masina VARCHAR(255) NOT NULL DEFAULT '',
                tip_masina VARCHAR(255) NOT NULL DEFAULT '',
                frecventa VARCHAR(50) NOT NULL DEFAULT '',
                nume_fisa VARCHAR(255) NOT NULL DEFAULT '',
                pasi_json TEXT NOT NULL DEFAULT '[]',
                actualizat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_fisa_tip_masina_frecventa
            ON fise_mentenanta_tip_masina (
                LOWER(TRIM(denumire_masina)),
                LOWER(TRIM(tip_masina)),
                LOWER(TRIM(frecventa))
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS catalog_operatiuni_mentenanta (
                id SERIAL PRIMARY KEY,
                sistem VARCHAR(120) NOT NULL DEFAULT '',
                operatiune TEXT NOT NULL,
                parametru VARCHAR(255) NOT NULL DEFAULT '',
                valoare VARCHAR(120) NOT NULL DEFAULT '',
                um VARCHAR(50) NOT NULL DEFAULT '',
                parametri_json TEXT NOT NULL DEFAULT '[]',
                piese_json TEXT NOT NULL DEFAULT '[]',
                consumabile_json TEXT NOT NULL DEFAULT '[]',
                documentatii_json TEXT NOT NULL DEFAULT '[]',
                frecventa_implicita VARCHAR(50) NOT NULL DEFAULT '',
                status VARCHAR(30) NOT NULL DEFAULT '',
                creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS parametri_json TEXT NOT NULL DEFAULT '[]'")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS piese_json TEXT NOT NULL DEFAULT '[]'")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS consumabile_json TEXT NOT NULL DEFAULT '[]'")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS documentatii_json TEXT NOT NULL DEFAULT '[]'")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS frecventa_implicita VARCHAR(50) NOT NULL DEFAULT ''")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ADD COLUMN IF NOT EXISTS status VARCHAR(30) NOT NULL DEFAULT ''")
        c.execute("ALTER TABLE catalog_operatiuni_mentenanta ENABLE ROW LEVEL SECURITY;")
        c.execute("ALTER TABLE fise_mentenanta_tip_masina ENABLE ROW LEVEL SECURITY;")
    return True


def _parse_json_list(val) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _extinde_unic(dest: list[str], seen: set[str], valori):
    for v in valori or []:
        s = str(v or "").strip()
        if s and s.lower() not in seen:
            dest.append(s)
            seen.add(s.lower())


@st.cache_data(ttl=180)
def _incarca_masini_catalog() -> list[dict]:
    masini = MasiniRepository.get_all() or []
    vazute = set()
    rez = []
    for m in masini:
        den = str(m.get("denumire") or "").strip()
        tip = str(m.get("tip_masina") or "").strip()
        if not den and not tip:
            continue
        cheie = (den.lower(), tip.lower())
        if cheie not in vazute:
            vazute.add(cheie)
            rez.append({
                "id": m.get("id"),
                "denumire_masina": den,
                "tip_masina": tip,
                "tip_intretinere": str(m.get("tip_intretinere") or "").strip(),
            })
    rez.sort(key=lambda x: (x["denumire_masina"].lower(), x["tip_masina"].lower()))
    return rez


@st.cache_data(ttl=180)
def _incarca_sisteme_din_db() -> list[str]:
    _asigura_tabele_fise_si_catalog()
    valori: list[str] = []
    seen: set[str] = set()
    with db_cursor() as c:
        c.execute("""
            SELECT DISTINCT TRIM(sistem) AS val
            FROM catalog_operatiuni_mentenanta
            WHERE COALESCE(TRIM(sistem), '') <> ''
        """)
        _extinde_unic(valori, seen, [r["val"] if isinstance(r, dict) else r[0] for r in (c.fetchall() or [])])

        try:
            c.execute("""
                SELECT DISTINCT TRIM(denumire) AS val
                FROM masini_subansambluri
                WHERE COALESCE(TRIM(denumire), '') <> ''
            """)
            _extinde_unic(valori, seen, [r["val"] if isinstance(r, dict) else r[0] for r in (c.fetchall() or [])])
        except Exception:
            pass
    valori.sort(key=str.lower)
    return valori


def _colecteaza_sisteme_disponibile(
    catalog_db: list[dict] | None = None,
    fise_db: list[dict] | None = None,
    pasi: list[dict] | None = None,
) -> list[str]:
    sisteme: list[str] = []
    seen: set[str] = set()
    _extinde_unic(sisteme, seen, _incarca_sisteme_din_db())
    for src in (catalog_db or []):
        if isinstance(src, dict):
            _extinde_unic(sisteme, seen, [src.get("sistem") or src.get("Sistem")])
    for fisa in (fise_db or []):
        if isinstance(fisa, dict):
            for p in (fisa.get("pasi") or []):
                if isinstance(p, dict):
                    _extinde_unic(sisteme, seen, [p.get("Sistem") or p.get("sistem")])
    for p in (pasi or []):
        if isinstance(p, dict):
            _extinde_unic(sisteme, seen, [p.get("Sistem") or p.get("sistem")])
    sisteme.sort(key=str.lower)
    return sisteme


def _colecteaza_frecvente_disponibile(
    fise_db: list[dict] | None = None,
    catalog_db: list[dict] | None = None,
) -> list[str]:
    frecvente: list[str] = []
    seen: set[str] = set()
    for m in _incarca_masini_catalog():
        _extinde_unic(frecvente, seen, [m.get("tip_intretinere")])
    for f in (fise_db or []):
        if isinstance(f, dict):
            _extinde_unic(frecvente, seen, [f.get("frecventa")])
    for it in (catalog_db or []):
        if isinstance(it, dict):
            _extinde_unic(frecvente, seen, [it.get("frecventa_implicita")])
    frecvente.sort(key=str.lower)
    return frecvente


def _colecteaza_statusuri_disponibile(catalog_db: list[dict] | None = None) -> list[str]:
    statusuri: list[str] = []
    seen: set[str] = set()
    for it in (catalog_db or []):
        if isinstance(it, dict):
            _extinde_unic(statusuri, seen, [it.get("status")])
    statusuri.sort(key=str.lower)
    return statusuri


def _colecteaza_um_disponibile(catalog_db: list[dict] | None = None) -> list[str]:
    unitati: list[str] = []
    seen: set[str] = set()
    for it in (catalog_db or []):
        if not isinstance(it, dict):
            continue
        _extinde_unic(unitati, seen, [it.get("um")])
        for prm in _parse_json_list(it.get("parametri")):
            if isinstance(prm, dict):
                _extinde_unic(unitati, seen, [prm.get("um")])
        for p in _parse_json_list(it.get("piese")):
            if isinstance(p, dict):
                _extinde_unic(unitati, seen, [p.get("um")])
        for cm in _parse_json_list(it.get("consumabile")):
            if isinstance(cm, dict):
                _extinde_unic(unitati, seen, [cm.get("um")])
    unitati.sort(key=str.lower)
    return unitati

def _selector_optiune_sau_manual(
    label: str,
    optiuni_db: list[str],
    default_val: str = "",
    opt_nou: str = OPT_SISTEM_NOU,
    label_nou: str = "Valoare nouă *",
    key_prefix: str = "sel_opt",
    obligatoriu: bool = False,
) -> str:
    optiuni = list(optiuni_db)
    val_def = str(default_val or "").strip()
    if val_def and val_def not in optiuni:
        optiuni.append(val_def)
    if not obligatoriu and "" not in optiuni:
        optiuni = [""] + optiuni
    optiuni.append(opt_nou)

    idx_def = optiuni.index(val_def) if val_def in optiuni else 0
    sel = st.selectbox(label, options=optiuni, index=idx_def, key=f"{key_prefix}_sel")
    if sel == opt_nou:
        return st.text_input(label_nou, key=f"{key_prefix}_new").strip()
    return str(sel or "").strip()


def _selector_sistem(label: str, sisteme_disponibile: list[str], default_sistem: str, key_prefix: str) -> str:
    return _selector_optiune_sau_manual(
        label=label,
        optiuni_db=sisteme_disponibile,
        default_val=default_sistem,
        opt_nou=OPT_SISTEM_NOU,
        label_nou="Denumire sistem nou *",
        key_prefix=key_prefix,
        obligatoriu=True,
    )

def construieste_lista_parametri(
    parametri_init: list[dict] | None = None,
    parametru_singur: str = "",
    valoare_singura: str = "",
    um_singura: str = "",
) -> list[dict]:
    lista = [dict(x) for x in _parse_json_list(parametri_init) if isinstance(x, dict)]
    prm_s = str(parametru_singur or "").strip()
    val_s = str(valoare_singura or "").strip()
    um_s = str(um_singura or "").strip()
    if not lista and any([prm_s, val_s, um_s]):
        lista.append({"parametru": prm_s, "valoare": val_s, "um": um_s})
    return lista


def formateaza_parametri_text(
    parametri: list[dict] | None,
    fallback_prm: str = "",
    fallback_val: str = "",
    fallback_um: str = "",
) -> str:
    linii = []
    for prm in _parse_json_list(parametri):
        if not isinstance(prm, dict):
            continue
        den = str(prm.get("parametru") or prm.get("denumire") or "").strip()
        val = str(prm.get("valoare") or "").strip()
        um = str(prm.get("um") or "").strip()
        if not any([den, val, um]):
            continue
        val_um = f"{val} {um}".strip() if (val or um) else ""
        if den and val_um:
            linii.append(f"{den}: {val_um}")
        elif den:
            linii.append(den)
        else:
            linii.append(val_um)
    if linii:
        return "; ".join(linii)
    f_prm = str(fallback_prm or "").strip()
    f_val = str(fallback_val or "").strip()
    f_um = str(fallback_um or "").strip()
    val_um_f = f"{f_val} {f_um}".strip() if (f_val or f_um) else ""
    if f_prm and val_um_f:
        return f"{f_prm}: {val_um_f}"
    return f_prm or val_um_f


def rezuma_parametri_coloane(
    parametri: list[dict] | None,
    fallback_prm: str = "",
    fallback_val: str = "",
    fallback_um: str = "",
) -> tuple[str, str, str]:
    lista = [x for x in _parse_json_list(parametri) if isinstance(x, dict)]
    if not lista:
        return str(fallback_prm or "").strip(), str(fallback_val or "").strip(), str(fallback_um or "").strip()
    if len(lista) == 1:
        p0 = lista[0]
        return (
            str(p0.get("parametru") or p0.get("denumire") or "").strip(),
            str(p0.get("valoare") or "").strip(),
            str(p0.get("um") or "").strip(),
        )
    den_toate = [
        str(p.get("parametru") or p.get("denumire") or "").strip()
        for p in lista
        if str(p.get("parametru") or p.get("denumire") or "").strip()
    ]
    val_toate = [str(p.get("valoare") or "").strip() for p in lista if str(p.get("valoare") or "").strip()]
    um_toate = []
    for p in lista:
        u = str(p.get("um") or "").strip()
        if u and u not in um_toate:
            um_toate.append(u)
    return "; ".join(den_toate), "; ".join(val_toate), ", ".join(um_toate)


def formateaza_piese_text(piese: list[dict]) -> str:
    linii = []
    for p in _parse_json_list(piese):
        if not isinstance(p, dict):
            continue
        den = str(p.get("piesa") or "").strip()
        if not den:
            continue
        cant = str(p.get("cantitate") or "").strip()
        um = str(p.get("um") or "").strip()
        loc = str(p.get("loc_utilizare") or "").strip()
        bucata = f"{den} - {cant} {um}".strip() if (cant or um) else den
        if loc:
            bucata += f" ({loc})"
        linii.append(bucata)
    return "; ".join(linii)


def formateaza_consumabile_text(consumabile: list[dict]) -> str:
    linii = []
    for cm in _parse_json_list(consumabile):
        if not isinstance(cm, dict):
            continue
        den = str(cm.get("material") or "").strip()
        if not den:
            continue
        cant = str(cm.get("cantitate") or "").strip()
        um = str(cm.get("um") or "").strip()
        loc = str(cm.get("loc_utilizare") or "").strip()
        cant_txt = f"{cant} {um}".strip() if (cant or um) else ""
        bucata = f"{den} - {cant_txt}" if cant_txt else den
        if loc:
            bucata += f" [{loc}]"
        linii.append(bucata)
    return "; ".join(linii)


def formateaza_documentatii_text(documentatii: list[dict]) -> str:
    linii = []
    for idx, d in enumerate(_parse_json_list(documentatii), start=1):
        if isinstance(d, dict):
            titlu = str(d.get("titlu") or f"Doc {idx}").strip()
            url = str(d.get("url") or "").strip()
            if url:
                linii.append(f"{titlu}: {url}")
        elif isinstance(d, str) and d.strip():
            linii.append(d.strip())
    return " | ".join(linii)


@st.cache_data(ttl=120)
def incarca_catalog_operatiuni_db() -> list[dict]:
    _asigura_tabele_fise_si_catalog()
    with db_cursor() as c:
        c.execute("""
            SELECT id, sistem, operatiune, parametru, valoare, um,
                   parametri_json, piese_json, consumabile_json, documentatii_json,
                   COALESCE(frecventa_implicita, '') AS frecventa_implicita,
                   COALESCE(status, '') AS status
            FROM catalog_operatiuni_mentenanta
            ORDER BY sistem ASC, id ASC
        """)
        rows = [dict(r) for r in (c.fetchall() or [])]
    for r in rows:
        r["sistem"] = str(r.get("sistem") or "").strip()
        r["parametri"] = construieste_lista_parametri(
            parametri_init=_parse_json_list(r.get("parametri_json")),
            parametru_singur=r.get("parametru") or "",
            valoare_singura=r.get("valoare") or "",
            um_singura=r.get("um") or "",
        )
        r["piese"] = _parse_json_list(r.get("piese_json"))
        r["consumabile"] = _parse_json_list(r.get("consumabile_json"))
        r["documentatii"] = _parse_json_list(r.get("documentatii_json"))
    return rows


def adauga_operatiune_in_catalog_db(
    sistem: str,
    operatiune: str,
    parametru: str = "",
    valoare: str = "",
    um: str = "",
    parametri: list[dict] | None = None,
    piese: list[dict] | None = None,
    consumabile: list[dict] | None = None,
    documentatii: list[dict] | None = None,
    frecventa_implicita: str = "",
    status: str = "",
) -> int | None:
    _asigura_tabele_fise_si_catalog()
    op_clean = str(operatiune or "").strip()
    sis_clean = str(sistem or "").strip()
    if not op_clean or not sis_clean:
        return None
    lista_prm = construieste_lista_parametri(parametri, parametru, valoare, um)
    prm_col, val_col, um_col = rezuma_parametri_coloane(lista_prm, parametru, valoare, um)
    with db_cursor() as c:
        c.execute("""
            INSERT INTO catalog_operatiuni_mentenanta
            (sistem, operatiune, parametru, valoare, um, parametri_json, piese_json,
             consumabile_json, documentatii_json, frecventa_implicita, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            sis_clean,
            op_clean,
            prm_col,
            val_col,
            um_col,
            json.dumps(lista_prm, ensure_ascii=False),
            json.dumps(piese or [], ensure_ascii=False),
            json.dumps(consumabile or [], ensure_ascii=False),
            json.dumps(documentatii or [], ensure_ascii=False),
            str(frecventa_implicita or "").strip(),
            str(status or "").strip(),
        ))
        row = c.fetchone()
    new_id = int(row["id"] if isinstance(row, dict) else row[0]) if row else None
    incarca_catalog_operatiuni_db.clear()
    _incarca_sisteme_din_db.clear()
    return new_id


def actualizeaza_operatiune_in_catalog_db(
    op_id: int,
    sistem: str,
    operatiune: str,
    parametru: str = "",
    valoare: str = "",
    um: str = "",
    parametri: list[dict] | None = None,
    piese: list[dict] | None = None,
    consumabile: list[dict] | None = None,
    documentatii: list[dict] | None = None,
    frecventa_implicita: str = "",
    status: str = "",
):
    _asigura_tabele_fise_si_catalog()
    lista_prm = construieste_lista_parametri(parametri, parametru, valoare, um)
    prm_col, val_col, um_col = rezuma_parametri_coloane(lista_prm, parametru, valoare, um)
    with db_cursor() as c:
        c.execute("""
            UPDATE catalog_operatiuni_mentenanta
            SET sistem = %s,
                operatiune = %s,
                parametru = %s,
                valoare = %s,
                um = %s,
                parametri_json = %s,
                piese_json = %s,
                consumabile_json = %s,
                documentatii_json = %s,
                frecventa_implicita = %s,
                status = %s
            WHERE id = %s
        """, (
            str(sistem or "").strip(),
            str(operatiune or "").strip(),
            prm_col,
            val_col,
            um_col,
            json.dumps(lista_prm, ensure_ascii=False),
            json.dumps(piese or [], ensure_ascii=False),
            json.dumps(consumabile or [], ensure_ascii=False),
            json.dumps(documentatii or [], ensure_ascii=False),
            str(frecventa_implicita or "").strip(),
            str(status or "").strip(),
            int(op_id),
        ))
    incarca_catalog_operatiuni_db.clear()
    _incarca_sisteme_din_db.clear()


def sterge_operatiune_din_catalog_db(op_id: int):
    _asigura_tabele_fise_si_catalog()
    with db_cursor() as c:
        c.execute("DELETE FROM catalog_operatiuni_mentenanta WHERE id = %s", (int(op_id),))
    incarca_catalog_operatiuni_db.clear()
    _incarca_sisteme_din_db.clear()


def _salveaza_fisier_doc_local(uploaded_file, prefix_key: str) -> str:
    folder = Path("uploads/documentatie_mentenanta")
    folder.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "_", prefix_key)[:40]
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(uploaded_file.name).name)
    dest = folder / f"{safe_prefix}_{safe_name}"
    dest.write_bytes(uploaded_file.getvalue())
    return str(dest)


@st.cache_data(ttl=180)
def _incarca_optiuni_piese_catalog() -> list[str]:
    piese_db = PieseRepository.get_all() or []
    return ["-- Introdu piesă manual --"] + [
        f"{p['denumire']}" + (f" ({p['cod_producator']})" if p.get("cod_producator") else "")
        for p in piese_db
    ]


def _cb_adauga_parametru(prefix_key: str):
    k_prm = f"res_prm_{prefix_key}"
    den = str(st.session_state.get(f"inp_prm_den_{prefix_key}") or "").strip()
    val = str(st.session_state.get(f"inp_prm_val_{prefix_key}") or "").strip()
    um = str(st.session_state.get(f"inp_prm_um_{prefix_key}") or "").strip()
    if not any([den, val, um]):
        st.session_state[f"msg_res_{prefix_key}"] = ("warning", "Introdu cel puțin o informație pentru parametru.")
        return
    st.session_state[k_prm].append({"parametru": den, "valoare": val, "um": um})
    st.session_state[f"inp_prm_den_{prefix_key}"] = ""
    st.session_state[f"inp_prm_val_{prefix_key}"] = ""
    st.session_state[f"inp_prm_um_{prefix_key}"] = ""


def _cb_sterge_element_resursa(state_list_key: str, idx: int):
    lista = st.session_state.get(state_list_key)
    if isinstance(lista, list) and 0 <= idx < len(lista):
        lista.pop(idx)


def _cb_selecteaza_piesa_catalog(prefix_key: str):
    sel = st.session_state.get(f"sel_p_{prefix_key}", "-- Introdu piesă manual --")
    st.session_state[f"inp_p_den_{prefix_key}"] = "" if sel == "-- Introdu piesă manual --" else sel


def _cb_adauga_piesa(prefix_key: str):
    k_piese = f"res_piese_{prefix_key}"
    den = str(st.session_state.get(f"inp_p_den_{prefix_key}") or "").strip()
    if not den:
        st.session_state[f"msg_res_{prefix_key}"] = ("warning", "Introdu sau selectează o piesă.")
        return
    cant = float(st.session_state.get(f"inp_p_cant_{prefix_key}") or 1.0)
    cant_fmt = int(cant) if cant.is_integer() else round(cant, 2)
    um = str(st.session_state.get(f"inp_p_um_{prefix_key}") or "").strip()
    loc = str(st.session_state.get(f"inp_p_loc_{prefix_key}") or "").strip()
    st.session_state[k_piese].append({"piesa": den, "cantitate": cant_fmt, "um": um, "loc_utilizare": loc})
    st.session_state[f"sel_p_{prefix_key}"] = "-- Introdu piesă manual --"
    st.session_state[f"inp_p_den_{prefix_key}"] = ""
    st.session_state[f"inp_p_loc_{prefix_key}"] = ""


def _cb_adauga_consumabil(prefix_key: str):
    k_cons = f"res_cons_{prefix_key}"
    den = str(st.session_state.get(f"inp_c_den_{prefix_key}") or "").strip()
    if not den:
        st.session_state[f"msg_res_{prefix_key}"] = ("warning", "Introdu denumirea materialului consumabil.")
        return
    cant = float(st.session_state.get(f"inp_c_cant_{prefix_key}") or 1.0)
    cant_fmt = int(cant) if cant.is_integer() else round(cant, 2)
    um = str(st.session_state.get(f"inp_c_um_{prefix_key}") or "").strip()
    loc = str(st.session_state.get(f"inp_c_loc_{prefix_key}") or "").strip()
    st.session_state[k_cons].append({"material": den, "cantitate": cant_fmt, "um": um, "loc_utilizare": loc})
    st.session_state[f"inp_c_den_{prefix_key}"] = ""
    st.session_state[f"inp_c_loc_{prefix_key}"] = ""


def _cb_adauga_documentatie(prefix_key: str):
    k_docs = f"res_docs_{prefix_key}"
    titlu = str(st.session_state.get(f"inp_d_titlu_{prefix_key}") or "").strip()
    url = str(st.session_state.get(f"inp_d_url_{prefix_key}") or "").strip()
    doc_file = st.session_state.get(f"up_d_file_{prefix_key}")
    final_url = url
    if doc_file is not None:
        final_url = _salveaza_fisier_doc_local(doc_file, f"{prefix_key}_doc{len(st.session_state[k_docs]) + 1}")
    if not final_url:
        st.session_state[f"msg_res_{prefix_key}"] = ("warning", "Introdu un link sau încarcă un fișier de documentație.")
        return
    titlu_final = titlu or f"Doc {len(st.session_state[k_docs]) + 1}"
    st.session_state[k_docs].append({"titlu": titlu_final, "url": final_url})
    st.session_state[f"inp_d_titlu_{prefix_key}"] = ""
    st.session_state[f"inp_d_url_{prefix_key}"] = ""


def render_builder_resurse_operatiune(
    prefix_key: str,
    parametri_init: list[dict] | None = None,
    piese_init: list[dict] | None = None,
    consumabile_init: list[dict] | None = None,
    documentatii_init: list[dict] | None = None,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    k_prm = f"res_prm_{prefix_key}"
    k_piese = f"res_piese_{prefix_key}"
    k_cons = f"res_cons_{prefix_key}"
    k_docs = f"res_docs_{prefix_key}"

    if k_prm not in st.session_state:
        st.session_state[k_prm] = list(_parse_json_list(parametri_init))
    if k_piese not in st.session_state:
        st.session_state[k_piese] = list(_parse_json_list(piese_init))
    if k_cons not in st.session_state:
        st.session_state[k_cons] = list(_parse_json_list(consumabile_init))
    if k_docs not in st.session_state:
        st.session_state[k_docs] = list(_parse_json_list(documentatii_init))

    msg_res = st.session_state.pop(f"msg_res_{prefix_key}", None)
    if msg_res:
        st.warning(msg_res[1]) if msg_res[0] == "warning" else st.info(msg_res[1])

    nr_prm = len(st.session_state[k_prm])
    nr_piese = len(st.session_state[k_piese])
    nr_cons = len(st.session_state[k_cons])
    nr_docs = len(st.session_state[k_docs])
    total_res = nr_prm + nr_piese + nr_cons + nr_docs

    with st.expander(
        f"📦 Resurse operațiune ({nr_prm} param. · {nr_piese} piese · {nr_cons} cons. · {nr_docs} doc.)",
        expanded=(total_res > 0),
    ):
        t_prm, t_piese, t_cons, t_docs = st.tabs([
            f"📐 Parametri ({nr_prm})",
            f"🔩 Piese ({nr_piese})",
            f"🧴 Consumabile ({nr_cons})",
            f"🔗 Documentație ({nr_docs})",
        ])

        with t_prm:
            cprm1, cprm2, cprm3 = st.columns([2.2, 1.2, 0.9])
            with cprm1:
                st.text_input("Denumire parametru", key=f"inp_prm_den_{prefix_key}")
            with cprm2:
                st.text_input("Valoare", key=f"inp_prm_val_{prefix_key}")
            with cprm3:
                st.text_input("UM", key=f"inp_prm_um_{prefix_key}")
            st.button("➕ Adaugă parametru", key=f"btn_add_prm_{prefix_key}", on_click=_cb_adauga_parametru, args=(prefix_key,))

            for idx_pr, item_pr in enumerate(st.session_state[k_prm]):
                col_prt, col_prd = st.columns([4.5, 0.7], vertical_alignment="center")
                p_den = str(item_pr.get("parametru") or item_pr.get("denumire") or "").strip()
                p_val = str(item_pr.get("valoare") or "").strip()
                p_um = str(item_pr.get("um") or "").strip()
                val_um = f"`{p_val} {p_um}`".strip() if (p_val or p_um) else ""
                col_prt.markdown(f"- **{p_den}**: {val_um}" if (p_den and val_um) else f"- **{p_den}**" if p_den else f"- {val_um}")
                col_prd.button("🗑️", key=f"del_prm_{prefix_key}_{idx_pr}", on_click=_cb_sterge_element_resursa, args=(k_prm, idx_pr))

        with t_piese:
            opt_piese_catalog = _incarca_optiuni_piese_catalog()
            cp1, cp2 = st.columns([2, 2])
            with cp1:
                st.selectbox("Alege piesa din catalog", options=opt_piese_catalog, key=f"sel_p_{prefix_key}", on_change=_cb_selecteaza_piesa_catalog, args=(prefix_key,))
            with cp2:
                st.text_input("Denumire piesă", key=f"inp_p_den_{prefix_key}")
            cp3, cp4, cp5 = st.columns([1, 1, 2.2])
            with cp3:
                st.number_input("Cantitate", min_value=0.1, step=1.0, value=1.0, key=f"inp_p_cant_{prefix_key}")
            with cp4:
                st.text_input("UM", key=f"inp_p_um_{prefix_key}")
            with cp5:
                st.text_input("Loc montaj", key=f"inp_p_loc_{prefix_key}")
            st.button("➕ Adaugă piesă", key=f"btn_add_p_{prefix_key}", on_click=_cb_adauga_piesa, args=(prefix_key,))

            for idx_p, item_p in enumerate(st.session_state[k_piese]):
                col_pt, col_pd = st.columns([4.5, 0.7], vertical_alignment="center")
                loc_str = f" — *{item_p['loc_utilizare']}*" if item_p.get("loc_utilizare") else ""
                um_str = f" {item_p.get('um', '')}".rstrip()
                col_pt.markdown(f"- **{item_p['piesa']}** — `{item_p['cantitate']}{um_str}`{loc_str}")
                col_pd.button("🗑️", key=f"del_p_{prefix_key}_{idx_p}", on_click=_cb_sterge_element_resursa, args=(k_piese, idx_p))

        with t_cons:
            cc1, cc2, cc3, cc4 = st.columns([1.8, 0.9, 0.8, 2.2])
            with cc1:
                st.text_input("Material consumabil", key=f"inp_c_den_{prefix_key}")
            with cc2:
                st.number_input("Cantitate", min_value=0.1, step=1.0, value=1.0, key=f"inp_c_cant_{prefix_key}")
            with cc3:
                st.text_input("UM", key=f"inp_c_um_{prefix_key}")
            with cc4:
                st.text_input("Loc utilizare", key=f"inp_c_loc_{prefix_key}")
            st.button("➕ Adaugă consumabil", key=f"btn_add_c_{prefix_key}", on_click=_cb_adauga_consumabil, args=(prefix_key,))

            for idx_c, item_c in enumerate(st.session_state[k_cons]):
                col_ct, col_cd = st.columns([4.5, 0.7], vertical_alignment="center")
                loc_c = f" → **{item_c['loc_utilizare']}**" if item_c.get("loc_utilizare") else ""
                um_c = f" {item_c.get('um', '')}".rstrip()
                col_ct.markdown(f"- **{item_c['material']}** — `{item_c['cantitate']}{um_c}`{loc_c}")
                col_cd.button("🗑️", key=f"del_c_{prefix_key}_{idx_c}", on_click=_cb_sterge_element_resursa, args=(k_cons, idx_c))

        with t_docs:
            cd1, cd2, cd3 = st.columns([1.8, 2.2, 1.5])
            with cd1:
                st.text_input("Etichetă", key=f"inp_d_titlu_{prefix_key}")
            with cd2:
                st.text_input("Link documentație", key=f"inp_d_url_{prefix_key}")
            with cd3:
                st.file_uploader(
                    "Sau fișier",
                    type=["pdf", "doc", "docx", "xls", "xlsx", "png", "jpg", "jpeg"],
                    key=f"up_d_file_{prefix_key}",
                )
            st.button("➕ Adaugă documentație", key=f"btn_add_d_{prefix_key}", on_click=_cb_adauga_documentatie, args=(prefix_key,))

            for idx_d, item_d in enumerate(st.session_state[k_docs]):
                col_dt, col_dd = st.columns([4.5, 0.7], vertical_alignment="center")
                col_dt.markdown(f"- **{item_d.get('titlu', '')}**: `{item_d.get('url', '')}`")
                col_dd.button("🗑️", key=f"del_d_{prefix_key}_{idx_d}", on_click=_cb_sterge_element_resursa, args=(k_docs, idx_d))

    return (
        list(st.session_state[k_prm]),
        list(st.session_state[k_piese]),
        list(st.session_state[k_cons]),
        list(st.session_state[k_docs]),
    )


def reseteaza_builder_resurse_operatiune(prefix_key: str):
    for pfx in ("res_prm_", "res_piese_", "res_cons_", "res_docs_", "msg_res_"):
        st.session_state.pop(f"{pfx}{prefix_key}", None)


@st.cache_data(ttl=120)
def _incarca_fise_tip_db() -> list[dict]:
    _asigura_tabele_fise_si_catalog()
    with db_cursor() as c:
        c.execute("""
            SELECT id, denumire_masina, tip_masina, frecventa, nume_fisa, pasi_json, actualizat_la
            FROM fise_mentenanta_tip_masina
            ORDER BY denumire_masina ASC, tip_masina ASC, frecventa ASC
        """)
        rows = [dict(r) for r in (c.fetchall() or [])]
    for r in rows:
        pasi_raw = _parse_json_list(r.get("pasi_json"))
        r["pasi"] = pasi_raw
        if not str(r.get("nume_fisa") or "").strip():
            r["nume_fisa"] = construieste_nume_fisa_masina(
                r.get("denumire_masina") or "",
                r.get("tip_masina") or "",
                r.get("frecventa") or "",
            )
    return rows


def _normalizare_pasi_df(pasi: list[dict]) -> pd.DataFrame:
    cols = [
        "Ordine",
        "Sistem",
        "Operațiune / Verificare",
        "Denumire parametru",
        "Valoare",
        "UM",
        "Piese necesare",
        "Materiale consumabile",
        "Documentație",
    ]
    if not pasi:
        return pd.DataFrame(columns=cols)
    randuri = []
    for idx, p in enumerate(pasi, start=1):
        if isinstance(p, dict):
            prm_list = construieste_lista_parametri(
                parametri_init=p.get("parametri"),
                parametru_singur=p.get("Denumire parametru") or p.get("parametru") or "",
                valoare_singura=p.get("Valoare") or p.get("valoare") or "",
                um_singura=p.get("UM") or p.get("um") or "",
            )
            prm_col, val_col, um_col = rezuma_parametri_coloane(
                prm_list,
                p.get("Denumire parametru") or p.get("parametru") or "",
                p.get("Valoare") or p.get("valoare") or "",
                p.get("UM") or p.get("um") or "",
            )
            piese_txt = p.get("Piese necesare") or formateaza_piese_text(p.get("piese") or [])
            cons_txt = p.get("Materiale consumabile") or formateaza_consumabile_text(p.get("consumabile") or [])
            doc_txt = p.get("Documentație") or formateaza_documentatii_text(p.get("documentatii") or [])
            sis = str(p.get("Sistem") or p.get("sistem") or "").strip()
            randuri.append({
                "Ordine": int(p.get("Ordine") or p.get("ordine") or idx),
                "Sistem": sis,
                "Operațiune / Verificare": str(p.get("Operațiune / Verificare") or p.get("operatiune") or ""),
                "Denumire parametru": prm_col,
                "Valoare": val_col,
                "UM": um_col,
                "Piese necesare": str(piese_txt or ""),
                "Materiale consumabile": str(cons_txt or ""),
                "Documentație": str(doc_txt or ""),
            })
    return pd.DataFrame(randuri) if randuri else pd.DataFrame(columns=cols)


def _df_la_pasi(df: pd.DataFrame, pasi_exist: list[dict]) -> list[dict]:
    pasi = []
    for i, (_, row) in enumerate(df.iterrows(), start=1):
        sis = str(row.get("Sistem") or "").strip()
        op = str(row.get("Operațiune / Verificare") or "").strip()
        prm = str(row.get("Denumire parametru") or "").strip()
        val = str(row.get("Valoare") or "").strip()
        um = str(row.get("UM") or "").strip()
        piese_txt = str(row.get("Piese necesare") or "").strip()
        cons_txt = str(row.get("Materiale consumabile") or "").strip()
        doc_txt = str(row.get("Documentație") or "").strip()
        if not any([op, prm, val, um, piese_txt, cons_txt, doc_txt]):
            continue
        try:
            ord_val = int(row.get("Ordine") or i)
        except Exception:
            ord_val = i
        vechi = pasi_exist[i - 1] if (i - 1) < len(pasi_exist) and isinstance(pasi_exist[i - 1], dict) else {}
        prm_list = construieste_lista_parametri(vechi.get("parametri"), prm, val, um)
        pasi.append({
            "Ordine": ord_val,
            "Sistem": sis,
            "sistem": sis,
            "Operațiune / Verificare": op,
            "Denumire parametru": prm,
            "Valoare": val,
            "UM": um,
            "Piese necesare": piese_txt,
            "Materiale consumabile": cons_txt,
            "Documentație": doc_txt,
            "parametri": prm_list,
            "piese": vechi.get("piese") or [],
            "consumabile": vechi.get("consumabile") or [],
            "documentatii": vechi.get("documentatii") or [],
        })
    return pasi


def _salveaza_fisa_tip_masina(
    denumire_masina: str,
    tip_masina: str,
    frecventa: str,
    pasi: list[dict],
    nume_fisa: str = "",
):
    _asigura_tabele_fise_si_catalog()
    den_clean = str(denumire_masina or "").strip()
    tip_clean = str(tip_masina or "").strip()
    frec_clean = str(frecventa or "").strip()
    nume_clean = str(nume_fisa or "").strip() or construieste_nume_fisa_masina(den_clean, tip_clean, frec_clean)
    payload_json = json.dumps(pasi, ensure_ascii=False)

    with db_cursor() as c:
        c.execute("""
            INSERT INTO fise_mentenanta_tip_masina
            (denumire_masina, tip_masina, frecventa, nume_fisa, pasi_json, actualizat_la)
            VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (
                LOWER(TRIM(denumire_masina)),
                LOWER(TRIM(tip_masina)),
                LOWER(TRIM(frecventa))
            )
            DO UPDATE SET
                denumire_masina = EXCLUDED.denumire_masina,
                tip_masina = EXCLUDED.tip_masina,
                nume_fisa = EXCLUDED.nume_fisa,
                pasi_json = EXCLUDED.pasi_json,
                actualizat_la = CURRENT_TIMESTAMP
        """, (den_clean, tip_clean, frec_clean, nume_clean, payload_json))

    _incarca_fise_tip_db.clear()


def _sterge_fisa_tip_db(fisa_id: int):
    _asigura_tabele_fise_si_catalog()
    with db_cursor() as c:
        c.execute("DELETE FROM fise_mentenanta_tip_masina WHERE id = %s", (int(fisa_id),))
    _incarca_fise_tip_db.clear()


def _gaseste_fisa_tip(fise: list[dict], denumire_masina: str, tip_masina: str, frecventa: str):
    den_l = denumire_masina.strip().lower()
    tip_l = tip_masina.strip().lower()
    frec_l = frecventa.strip().lower()
    for f in fise:
        if (
            str(f.get("denumire_masina") or "").strip().lower() == den_l
            and str(f.get("tip_masina") or "").strip().lower() == tip_l
            and str(f.get("frecventa") or "").strip().lower() == frec_l
        ):
            return f
    return None


def _grupeaza_pasi_pe_sistem(pasi: list[dict]) -> dict[str, list[dict]]:
    grupe: dict[str, list[dict]] = defaultdict(list)
    for p in (pasi or []):
        if not isinstance(p, dict):
            continue
        sis = str(p.get("Sistem") or p.get("sistem") or "Nesetat").strip() or "Nesetat"
        grupe[sis].append(p)
    return dict(sorted(grupe.items(), key=lambda kv: kv[0].lower()))

# ==============================================================================
# TAB 1: BIBLIOTECĂ FIȘE TIP
# ==============================================================================

def _render_tab_biblioteca_fise(fise_db: list[dict], query_global: str, filtru_frec: str, frecvente_disp: list[str]):
    msg_bib = st.session_state.pop("msg_bib_fise", None)
    if msg_bib:
        st.success(msg_bib[1]) if msg_bib[0] == "success" else st.info(msg_bib[1])

    if not fise_db:
        st.info("Nu există fișe tip salvate în baza de date.")
        return

    q = query_global.strip().lower()
    fise_filtrate = []
    for f in fise_db:
        if filtru_frec != "Toate" and str(f.get("frecventa") or "") != filtru_frec:
            continue
        blob = f"{f.get('nume_fisa', '')} {f.get('denumire_masina', '')} {f.get('tip_masina', '')} {f.get('frecventa', '')}".lower()
        if q and q not in blob:
            pasi_match = any(
                q in str(p.get("Operațiune / Verificare") or "").lower()
                or q in str(p.get("Sistem") or p.get("sistem") or "").lower()
                for p in (f.get("pasi") or [])
            )
            if not pasi_match:
                continue
        fise_filtrate.append(f)

    if not fise_filtrate:
        st.warning("Nicio fișă tip nu corespunde filtrelor curente.")
        return

    arbore_masini: dict[str, list[dict]] = defaultdict(list)
    for f in fise_filtrate:
        den = str(f.get("denumire_masina") or "").strip()
        tip = str(f.get("tip_masina") or "").strip()
        cheie_masina = f"{den} | {tip}" if (den and tip) else (den or tip or "Fără denumire")
        arbore_masini[cheie_masina].append(f)

    for cheie_masina, lista_fise in sorted(arbore_masini.items(), key=lambda kv: kv[0].lower()):
        total_pasi_masina = sum(len(x.get("pasi") or []) for x in lista_fise)
        with st.expander(
            f"🏭 {cheie_masina} — {len(lista_fise)} frecvențe · {total_pasi_masina} operațiuni",
            expanded=False,
        ):
            for f in sorted(lista_fise, key=lambda x: str(x.get("frecventa") or "")):
                pasi = f.get("pasi") or []
                fisa_id = f["id"]
                with st.expander(
                    f"🕒 {f.get('frecventa') or 'Fără frecvență'} — {f.get('nume_fisa', '')} ({len(pasi)} operațiuni)",
                    expanded=False,
                ):
                    ac1, ac2, ac3 = st.columns([1.4, 1.8, 0.9])
                    with ac1:
                        if st.button("✏️ Încarcă în Builder", key=f"bib_load_{fisa_id}", use_container_width=True):
                            st.session_state["fmp_den_masina"] = f.get("denumire_masina") or ""
                            st.session_state["fmp_tip_masina"] = f.get("tip_masina") or ""
                            st.session_state["fmp_frec_def"] = f.get("frecventa") or ""
                            st.session_state["fmp_semnatura_curenta"] = None
                            st.session_state["msg_fmp_tab"] = ("info", f"Fișa **„{f.get('nume_fisa')}”** a fost încărcată.")
                            st.toast("Fișa a fost pregătită în Builder.")
                    with ac2:
                        alte_frec = [fr for fr in frecvente_disp if fr != f.get("frecventa")]
                        c_dup1, c_dup2 = st.columns([1.2, 1.0])
                        with c_dup1:
                            frec_tinta = st.text_input(
                                "Frecvență țintă",
                                value=alte_frec[0] if alte_frec else "",
                                key=f"bib_dup_fr_{fisa_id}",
                                label_visibility="collapsed",
                            ).strip()
                        with c_dup2:
                            if st.button("📋 Duplică", key=f"bib_dup_btn_{fisa_id}", use_container_width=True):
                                if not frec_tinta:
                                    st.warning("Introdu frecvența țintă.")
                                else:
                                    _salveaza_fisa_tip_masina(
                                        f.get("denumire_masina") or "",
                                        f.get("tip_masina") or "",
                                        frec_tinta,
                                        pasi,
                                    )
                                    st.session_state["msg_bib_fise"] = ("success", f"Fișa a fost duplicată pentru **{frec_tinta}**.")
                                    st.rerun()
                    with ac3:
                        if st.button("🗑️ Șterge", key=f"bib_del_{fisa_id}", use_container_width=True):
                            _sterge_fisa_tip_db(fisa_id)
                            st.session_state["msg_bib_fise"] = ("info", f"Fișa **„{f.get('nume_fisa')}”** a fost ștearsă.")
                            st.rerun()

                    if not pasi:
                        st.caption("Nu există operațiuni în această fișă.")
                    else:
                        grupe_sis = _grupeaza_pasi_pe_sistem(pasi)
                        for sis_nume, sis_pasi in grupe_sis.items():
                            with st.expander(f"⚙️ {sis_nume} ({len(sis_pasi)} operațiuni)", expanded=False):
                                df_sis = _normalizare_pasi_df(sis_pasi).drop(columns=["Sistem"], errors="ignore")
                                st.dataframe(df_sis, hide_index=True, use_container_width=True)


# ==============================================================================
# TAB 2: BUILDER FIȘĂ TIP MAȘINĂ
# ==============================================================================

def _render_tab_builder_fisa(
    catalog_db: list[dict],
    fise_db: list[dict],
    sisteme_disponibile: list[str],
    frecvente_disp: list[str],
):
    msg_fmp = st.session_state.pop("msg_fmp_tab", None)
    if msg_fmp:
        tip_msg, txt_msg = msg_fmp
        getattr(st, tip_msg, st.info)(txt_msg)

    with st.expander("🏭 Identitate Fișă Tip Mașină", expanded=False):
        catalog_masini = _incarca_masini_catalog()
        opt_preset = ["-- Introdu manual --"] + [
            f"{x['denumire_masina']} | {x['tip_masina']}" for x in catalog_masini
        ]
        st.selectbox(
            "Preset din lista de mașini",
            options=opt_preset,
            key="fmp_preset",
            on_change=_cb_schimba_preset_masina,
        )

        c1, c2, c3 = st.columns(3)
        with c1:
            den_masina = st.text_input("Denumire mașină *", key="fmp_den_masina").strip()
        with c2:
            tip_masina = st.text_input("Tip mașină *", key="fmp_tip_masina").strip()
        with c3:
            frec_sel = _selector_optiune_sau_manual(
                label="Tip mentenanță / Frecvență *",
                optiuni_db=frecvente_disp,
                default_val=st.session_state.pop("fmp_frec_def", ""),
                opt_nou=OPT_FRECVENTA_NOUA,
                label_nou="Frecvență nouă *",
                key_prefix="fmp_frec_sel",
                obligatoriu=True,
            )

        semnatura_fisa = (den_masina.lower(), tip_masina.lower(), frec_sel.lower())
        fisa_exs = _gaseste_fisa_tip(fise_db, den_masina, tip_masina, frec_sel)
        nume_auto = construieste_nume_fisa_masina(den_masina, tip_masina, frec_sel)

        if st.session_state.get("fmp_semnatura_curenta") != semnatura_fisa:
            st.session_state["fmp_semnatura_curenta"] = semnatura_fisa
            st.session_state["fmp_pasi_activ"] = list(fisa_exs["pasi"]) if fisa_exs else []
            st.session_state["fmp_nume_fisa_activ"] = (fisa_exs.get("nume_fisa") if fisa_exs else "") or nume_auto

        nume_fisa_input = st.text_input("Denumire fișă tip", key="fmp_nume_fisa_activ").strip() or nume_auto

    b_key = "fmp_res_activ"
    with st.expander("🧩 Adaugă operațiune în fișa tip (din Catalog / Manual)", expanded=False):
        opt_op_cat = {"-- Introdu manual / copy-paste --": None}
        for it in catalog_db:
            opt_op_cat[f"[{it['sistem'] or 'Nesetat'}] {it['operatiune']}"] = it

        sel_op_lbl = st.selectbox(
            "Alege operațiunea din Catalogul DB",
            options=list(opt_op_cat.keys()),
            key=f"fmp_sel_op_{b_key}",
            on_change=_cb_schimba_operatiune_catalog_fisa,
            args=(opt_op_cat, b_key),
        )
        it_cat = opt_op_cat[sel_op_lbl]

        sistem_def = (it_cat.get("sistem") if it_cat else "") or (sisteme_disponibile[0] if sisteme_disponibile else "")
        sistem_ales = _selector_sistem("Sistem mașină *", sisteme_disponibile, sistem_def, f"fmp_sis_{b_key}")

        o1, o2, o3, o4 = st.columns([2.2, 1.2, 0.9, 0.7])
        with o1:
            st.text_input("Operațiune / Verificare *", key=f"fmp_op_txt_{b_key}")
        with o2:
            st.text_input("Parametru rapid", key=f"fmp_prm_txt_{b_key}")
        with o3:
            st.text_input("Valoare", key=f"fmp_val_txt_{b_key}")
        with o4:
            st.text_input("UM", key=f"fmp_um_txt_{b_key}")

        render_builder_resurse_operatiune(
            prefix_key=b_key,
            parametri_init=(it_cat.get("parametri") if it_cat else []),
            piese_init=(it_cat.get("piese") if it_cat else []),
            consumabile_init=(it_cat.get("consumabile") if it_cat else []),
            documentatii_init=(it_cat.get("documentatii") if it_cat else []),
        )

        st.checkbox("Salvează această operațiune și în Catalogul DB", value=(it_cat is None), key=f"fmp_chk_cat_{b_key}")
        st.button(
            "➕ Adaugă operațiunea în fișa tip",
            key=f"fmp_btn_add_{b_key}",
            on_click=_cb_adauga_operatiune_in_fisa,
            args=(b_key, it_cat, sistem_ales),
        )

    pasi_activi = st.session_state.get("fmp_pasi_activ") or []
    with st.expander(f"📋 Operațiuni în fișă ({len(pasi_activi)} pași) — Grupate pe Sistem & Editare", expanded=False):
        if pasi_activi:
            grupe_fisa = _grupeaza_pasi_pe_sistem(pasi_activi)
            for sis_nume, sis_pasi in grupe_fisa.items():
                with st.expander(f"⚙️ {sis_nume} ({len(sis_pasi)} operațiuni)", expanded=False):
                    for sp in sis_pasi:
                        st.markdown(f"- **#{sp.get('Ordine', '-')}** {sp.get('Operațiune / Verificare', '')}")

            with st.expander("🗑️ Ștergere multiplă operațiuni din fișă", expanded=False):
                opt_del = {
                    f"{i + 1}. [{p.get('Sistem') or p.get('sistem') or 'Nesetat'}] {str(p.get('Operațiune / Verificare') or '')[:70]}": i
                    for i, p in enumerate(pasi_activi)
                }
                st.multiselect("Selectează operațiuni de șters", options=list(opt_del.keys()), key="fmp_ms_del_activ")
                st.button("🗑️ Șterge operațiunile selectate", key="fmp_btn_del_activ", on_click=_cb_sterge_operatiuni_fisa, args=(opt_del,))

        df_ed = st.data_editor(
            _normalizare_pasi_df(pasi_activi),
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="editor_fisa_tip_activ",
        )

        if st.button("💾 Salvează Fișa Tip în DB", type="primary", key="btn_salveaza_fisa_tip"):
            if not den_masina and not tip_masina:
                st.error("⚠️ Completează Denumirea mașinii și/sau Tipul mașinii.")
            elif not frec_sel:
                st.error("⚠️ Selectează sau introdu frecvența.")
            else:
                pasi_noi = _df_la_pasi(df_ed, pasi_activi)
                st.session_state["fmp_pasi_activ"] = pasi_noi
                _salveaza_fisa_tip_masina(den_masina, tip_masina, frec_sel, pasi_noi, nume_fisa=nume_fisa_input)
                st.session_state["msg_fmp_tab"] = ("success", f"✅ Fișa tip **„{nume_fisa_input}”** a fost salvată în DB.")
                st.rerun()


# ==============================================================================
# TAB 3: CATALOG OPERAȚIUNI
# ==============================================================================

def _render_sectiune_editare_catalog_db(
    catalog_db: list[dict],
    sisteme_disponibile: list[str],
    frecvente_disp: list[str],
    statusuri_disp: list[str],
    um_disp: list[str],
    query_global: str,
    filtru_sistem: str,
):
    msg_cat = st.session_state.pop("msg_cat_db", None)
    if msg_cat:
        st.success(msg_cat[1]) if msg_cat[0] == "success" else st.toast(msg_cat[1])

    with st.expander("➕ Adaugă operațiune nouă în catalog", expanded=False):
        c1, c2 = st.columns([1.4, 2.6])
        with c1:
            sistem_nou = _selector_sistem(
                "Sistem al mașinii *",
                sisteme_disponibile,
                default_sistem=(filtru_sistem if filtru_sistem != "Toate" else (sisteme_disponibile[0] if sisteme_disponibile else "")),
                key_prefix="cat_new",
            )
        with c2:
            op_nou = st.text_input("Denumire operațiune / verificare *", key="cat_new_op").strip()

        p1, p2, p3, p4 = st.columns([1.8, 1.0, 1.0, 1.2])
        with p1:
            prm_nou = st.text_input("Parametru rapid", key="cat_new_prm").strip()
        with p2:
            val_nou = st.text_input("Valoare", key="cat_new_val").strip()
        with p3:
            um_nou = _selector_optiune_sau_manual("UM", um_disp, "", OPT_UM_NOUA, "UM nouă", "cat_new_um", obligatoriu=False)
        with p4:
            frec_nou = _selector_optiune_sau_manual(
                "Frecvență implicită",
                frecvente_disp,
                "",
                OPT_FRECVENTA_NOUA,
                "Frecvență nouă",
                "cat_new_frec",
                obligatoriu=False,
            )

        prm_list, piese_list, cons_list, docs_list = render_builder_resurse_operatiune(prefix_key="cat_db_nou")

        if st.button("💾 Adaugă în Catalogul DB", type="primary", use_container_width=True, key="cat_new_save"):
            if not sistem_nou:
                st.error("⚠️ Selectează sau introdu un sistem al mașinii.")
            elif not op_nou:
                st.error("⚠️ Completează denumirea operațiunii.")
            else:
                final_prm = construieste_lista_parametri(prm_list, prm_nou, val_nou, um_nou)
                new_id = adauga_operatiune_in_catalog_db(
                    sistem=sistem_nou,
                    operatiune=op_nou,
                    parametru=prm_nou,
                    valoare=val_nou,
                    um=um_nou,
                    parametri=final_prm,
                    piese=piese_list,
                    consumabile=cons_list,
                    documentatii=docs_list,
                    frecventa_implicita=frec_nou,
                    status=statusuri_disp[0] if statusuri_disp else "",
                )
                reseteaza_builder_resurse_operatiune("cat_db_nou")
                st.session_state["msg_cat_db"] = ("success", f"✅ Operațiunea #{new_id} a fost adăugată în sistemul **{sistem_nou}**.")
                st.rerun()

    q = query_global.strip().lower()
    catalog_filtrat = [
        it for it in catalog_db
        if (filtru_sistem == "Toate" or it["sistem"] == filtru_sistem)
        and (not q or q in f"{it['sistem']} {it['operatiune']} {it.get('parametru', '')}".lower())
    ]

    if not catalog_filtrat:
        st.info("Nu există operațiuni în catalog pentru filtrele selectate.")
        return

    grupe_sis: dict[str, list[dict]] = defaultdict(list)
    for it in catalog_filtrat:
        grupe_sis[it["sistem"] or "Nesetat"].append(it)

    for sis_nume, items in sorted(grupe_sis.items(), key=lambda kv: kv[0].lower()):
        cu_piese = sum(1 for x in items if x.get("piese"))
        with st.expander(
            f"⚙️ {sis_nume} ({len(items)} operațiuni · {cu_piese} cu piese)",
            expanded=False,
        ):
            for it in items:
                op_id = it["id"]
                badge_piese = f" · 🔩 {len(it['piese'])}" if it.get("piese") else ""
                badge_frec = f" · 🕒 {it['frecventa_implicita']}" if it.get("frecventa_implicita") else ""
                with st.expander(f"#{op_id} · {it['operatiune'][:85]}{badge_frec}{badge_piese}", expanded=False):
                    prm_txt = formateaza_parametri_text(it.get("parametri"), it.get("parametru") or "", it.get("valoare") or "", it.get("um") or "")
                    piese_txt = formateaza_piese_text(it.get("piese") or [])
                    cons_txt = formateaza_consumabile_text(it.get("consumabile") or [])
                    doc_txt = formateaza_documentatii_text(it.get("documentatii") or [])
                    if prm_txt:
                        st.markdown(f"**Parametri:** {prm_txt}")
                    if piese_txt:
                        st.markdown(f"**Piese necesare:** {piese_txt}")
                    if cons_txt:
                        st.markdown(f"**Consumabile:** {cons_txt}")
                    if doc_txt:
                        st.markdown(f"**Documentație:** {doc_txt}")

                    with st.expander("✏️ Editează / Șterge această operațiune", expanded=False):
                        ec1, ec2 = st.columns([1.4, 2.6])
                        with ec1:
                            e_sis = _selector_sistem("Sistem *", sisteme_disponibile, it["sistem"], f"cat_ed_{op_id}")
                        with ec2:
                            e_op = st.text_input("Operațiune *", value=it["operatiune"], key=f"cat_ed_op_{op_id}").strip()
                        ep1, ep2, ep3, ep4, ep5 = st.columns([1.6, 0.9, 0.9, 1.0, 1.0])
                        with ep1:
                            e_prm = st.text_input("Parametru rapid", value=it.get("parametru") or "", key=f"cat_ed_prm_{op_id}").strip()
                        with ep2:
                            e_val = st.text_input("Valoare", value=it.get("valoare") or "", key=f"cat_ed_val_{op_id}").strip()
                        with ep3:
                            e_um = _selector_optiune_sau_manual("UM", um_disp, it.get("um") or "", OPT_UM_NOUA, "UM nouă", f"cat_ed_um_{op_id}", obligatoriu=False)
                        with ep4:
                            e_frec = _selector_optiune_sau_manual(
                                "Frecvență",
                                frecvente_disp,
                                it.get("frecventa_implicita") or "",
                                OPT_FRECVENTA_NOUA,
                                "Frecvență nouă",
                                f"cat_ed_fr_{op_id}",
                                obligatoriu=False,
                            )
                        with ep5:
                            e_status = _selector_optiune_sau_manual(
                                "Status",
                                statusuri_disp,
                                it.get("status") or "",
                                OPT_STATUS_NOU,
                                "Status nou",
                                f"cat_ed_st_{op_id}",
                                obligatoriu=False,
                            )

                        b_key_ed = f"cat_db_edit_{op_id}"
                        e_prm_l, e_piese_l, e_cons_l, e_docs_l = render_builder_resurse_operatiune(
                            prefix_key=b_key_ed,
                            parametri_init=it.get("parametri") or [],
                            piese_init=it.get("piese") or [],
                            consumabile_init=it.get("consumabile") or [],
                            documentatii_init=it.get("documentatii") or [],
                        )

                        bc1, bc2 = st.columns([2, 1])
                        with bc1:
                            if st.button("💾 Salvează modificările", type="primary", use_container_width=True, key=f"cat_ed_save_{op_id}"):
                                if not e_sis or not e_op:
                                    st.error("⚠️ Sistemul și denumirea operațiunii sunt obligatorii.")
                                else:
                                    final_prm = construieste_lista_parametri(e_prm_l, e_prm, e_val, e_um)
                                    actualizeaza_operatiune_in_catalog_db(
                                        op_id=op_id,
                                        sistem=e_sis,
                                        operatiune=e_op,
                                        parametru=e_prm,
                                        valoare=e_val,
                                        um=e_um,
                                        parametri=final_prm,
                                        piese=e_piese_l,
                                        consumabile=e_cons_l,
                                        documentatii=e_docs_l,
                                        frecventa_implicita=e_frec,
                                        status=e_status,
                                    )
                                    st.session_state["msg_cat_db"] = ("success", f"✅ Operațiunea #{op_id} a fost actualizată.")
                                    st.rerun()
                        with bc2:
                            if st.button("🗑️ Șterge", use_container_width=True, key=f"cat_ed_del_{op_id}"):
                                sterge_operatiune_din_catalog_db(op_id)
                                reseteaza_builder_resurse_operatiune(b_key_ed)
                                st.session_state["msg_cat_db"] = ("toast", f"🗑️ Operațiunea #{op_id} a fost ștearsă.")
                                st.rerun()


# ==============================================================================
# ENTRY POINT PAGINĂ
# ==============================================================================

def render_fise_mentenanta():
    st.subheader("📋 Fișe Tip de Mentenanță & Catalog Operațiuni (DB)")

    catalog_db = incarca_catalog_operatiuni_db()
    fise_db = _incarca_fise_tip_db()
    sisteme_disponibile = _colecteaza_sisteme_disponibile(catalog_db=catalog_db, fise_db=fise_db)
    frecvente_disp = _colecteaza_frecvente_disponibile(fise_db=fise_db, catalog_db=catalog_db)
    statusuri_disp = _colecteaza_statusuri_disponibile(catalog_db=catalog_db)
    um_disp = _colecteaza_um_disponibile(catalog_db=catalog_db)

    k1, k2, k3 = st.columns([2.2, 1.2, 1.2])
    with k1:
        query_global = st.text_input("🔍 Caută rapid (mașină, operațiune, sistem)", key="fm_global_search")
    with k2:
        filtru_sistem = st.selectbox("Filtru Sistem (Catalog)", options=["Toate"] + sisteme_disponibile, key="fm_global_sis")
    with k3:
        filtru_frec = st.selectbox("Filtru Frecvență (Fișe)", options=["Toate"] + frecvente_disp, key="fm_global_frec")

    m1, m2, m3 = st.columns(3)
    m1.metric("Fișe Tip Salvate", len(fise_db))
    m2.metric("Operațiuni în Catalog", len(catalog_db))
    m3.metric("Sisteme Active", len({x["sistem"] for x in catalog_db if x.get("sistem")}))

    tab_biblioteca, tab_builder, tab_catalog = st.tabs([
        "📚 Bibliotecă Fișe Tip",
        "🧩 Builder Fișă Tip Mașină",
        "⚙️ Catalog Operațiuni (DB)",
    ])

    with tab_biblioteca:
        _render_tab_biblioteca_fise(fise_db, query_global, filtru_frec, frecvente_disp)

    with tab_builder:
        _render_tab_builder_fisa(catalog_db, fise_db, sisteme_disponibile, frecvente_disp)

    with tab_catalog:
        _render_sectiune_editare_catalog_db(
            catalog_db,
            sisteme_disponibile,
            frecvente_disp,
            statusuri_disp,
            um_disp,
            query_global,
            filtru_sistem,
        )