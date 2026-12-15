# ----------------------------------
# -------pages/de_facut.py----------
# ----------------------------------

import datetime
import inspect
import json
import time
import pandas as pd
import streamlit as st

from config import db_cursor
from pages.dashboard_notificari_operatori import render_notificari_sesizari_dashboard
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.necesar_piese_repository import (
    OPTIUNI_PRIORITATE_PIESA,
    OPTIUNI_STATUS_TEREN,
    NecesarPieseRepository,
    normalizeaza_prioritate_piesa,
)
from repositories.piese_repository import (
    OPTIUNI_STARE_COMANDA,
    PieseRepository,
    _normalizeaza_stare_comanda,
)
from repositories.reparatii_repository import ReparatiiRepository
from repositories.setari_repository import SetariRepository
from repositories.taskuri_vizita_repository import (
    OPTIUNI_STARE_TASK_VIZITA,
    TaskuriVizitaRepository,
    formateaza_termen_complet,
    normalizeaza_stare_task_vizita,
)

_fragment = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None) or (lambda fn: fn)
_RERUN_SUPPORTS_SCOPE = "scope" in inspect.signature(st.rerun).parameters

OPTIUNI_DESTINATIE_BIROU = [
    "Rămâne la Task-uri",
    "Trimite la Piese / Comandă",
    "Trimite la Ofertă Client",
    "Trimite la Intervenție / Raport",
]

try:
    from repositories.furnizori_repository import FurnizoriRepository

    _HAS_FURNIZORI_REPO = True
except Exception:
    FurnizoriRepository = None
    _HAS_FURNIZORI_REPO = False

try:
    from repositories.cereri_oferta_repository import (
        OPTIUNI_STATUS_CERERE_OFERTA,
        CereriOfertaRepository,
        normalizeaza_status_cerere_oferta,
    )

    _HAS_CERERI_REPO = True
except Exception:
    OPTIUNI_STATUS_CERERE_OFERTA = [
        "Trimis - aștept",
        "Primită - de făcut către client",
        "Ofertat la client",
        "Închisă",
    ]
    CereriOfertaRepository = None
    _HAS_CERERI_REPO = False

    def normalizeaza_status_cerere_oferta(val):
        s = str(val or "").strip()
        return s if s in OPTIUNI_STATUS_CERERE_OFERTA else "Trimis - aștept"


# ---------------------------------------------------------
# HELPERS & NORMALIZARE
# ---------------------------------------------------------

def _rerun_app(toast_msg: str | None = None) -> None:
    if toast_msg:
        st.session_state["df_toast_msg"] = toast_msg
    if _RERUN_SUPPORTS_SCOPE:
        st.rerun(scope="app")
    else:
        st.rerun()


def _clear_fn(fn) -> None:
    if fn is not None and hasattr(fn, "clear"):
        try:
            fn.clear()
        except Exception:
            pass


def _to_float_safe(val, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".")
    if not s:
        return default
    try:
        return float(s)
    except Exception:
        return default


def _to_int_or_none(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return None
    try:
        return int(float(s))
    except Exception:
        return None


def _norm_text(val) -> str:
    return " ".join(str(val or "").strip().lower().split())


def _extrage_furnizor_piesa(piesa_row: dict) -> str:
    for k in ("furnizor", "nume_furnizor", "furnizor_principal", "supplier", "link_furnizor"):
        val = str(piesa_row.get(k) or "").strip()
        if val:
            return val
    return "Fără furnizor setat"


def _extrage_piese_inlocuitoare(row_dict: dict) -> str:
    for k in ("piese_inlocuitoare", "echivalente", "cod_echivalent", "piese_echivalente", "inlocuitor"):
        val = str(row_dict.get(k) or "").strip()
        if val:
            return val
    return "-"


def _extrage_link_gdrive(piesa_row: dict, link_global: str = "") -> str:
    if link_global and link_global.startswith(("http://", "https://")):
        return link_global
    for k in ("link_gdrive", "gdrive_url", "gdrive_link", "url_documentatie", "documentatie_url", "link_doc"):
        val = str(piesa_row.get(k) or "").strip()
        if val.startswith(("http://", "https://")):
            return val
    return ""


def _parse_json_list(raw_val) -> list:
    if not raw_val:
        return []
    if isinstance(raw_val, list):
        return raw_val
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _parse_data_si_ora_limita(raw_data, raw_ora) -> datetime.datetime | None:
    if raw_data is None:
        return None
    if isinstance(raw_data, datetime.datetime):
        d_part = raw_data.date()
    elif isinstance(raw_data, datetime.date):
        d_part = raw_data
    else:
        s_d = str(raw_data).strip()[:10]
        if not s_d:
            return None
        try:
            d_part = datetime.date.fromisoformat(s_d)
        except Exception:
            return None

    t_part = datetime.time(23, 59, 59)
    if raw_ora is not None and str(raw_ora).strip():
        if isinstance(raw_ora, datetime.time):
            t_part = raw_ora
        elif isinstance(raw_ora, datetime.datetime):
            t_part = raw_ora.time()
        else:
            s_t = str(raw_ora).strip()[:8]
            for fmt in ("%H:%M:%S", "%H:%M"):
                try:
                    t_part = datetime.datetime.strptime(s_t, fmt).time()
                    break
                except Exception:
                    continue

    return datetime.datetime.combine(d_part, t_part)


def _extrage_data_limita_task(raw_data) -> datetime.date:
    limita_dt = _parse_data_si_ora_limita(raw_data, datetime.time(23, 59, 59))
    if limita_dt is not None:
        return limita_dt.date()
    return datetime.date.today() + datetime.timedelta(days=3)


def _extrage_ora_limita_task(raw_ora) -> datetime.time:
    if raw_ora is None or not str(raw_ora).strip():
        return datetime.time(17, 0)
    if isinstance(raw_ora, datetime.time):
        return raw_ora.replace(second=0, microsecond=0)
    if isinstance(raw_ora, datetime.datetime):
        return raw_ora.time().replace(second=0, microsecond=0)
    s_t = str(raw_ora).strip()[:8]
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.datetime.strptime(s_t, fmt).time().replace(second=0, microsecond=0)
        except Exception:
            continue
    return datetime.time(17, 0)


def _este_task_overdue(task_row: dict, acum: datetime.datetime | None = None) -> bool:
    stare_norm = normalizeaza_stare_task_vizita(task_row.get("stare"))
    if stare_norm == "Finalizat":
        return False
    limita_dt = _parse_data_si_ora_limita(task_row.get("de_facut_pana_la"), task_row.get("ora_limita"))
    if limita_dt is None:
        return False
    ref_dt = acum or datetime.datetime.now()
    return ref_dt > limita_dt


def _cheie_sortare_task(task_row: dict):
    stare_norm = normalizeaza_stare_task_vizita(task_row.get("stare"))
    este_finalizat = 1 if stare_norm == "Finalizat" else 0
    este_overdue = 0 if _este_task_overdue(task_row) else 1
    este_urgent = 0 if stare_norm == "Urgent" else 1

    limita_dt = _parse_data_si_ora_limita(task_row.get("de_facut_pana_la"), task_row.get("ora_limita"))
    data_viz_dt = _parse_data_si_ora_limita(task_row.get("data_vizita"), datetime.time(23, 59, 59))
    sort_dt = limita_dt or data_viz_dt or datetime.datetime.max

    return (este_finalizat, este_overdue, este_urgent, sort_dt, _to_int_or_none(task_row.get("id")) or 0)


# ---------------------------------------------------------
# DATA ACCESS & REPOSITORY ADAPTERS
# ---------------------------------------------------------

class _DeFacutDataAdapter:
    @staticmethod
    def fetch_reparatii_electronice_recente(limit: int = 500) -> list[dict]:
        try:
            with db_cursor() as c:
                c.execute(
                    """
                    SELECT id, firma_nume, masina_nume, piesa_subansamblu, componente_json
                    FROM reparatii_electronice
                    ORDER BY id DESC
                    LIMIT %s
                    """,
                    (int(limit),),
                )
                return [dict(row) for row in (c.fetchall() or [])]
        except Exception:
            return []

    @staticmethod
    def update_stare_in_raport_json(tabela: str, record_id: int, den_piesa: str, stare_noua: str) -> bool:
        if tabela not in ("reparatii", "reparatii_electronice"):
            return False
        camp_json = "piese_json" if tabela == "reparatii" else "componente_json"
        den_target = _norm_text(den_piesa)
        if not den_target:
            return False

        def _get_item_norm(it: dict) -> str:
            return _norm_text(
                it.get("Componenta / Cod / Parametri")
                or it.get("Componenta")
                or it.get("Piesa")
                or it.get("piesa")
                or it.get("denumire")
            )

        with db_cursor() as c:
            c.execute(f"SELECT {camp_json} FROM {tabela} WHERE id = %s", (int(record_id),))
            row = c.fetchone() or {}
            if not isinstance(row, dict):
                row = dict(row)
            items = _parse_json_list(row.get(camp_json))
            if not items:
                return False

            exact_matches = [it for it in items if isinstance(it, dict) and _get_item_norm(it) == den_target]
            targets = exact_matches if exact_matches else [
                it for it in items
                if isinstance(it, dict) and (den_target in _get_item_norm(it) or _get_item_norm(it) in den_target)
            ]
            if not targets:
                return False

            for item in targets:
                if tabela == "reparatii_electronice":
                    item["Stare"] = stare_noua
                else:
                    item["Tip"] = stare_noua
                item["stare_comandata"] = stare_noua

            c.execute(
                f"UPDATE {tabela} SET {camp_json} = %s WHERE id = %s",
                (json.dumps(items, ensure_ascii=False), int(record_id)),
            )
        return True

    @staticmethod
    def fetch_linii_cereri_batch(cereri_ids: list[int]) -> dict[int, list[dict]]:
        linii_by_cid: dict[int, list[dict]] = {int(cid): [] for cid in cereri_ids}
        if not cereri_ids:
            return linii_by_cid

        if hasattr(CereriOfertaRepository, "get_linii_by_cereri_ids"):
            try:
                return CereriOfertaRepository.get_linii_by_cereri_ids(cereri_ids) or linii_by_cid
            except Exception:
                pass

        try:
            with db_cursor() as c:
                c.execute(
                    """
                    SELECT *
                    FROM cereri_oferta_linii
                    WHERE cerere_id = ANY(%s)
                    ORDER BY id ASC
                    """,
                    (cereri_ids,),
                )
                for r in (c.fetchall() or []):
                    row_d = dict(r)
                    cid_r = _to_int_or_none(row_d.get("cerere_id"))
                    if cid_r in linii_by_cid:
                        linii_by_cid[cid_r].append(row_d)
                return linii_by_cid
        except Exception:
            for cid in cereri_ids:
                try:
                    linii_by_cid[cid] = CereriOfertaRepository.get_linii_by_cerere(cid) or []
                except Exception:
                    linii_by_cid[cid] = []
            return linii_by_cid

    @staticmethod
    def insert_linie_cerere_rfq(cerere_id: int, linie: dict) -> None:
        if hasattr(CereriOfertaRepository, "adauga_linie_cerere"):
            CereriOfertaRepository.adauga_linie_cerere(int(cerere_id), linie)
            return
        if hasattr(CereriOfertaRepository, "insert_linie"):
            CereriOfertaRepository.insert_linie(int(cerere_id), linie)
            return

        with db_cursor() as c:
            c.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'cereri_oferta_linii'
                """
            )
            cols_db = {
                (r["column_name"] if isinstance(r, dict) else r[0])
                for r in (c.fetchall() or [])
            }
            if not cols_db:
                return

            valori = {
                "cerere_id": int(cerere_id),
                "piesa_id": linie.get("piesa_id"),
                "furnizor_nume": str(linie.get("furnizor_nume") or "").strip(),
                "denumire_piesa": str(linie.get("denumire_piesa") or "").strip(),
                "cod_producator": str(linie.get("cod_producator") or "").strip(),
                "piese_inlocuitoare": str(linie.get("piese_inlocuitoare") or "").strip(),
                "cantitate": _to_float_safe(linie.get("cantitate"), 1.0),
                "pret_unitar": _to_float_safe(linie.get("pret_unitar"), 0.0),
                "moneda": str(linie.get("moneda") or "EUR").strip().upper(),
                "termen_livrare_zile": str(linie.get("termen_livrare_zile") or "").strip(),
                "selectat_pentru_client": bool(linie.get("selectat_pentru_client", False)),
            }
            cols_ins = [k for k in valori.keys() if k in cols_db]
            placeholders = ", ".join(["%s"] * len(cols_ins))
            c.execute(
                f"INSERT INTO cereri_oferta_linii ({', '.join(cols_ins)}) VALUES ({placeholders})",
                tuple(valori[k] for k in cols_ins),
            )

    @staticmethod
    def fetch_memento_intretinere(zile: int) -> list[dict]:
        if hasattr(MasiniRepository, "get_intretineri_scadente"):
            try:
                return MasiniRepository.get_intretineri_scadente(zile) or []
            except Exception:
                pass

        try:
            with db_cursor() as c:
                c.execute(
                    """
                    SELECT
                        m.id,
                        COALESCE(NULLIF(TRIM(f.nume_firma), ''), 'Fără firmă') AS firma,
                        m.denumire AS utilaj,
                        CAST(m.data_intretinere AS DATE) AS data_scadenta,
                        (CAST(m.data_intretinere AS DATE) - CURRENT_DATE) AS zile_ramase
                    FROM masini m
                    LEFT JOIN firme f ON f.id = m.firma_id
                    WHERE COALESCE(m.fara_intretinere, FALSE) = FALSE
                      AND m.data_intretinere IS NOT NULL
                      AND CAST(m.data_intretinere AS DATE) <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY CAST(m.data_intretinere AS DATE) ASC, firma ASC, m.denumire ASC
                    """,
                    (zile,),
                )
                return [dict(r) for r in (c.fetchall() or [])]
        except Exception:
            with db_cursor() as c:
                c.execute(
                    """
                    SELECT
                        id,
                        'Fără firmă' AS firma,
                        denumire AS utilaj,
                        CAST(data_intretinere AS DATE) AS data_scadenta,
                        (CAST(data_intretinere AS DATE) - CURRENT_DATE) AS zile_ramase
                    FROM masini
                    WHERE COALESCE(fara_intretinere, FALSE) = FALSE
                      AND data_intretinere IS NOT NULL
                      AND CAST(data_intretinere AS DATE) <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY CAST(data_intretinere AS DATE) ASC, denumire ASC
                    """,
                    (zile,),
                )
                return [dict(r) for r in (c.fetchall() or [])]


# ---------------------------------------------------------
# CACHE QUERIES
# ---------------------------------------------------------

@st.cache_data(ttl=300, show_spinner=False)
def _obtine_link_gdrive_setari() -> str:
    try:
        setari = SetariRepository.get_setari() or {}
    except Exception:
        setari = {}
    link = str(setari.get("locatie_documentatii_gdrive") or "").strip()
    return link if link.startswith(("http://", "https://")) else ""


@st.cache_data(ttl=180, show_spinner=False)
def _obtine_harta_firme_cached() -> tuple[list[str], dict[str, int]]:
    firme_all = FirmeRepository.get_all() or []
    nume_to_id: dict[str, int] = {}
    for f in firme_all:
        nume = str(f.get("nume_firma") or "").strip()
        fid = _to_int_or_none(f.get("id"))
        if nume and fid is not None:
            nume_to_id[nume] = fid
    return sorted(nume_to_id.keys()), nume_to_id


@st.cache_data(ttl=180, show_spinner=False)
def _obtine_masini_cached() -> list[dict]:
    return MasiniRepository.get_all() or []


@st.cache_data(ttl=120, show_spinner=False)
def _obtine_taskuri_cached() -> list[dict]:
    return TaskuriVizitaRepository.get_all() or []


@st.cache_data(ttl=120, show_spinner=False)
def _obtine_necesar_piese_cached() -> list[dict]:
    return NecesarPieseRepository.get_all() or []


@st.cache_data(ttl=300, show_spinner=False)
def _obtine_furnizori_cunoscuti_cached() -> list[str]:
    nume_set: set[str] = set()
    if _HAS_FURNIZORI_REPO and FurnizoriRepository is not None:
        try:
            for fn in FurnizoriRepository.get_active_names():
                if fn:
                    nume_set.add(str(fn).strip())
        except Exception:
            pass
    try:
        for p in (PieseRepository.get_all() or []):
            fn_p = _extrage_furnizor_piesa