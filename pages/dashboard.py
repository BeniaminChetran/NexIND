# ------------------------------------------------
# --- pages/dashboard.py ------------------------
# ------------------------------------------------

import datetime
import json
import re
import pandas as pd
import plotly.express as px
import streamlit as st

from config import db_cursor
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
from repositories.taskuri_vizita_repository import (
    OPTIUNI_STARE_TASK_VIZITA,
    TaskuriVizitaRepository,
    normalizeaza_stare_task_vizita,
)

STARI_COMANDA_VALIDE_RAW = frozenset({
    "de comandat",
    "necesara",
    "necesare",
    "de căutat",
    "de cautat",
    "de ofertat",
    "comandată",
    "comandata",
    "ofertat",
    "ofertata",
    "ofertată",
    "în așteptare",
    "in asteptare",
    "anulată",
    "anulata",
})

SQL_NU_ESTE_INCHISA_STARE_FINALA = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(stare_finala, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""

SQL_ESTE_INCHISA_STARE_FINALA = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(stare_finala, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) LIKE '%%inchis%%'
"""

SQL_NU_ESTE_INCHISA_MASINI_ALIAS = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(m.stare, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""

SQL_NU_ESTE_INCHISA_MASINI = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(stare, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""


def _norm_text(val: object) -> str:
    return " ".join(str(val or "").strip().lower().split())


def _este_stare_inchisa(val: object) -> bool:
    s = _norm_text(val)
    if not s:
        return False
    s_clean = (
        s.replace("ă", "a")
        .replace("â", "a")
        .replace("î", "i")
        .replace("ș", "s")
        .replace("ț", "t")
    )
    return "inchis" in s_clean


def _safe_int(val: object) -> int | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def _safe_float(val: object, default: float = 1.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_json_list(raw_val: object) -> list[dict]:
    if not raw_val:
        return []
    data = raw_val
    if isinstance(raw_val, str):
        try:
            data = json.loads(raw_val)
        except Exception:
            return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _parse_data_simpla(val: object) -> datetime.date | None:
    if val is None:
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    s = str(val).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return datetime.datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _goleste_cache_piese_si_cataloage():
    for fn in (
        _incarca_optiuni_lookup_piese,
        _incarca_fise_electronice_piese,
    ):
        try:
            fn.clear()
        except Exception:
            pass
    for repo in (PieseRepository, NecesarPieseRepository, ReparatiiRepository):
        try:
            repo.get_all.clear()
        except Exception:
            pass


def _goleste_toate_cache_dashboard():
    for fn in (
        incarca_date_dashboard,
        incarca_memento_intretinere,
        incarca_defecte_recurente,
        incarca_utilaje_dupa_stare,
        incarca_clienti_inactivi,
        _obtine_harta_firme,
    ):
        try:
            fn.clear()
        except Exception:
            pass
    _goleste_cache_piese_si_cataloage()
    try:
        TaskuriVizitaRepository.get_all.clear()
    except Exception:
        pass


def _executa_update_automat_db_sesiune() -> dict:
    PieseRepository._asigura_coloane_piese()
    NecesarPieseRepository._asigura_tabela()
    TaskuriVizitaRepository._asigura_tabela()

    with db_cursor() as c:
        c.execute("""
            UPDATE necesar_piese
            SET data_ofertare = COALESCE(data_ofertare, CURRENT_TIMESTAMP)
            WHERE LOWER(TRIM(COALESCE(status_comanda, ''))) IN ('ofertat', 'ofertata', 'ofertată')
              AND data_ofertare IS NULL
        """)
        c.execute("""
            UPDATE necesar_piese np
            SET piesa_id = p.id
            FROM piese p
            WHERE np.piesa_id IS NULL
              AND LOWER(TRIM(COALESCE(p.denumire, ''))) = LOWER(TRIM(COALESCE(np.denumire_piesa, '')))
              AND TRIM(COALESCE(np.denumire_piesa, '')) <> ''
        """)

    piese_existente = PieseRepository.get_all() or []
    chei_existente: set[tuple[str, str]] = set()
    for p in piese_existente:
        den_ex = str(p.get("denumire") or "").strip()
        if den_ex:
            cod_ex = str(p.get("cod_producator") or p.get("cod_comercial") or "").strip()
            chei_existente.add((_norm_text(den_ex), _norm_text(cod_ex)))

    adaugate_catalog = 0
    necesar_rows = NecesarPieseRepository.get_all(include_ofertate=True) or []
    for nr in necesar_rows:
        den_clean = " ".join(str(nr.get("denumire_piesa") or "").split()).strip()
        if not den_clean:
            continue
        cod_clean = " ".join(str(nr.get("cod_producator") or "").split()).strip()
        cheie = (_norm_text(den_clean), _norm_text(cod_clean))
        if cheie in chei_existente:
            continue

        mas_clean = str(nr.get("masina") or "").strip() or "General"
        client_txt = str(nr.get("firma_client") or "").strip()
        prio_txt = normalizeaza_prioritate_piesa(nr.get("prioritate_piesa"))
        obs_txt = str(nr.get("observatii") or "").strip()
        meta_obs = " | ".join(
            part
            for part in (
                f"Client: {client_txt}" if client_txt else "",
                f"Prioritate: {prio_txt}",
                obs_txt,
            )
            if part
        )
        stare_init = _normalizeaza_stare_comanda(nr.get("status_comanda") or "De căutat")

        PieseRepository.insert({
            "denumire": den_clean,
            "cod_producator": cod_clean,
            "cod_comercial": cod_clean,
            "masina_montaj": mas_clean,
            "subansamblu": "",
            "parametri": meta_obs,
            "pret_achizitie": 0.0,
            "valuta_achizitie": "RON",
            "link_furnizor": "",
            "termen_livrare": "1",
            "stare_comandata": stare_init,
        })
        chei_existente.add(cheie)
        adaugate_catalog += 1

    if adaugate_catalog > 0:
        _goleste_cache_piese_si_cataloage()
        with db_cursor() as c:
            c.execute("""
                UPDATE necesar_piese np
                SET piesa_id = p.id
                FROM piese p
                WHERE np.piesa_id IS NULL
                  AND LOWER(TRIM(COALESCE(p.denumire, ''))) = LOWER(TRIM(COALESCE(np.denumire_piesa, '')))
                  AND TRIM(COALESCE(np.denumire_piesa, '')) <> ''
            """)
        NecesarPieseRepository.get_all.clear()

    return {"adaugate_catalog": adaugate_catalog}


@st.cache_data(ttl=300)
def _obtine_harta_firme() -> tuple[list[str], dict[str, int]]:
    firme_all = FirmeRepository.get_all() or []
    nume_to_id: dict[str, int] = {}
    for f in firme_all:
        nume = str(f.get("nume_firma") or "").strip()
        fid = _safe_int(f.get("id"))
        if nume and fid is not None:
            nume_to_id[nume] = fid
    return sorted(nume_to_id.keys()), nume_to_id


@st.cache_data(ttl=120)
def incarca_date_dashboard():
    with db_cursor() as c:
        c.execute(f"""
            SELECT
                COUNT(*) AS interventii,
                COALESCE(SUM(durata), 0) AS minute,
                COUNT(DISTINCT NULLIF(TRIM(firma), '')) AS clienti,
                COUNT(DISTINCT NULLIF(TRIM(masina), '')) AS utilaje,
                COUNT(*) FILTER (
                    WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                      AND stare_finala = 'Oprită / Necesar piese'
                ) AS utilaje_oprite,
                COUNT(*) FILTER (
                    WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                      AND LOWER(COALESCE(stare_finala, '')) LIKE '%%supraveghere%%'
                ) AS utilaje_supraveghere
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND data_creare >= DATE_TRUNC('month', CURRENT_DATE)
              AND data_creare < (DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month')
        """)
        kpi_res = dict(c.fetchone() or {})

        c.execute(f"""
            SELECT
                COUNT(*) AS total_masini_rep,
                COUNT(*) FILTER (
                    WHERE LOWER(COALESCE(stare_finala, '')) LIKE 'funcțional%%'
                       OR LOWER(COALESCE(stare_finala, '')) LIKE 'functional%%'
                ) AS reusite_masini_rep
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
        """)
        masini_rep_res = dict(c.fetchone() or {})

        try:
            c.execute("""
                SELECT
                    COUNT(*) AS total_el_rep,
                    COUNT(*) FILTER (
                        WHERE LOWER(COALESCE(stare_finala, '')) IN ('funcțional', 'functional')
                    ) AS reusite_el_rep
                FROM reparatii_electronice
            """)
            el_rep_res = dict(c.fetchone() or {})
        except Exception:
            el_rep_res = {"total_el_rep": 0, "reusite_el_rep": 0}

        c.execute(f"""
            SELECT defect, COUNT(*) AS aparitii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND defect IS NOT NULL AND TRIM(defect) <> ''
            GROUP BY defect
            ORDER BY aparitii DESC
            LIMIT 10
        """)
        top_def = [dict(r) for r in (c.fetchall() or [])]

        c.execute(f"""
            SELECT firma, COUNT(*) AS interventii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND firma IS NOT NULL AND TRIM(firma) <> ''
            GROUP BY firma
            ORDER BY interventii DESC
            LIMIT 10
        """)
        top_cli = [dict(r) for r in (c.fetchall() or [])]

        c.execute(f"""
            SELECT masina, COUNT(*) AS interventii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND masina IS NOT NULL AND TRIM(masina) <> ''
            GROUP BY masina
            ORDER BY interventii DESC
            LIMIT 10
        """)
        top_ut = [dict(r) for r in (c.fetchall() or [])]

    return kpi_res, masini_rep_res, el_rep_res, top_def, top_cli, top_ut


@st.cache_data(ttl=120)
def incarca_memento_intretinere(zile_inainte: int = 14) -> list[dict]:
    zile = max(0, int(zile_inainte))
    try:
        with db_cursor() as c:
            c.execute(f"""
                SELECT
                    m.id,
                    COALESCE(NULLIF(TRIM(f.nume_firma), ''), 'Fără firmă') AS firma,
                    m.denumire AS utilaj,
                    m.data_intretinere::date AS data_scadenta,
                    (m.data_intretinere::date - CURRENT_DATE) AS zile_ramase
                FROM masini m
                LEFT JOIN firme f ON f.id = m.firma_id
                WHERE COALESCE(m.fara_intretinere, FALSE) = FALSE
                  AND {SQL_NU_ESTE_INCHISA_MASINI_ALIAS}
                  AND m.data_intretinere IS NOT NULL
                  AND m.data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                ORDER BY m.data_intretinere::date ASC, firma ASC, m.denumire ASC
            """, (zile,))
            return [dict(r) for r in (c.fetchall() or [])]
    except Exception:
        try:
            with db_cursor() as c:
                c.execute(f"""
                    SELECT
                        id,
                        'Fără firmă' AS firma,
                        denumire AS utilaj,
                        data_intretinere::date AS data_scadenta,
                        (data_intretinere::date - CURRENT_DATE) AS zile_ramase
                    FROM masini
                    WHERE COALESCE(fara_intretinere, FALSE) = FALSE
                      AND {SQL_NU_ESTE_INCHISA_MASINI}
                      AND data_intretinere IS NOT NULL
                      AND data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY data_intretinere::date ASC, denumire ASC
                """, (zile,))
                return [dict(r) for r in (c.fetchall() or [])]
        except Exception:
            with db_cursor() as c:
                c.execute("""
                    SELECT
                        id,
                        'Fără firmă' AS firma,
                        denumire AS utilaj,
                        data_intretinere::date AS data_scadenta,
                        (data_intretinere::date - CURRENT_DATE) AS zile_ramase
                    FROM masini
                    WHERE COALESCE(fara_intretinere, FALSE) = FALSE
                      AND data_intretinere IS NOT NULL
                      AND data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY data_intretinere::date ASC, denumire ASC
                """, (zile,))
                return [dict(r) for r in (c.fetchall() or [])]


@st.cache_data(ttl=120)
def incarca_defecte_recurente(zile_inainte: int = 180) -> list[dict]:
    zile = max(1, int(zile_inainte))
    with db_cursor() as c:
        c.execute(f"""
            SELECT
                COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă') AS firma,
                COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat') AS masina,
                TRIM(defect) AS defect,
                COUNT(*) AS repetitii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND defect IS NOT NULL
              AND TRIM(defect) <> ''
              AND data_creare >= (CURRENT_DATE - make_interval(days => %s))
            GROUP BY
                COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă'),
                COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat'),
                TRIM(defect)
            HAVING COUNT(*) >= 3
            ORDER BY repetitii DESC, firma ASC, masina ASC
            LIMIT 50
        """, (zile,))
        return [dict(r) for r in (c.fetchall() or [])]


@st.cache_data(ttl=120)
def incarca_utilaje_dupa_stare(mod: str) -> list[dict]:
    with db_cursor() as c:
        if mod == "inchise":
            c.execute(f"""
                SELECT
                    id,
                    COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă') AS firma,
                    COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat') AS utilaj,
                    COALESCE(
                        NULLIF(TRIM(defect), ''),
                        NULLIF(TRIM(solutie), ''),
                        NULLIF(TRIM(titlu), ''),
                        'Nespecificat'
                    ) AS motiv_oprire,
                    COALESCE(stare_finala, 'Închisă') AS stare,
                    TO_CHAR(data_creare, 'YYYY-MM-DD') AS data_inregistrare
                FROM reparatii
                WHERE {SQL_ESTE_INCHISA_STARE_FINALA}
                ORDER BY data_creare DESC NULLS LAST, id DESC
            """)
        elif mod == "supraveghere":
            c.execute(f"""
                SELECT
                    id,
                    COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă') AS firma,
                    COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat') AS utilaj,
                    COALESCE(
                        NULLIF(TRIM(defect), ''),
                        NULLIF(TRIM(solutie), ''),
                        NULLIF(TRIM(titlu), ''),
                        'Nespecificat'
                    ) AS motiv_oprire,
                    COALESCE(stare_finala, 'Funcțională sub supraveghere') AS stare,
                    TO_CHAR(data_creare, 'YYYY-MM-DD') AS data_inregistrare
                FROM reparatii
                WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                  AND LOWER(COALESCE(stare_finala, '')) LIKE '%%supraveghere%%'
                ORDER BY data_creare DESC NULLS LAST, id DESC
            """)
        else:
            c.execute(f"""
                SELECT
                    id,
                    COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă') AS firma,
                    COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat') AS utilaj,
                    COALESCE(
                        NULLIF(TRIM(defect), ''),
                        NULLIF(TRIM(titlu), ''),
                        'Nespecificat'
                    ) AS motiv_oprire,
                    COALESCE(stare_finala, 'Oprită / Necesar piese') AS stare,
                    TO_CHAR(data_creare, 'YYYY-MM-DD') AS data_inregistrare
                FROM reparatii
                WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                  AND (
                    stare_finala = 'Oprită / Necesar piese'
                    OR LOWER(COALESCE(stare_finala, '')) LIKE '%%oprit%%'
                  )
                ORDER BY data_creare DESC NULLS LAST, id DESC
            """)
        return [dict(r) for r in (c.fetchall() or [])]


def actualizeaza_stare_reparatie(reparatie_id: int, stare_noua: str):
    with db_cursor() as c:
        c.execute(
            "UPDATE reparatii SET stare_finala = %s WHERE id = %s",
            (stare_noua, int(reparatie_id)),
        )
    incarca_date_dashboard.clear()
    incarca_utilaje_dupa_stare.clear()
    incarca_defecte_recurente.clear()
    incarca_clienti_inactivi.clear()


@st.cache_data(ttl=120)
def incarca_clienti_inactivi(zile_inactivitate: int = 90) -> list[dict]:
    zile = max(1, int(zile_inactivitate))
    try:
        with db_cursor() as c:
            c.execute(f"""
                WITH ultima_rep AS (
                    SELECT
                        LOWER(TRIM(firma)) AS firma_norm,
                        MAX(data_creare) AS ultima_data
                    FROM reparatii
                    WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                      AND firma IS NOT NULL AND TRIM(firma) <> ''
                    GROUP BY LOWER(TRIM(firma))
                )
                SELECT
                    f.nume_firma AS "Client / Firmă",
                    COALESCE(TO_CHAR(u.ultima_data, 'YYYY-MM-DD'), 'Fără intervenții') AS "Ultima intervenție"
                FROM firme f
                LEFT JOIN ultima_rep u ON u.firma_norm = LOWER(TRIM(f.nume_firma))
                WHERE u.ultima_data IS NULL
                   OR u.ultima_data < (CURRENT_DATE - make_interval(days => %s))::timestamp
                ORDER BY u.ultima_data ASC NULLS FIRST, f.nume_firma ASC
            """, (zile,))
            return [dict(r) for r in (c.fetchall() or [])]
    except Exception:
        with db_cursor() as c:
            c.execute(f"""
                SELECT
                    TRIM(firma) AS "Client / Firmă",
                    TO_CHAR(MAX(data_creare), 'YYYY-MM-DD') AS "Ultima intervenție",
                    COUNT(*) AS "Total intervenții istoric"
                FROM reparatii
                WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                  AND firma IS NOT NULL AND TRIM(firma) <> ''
                GROUP BY TRIM(firma)
                HAVING MAX(data_creare) < (CURRENT_DATE - make_interval(days => %s))::timestamp
                ORDER BY MAX(data_creare) ASC
            """, (zile,))
            return [dict(r) for r in (c.fetchall() or [])]


def _mod_key(este_supraveghere: bool) -> str:
    return "supr" if este_supraveghere else "oprit"


def _randare_lista_utilaje_stare(items: list[dict], este_supraveghere: bool):
    items_active = [it for it in items if not _este_stare_inchisa(it.get("stare"))]
    if not items_active:
        st.info("Nu există utilaje active în această categorie.")
        return

    prefix = _mod_key(este_supraveghere)
    for item in items_active:
        rep_id = item["id"]
        col_info, col_act1, col_act2, col_act3 = st.columns([4.4, 1.15, 1.3, 1.15], vertical_alignment="center")
        with col_info:
            st.markdown(
                f"**{item['firma']}** — {item['utilaj']} "
                f"`#{rep_id} • {item['data_inregistrare']}`  \n"
                f"**Motiv / Detalii:** {item['motiv_oprire']}"
            )
        with col_act1:
            if st.button("✅ Activ", key=f"btn_activ_{prefix}_{rep_id}", use_container_width=True):
                actualizeaza_stare_reparatie(rep_id, "Funcțională")
                st.toast(f"✅ #{rep_id} ({item['utilaj']}) trecut pe Funcțională!")
        with col_act2:
            if not este_supraveghere:
                if st.button("👀 Supraveghere", key=f"btn_supr_{rep_id}", use_container_width=True):
                    actualizeaza_stare_reparatie(rep_id, "Funcțională sub supraveghere")
                    st.toast(f"👀 #{rep_id} ({item['utilaj']}) trecut pe Funcțională sub supraveghere!")
        with col_act3:
            if st.button("🔒 Închisă", key=f"btn_inchisa_{prefix}_{rep_id}", use_container_width=True):
                actualizeaza_stare_reparatie(rep_id, "Închisă")
                st.toast(f"🔒 #{rep_id} ({item['utilaj']}) marcat ca Închisă.")


def _randare_lista_utilaje_inchise(items: list[dict]):
    if not items:
        st.info("Nu există utilaje marcate ca Închisă.")
        return

    c_search = st.text_input(
        "Caută în mașinile închise",
        placeholder="firmă, utilaj sau motiv...",
        key="dash_cautare_masini_inchise",
    ).strip().lower()

    filtrate = [
        it for it in items
        if not c_search
        or c_search in str(it.get("firma") or "").lower()
        or c_search in str(it.get("utilaj") or "").lower()
        or c_search in str(it.get("motiv_oprire") or "").lower()
    ]

    if not filtrate:
        st.info("Nu există utilaje închise pentru căutarea introdusă.")
        return

    for item in filtrate:
        rep_id = item["id"]
        col_info, col_act1, col_act2 = st.columns([4.4, 1.5, 1.7], vertical_alignment="center")
        with col_info:
            st.markdown(
                f"**{item['firma']}** — {item['utilaj']} "
                f"`#{rep_id} • {item['data_inregistrare']}`  \n"
                f"**Motiv / Detalii:** {item['motiv_oprire']}"
            )
        with col_act1:
            if st.button("🔓 Redeschide Activ", key=f"btn_redeschide_activ_{rep_id}", use_container_width=True):
                actualizeaza_stare_reparatie(rep_id, "Funcțională")
                st.toast(f"🔓 #{rep_id} ({item['utilaj']}) redeschis pe Funcțională!")
        with col_act2:
            if st.button("👀 Redeschide Supraveghere", key=f"btn_redeschide_supr_{rep_id}", use_container_width=True):
                actualizeaza_stare_reparatie(rep_id, "Funcțională sub supraveghere")
                st.toast(f"👀 #{rep_id} ({item['utilaj']}) redeschis pe Funcțională sub supraveghere!")


def _extrage_furnizor_piesa(piesa_row: dict) -> str:
    for k in ("furnizor", "nume_furnizor", "furnizor_principal", "supplier", "link_furnizor"):
        val = str(piesa_row.get(k) or "").strip()
        if val:
            return val
    return "Fără furnizor setat"


def _actualizeaza_stare_in_raport_json(
    tabela: str,
    record_id: int,
    den_piesa: str,
    stare_noua: str,
    item_idx: int | None = None,
) -> bool:
    if tabela not in ("reparatii", "reparatii_electronice"):
        return False

    camp_json = "piese_json" if tabela == "reparatii" else "componente_json"
    with db_cursor() as c:
        c.execute(f"SELECT {camp_json} FROM {tabela} WHERE id = %s", (int(record_id),))
        row = c.fetchone()
        if not row:
            return False
        row_dict = row if isinstance(row, dict) else dict(row)
        items = _parse_json_list(row_dict.get(camp_json))
        if not items:
            return False

        modificat = False
        den_target = _norm_text(den_piesa)

        def _aplica_pe_item(it: dict) -> bool:
            if tabela == "reparatii_electronice":
                it["Stare"] = stare_noua
            else:
                it["Tip"] = stare_noua
            it["stare_comandata"] = stare_noua
            return True

        if item_idx is not None and 0 <= item_idx < len(items):
            cand = items[item_idx]
            den_cand = _norm_text(
                cand.get("Componenta / Cod / Parametri")
                or cand.get("Componenta")
                or cand.get("Piesa")
                or cand.get("piesa")
                or cand.get("denumire")
            )
            if not den_target or den_cand == den_target:
                modificat = _aplica_pe_item(cand)

        if not modificat and den_target:
            for item in items:
                den_item = _norm_text(
                    item.get("Componenta / Cod / Parametri")
                    or item.get("Componenta")
                    or item.get("Piesa")
                    or item.get("piesa")
                    or item.get("denumire")
                )
                if den_item == den_target:
                    modificat = _aplica_pe_item(item)

        if modificat:
            c.execute(
                f"UPDATE {tabela} SET {camp_json} = %s WHERE id = %s",
                (json.dumps(items, ensure_ascii=False), int(record_id)),
            )
    return modificat


@st.cache_data(ttl=300)
def _incarca_optiuni_lookup_piese() -> tuple[list[str], dict[str, dict]]:
    piese_catalog = PieseRepository.get_all() or []
    optiuni = ["✍️ Piesă nouă (scriu manual)"]
    detalii: dict[str, dict] = {}
    vazute: set[str] = set()

    for p in piese_catalog:
        den = str(p.get("denumire") or "").strip()
        if not den:
            continue
        cod = str(p.get("cod_producator") or "").strip()
        mas = str(p.get("masina_montaj") or "").strip()
        eticheta = (
            f"{den}"
            + (f" [{cod}]" if cod else "")
            + (f" ({mas})" if mas and mas != "General" else "")
        )
        if eticheta in vazute:
            continue
        vazute.add(eticheta)
        optiuni.append(eticheta)
        detalii[eticheta] = {"denumire": den, "cod_producator": cod}

    return optiuni, detalii


@st.cache_data(ttl=120)
def _incarca_fise_electronice_piese() -> list[dict]:
    try:
        with db_cursor() as c:
            c.execute("""
                SELECT
                    id,
                    firma_nume,
                    masina_nume,
                    piesa_subansamblu,
                    componente_json
                FROM reparatii_electronice
                WHERE componente_json IS NOT NULL
                ORDER BY id DESC
            """)
            return [dict(row) for row in (c.fetchall() or [])]
    except Exception:
        return []


def _colecteaza_urgente_azi() -> list[dict]:
    """Extrage dintr-o privire tot ce este urgent / critic pentru ziua curentă, cu descriere."""
    azi = datetime.date.today()
    urgente: list[dict] = []

    # 1. Notițe / Task-uri de vizită urgente sau scadente azi / restante (nefinalizate)
    for t in (TaskuriVizitaRepository.get_all() or []):
        stare_t = normalizeaza_stare_task_vizita(t.get("stare"))
        if stare_t == "Finalizat":
            continue
        data_t = _parse_data_simpla(t.get("data_vizita"))
        nota_t = str(t.get("note_vizita") or "").strip()
        este_urgent_text = "urgent" in nota_t.lower() or "urgent" in stare_t.lower()
        este_azi_sau_restant = data_t is not None and data_t <= azi
        if este_urgent_text or este_azi_sau_restant:
            et_data = (
                "Azi"
                if data_t == azi
                else (f"Restant ({data_t})" if data_t and data_t < azi else str(t.get("data_vizita") or "Urgent"))
            )
            urgente.append({
                "tip": "📋 Task / Notiță",
                "titlu": f"{str(t.get('firma') or 'Fără firmă')} • {et_data} [{stare_t}]",
                "descriere": nota_t or "Fără descriere",
                "ref": f"task_{t.get('id')}",
            })

    # 2. Piese prioritare urgente de la client (ne-ofertate încă)
    for p in (NecesarPieseRepository.get_all(include_ofertate=False) or []):
        prio = normalizeaza_prioritate_piesa(p.get("prioritate_piesa"))
        stare_p = _normalizeaza_stare_comanda(p.get("status_comanda"))
        if prio != "Urgent" or stare_p == "Ofertată":
            continue
        den = str(p.get("denumire_piesa") or "").strip()
        cod = str(p.get("cod_producator") or "").strip()
        mas = str(p.get("masina") or "").strip()
        obs = str(p.get("observatii") or "").strip()
        cant = _safe_float(p.get("cantitate"), 1.0)
        detalii_p = f"{den}" + (f" [{cod}]" if cod else "") + f" × {cant:g}"
        if mas and mas != "-- Fără mașină --":
            detalii_p += f" • Utilaj: {mas}"
        if obs:
            detalii_p += f" — {obs}"
        urgente.append({
            "tip": "🎯 Piesă urgentă",
            "titlu": f"{str(p.get('firma_client') or 'Client')} • {stare_p}",
            "descriere": detalii_p,
            "ref": f"piesa_{p.get('id')}",
        })

    # 3. Utilaje oprite (excludem Închisă)
    for u in (incarca_utilaje_dupa_stare("oprite") or []):
        if _este_stare_inchisa(u.get("stare")):
            continue
        urgente.append({
            "tip": "🛑 Utilaj oprit",
            "titlu": f"{u['firma']} — {u['utilaj']} ({u['data_inregistrare']})",
            "descriere": str(u.get("motiv_oprire") or "Nespecificat"),
            "ref": f"oprit_{u.get('id')}",
        })

    # 4. Întrețineri scadente azi sau depășite (excludem Închisă)
    for m in (incarca_memento_intretinere(0) or []):
        zile_r = int(m.get("zile_ramase") or 0)
        status_m = "Scadentă AZI" if zile_r == 0 else f"Depășită cu {abs(zile_r)} zile"
        urgente.append({
            "tip": "⏰ Întreținere",
            "titlu": f"{m.get('firma')} — {m.get('utilaj')}",
            "descriere": f"{status_m} (data scadentă: {m.get('data_scadenta')})",
            "ref": f"ment_{m.get('id')}",
        })

    return urgente


def render_panou_urgent_azi_si_introducere_rapida():
    """Prima vedere: doar ce e urgent azi (cu descriere) + butoane rapide de adăugare piesă / notiță."""
    firme_nume, nume_to_id = _obtine_harta_firme()
    masini_all = MasiniRepository.get_all() or []
    optiuni_piese, detalii_piese = _incarca_optiuni_lookup_piese()

    top_l, top_b1, top_b2 = st.columns([3.2, 1.35, 1.25], vertical_alignment="center")
    with top_l:
        st.subheader(f"🔥 Urgent azi ({datetime.date.today().strftime('%d.%m.%Y')})")
    with top_b1:
        with st.popover("➕ Piesă client", use_container_width=True):
            if not firme_nume:
                st.warning("⚠️ Nu există firme în baza de date.")
            else:
                firma_teren = st.selectbox("Client / Firmă *", options=firme_nume, key="dash_prio_firma_sel")
                fid_teren = nume_to_id.get(firma_teren)
                masini_firma = [
                    str(m.get("denumire") or "").strip()
                    for m in masini_all
                    if str(m.get("denumire") or "").strip()
                    and not _este_stare_inchisa(m.get("stare"))
                    and (fid_teren is None or _safe_int(m.get("firma_id")) == fid_teren)
                ]
                opt_masini_teren = ["-- Fără mașină --"] + list(dict.fromkeys(masini_firma))

                piesa_aleasa_lookup = st.selectbox(
                    "Din catalog sau piesă nouă",
                    options=optiuni_piese,
                    key="dash_prio_lookup_piesa",
                )
                este_piesa_noua = piesa_aleasa_lookup == "✍️ Piesă nouă (scriu manual)"
                piesa_din_db = detalii_piese.get(piesa_aleasa_lookup, {})
                den_implicit = "" if este_piesa_noua else str(piesa_din_db.get("denumire") or "")
                cod_implicit = "" if este_piesa_noua else str(piesa_din_db.get("cod_producator") or "")

                with st.form("form_piesa_prioritara_bon", clear_on_submit=True):
                    piesa_teren = st.text_input(
                        "Denumire piesă *",
                        value=den_implicit,
                        disabled=not este_piesa_noua,
                        placeholder="ex: rulment, senzor, electrovalvă...",
                    )
                    cod_teren = st.text_input("Cod producător", value=cod_implicit)
                    masina_teren = st.selectbox("Utilaj (opțional)", options=opt_masini_teren)
                    fc1, fc2, fc3 = st.columns(3)
                    with fc1:
                        cant_teren = st.number_input("Cant.", min_value=0.01, value=1.0, step=1.0, format="%.2f")
                    with fc2:
                        prioritate_teren = st.selectbox("Prioritate", options=OPTIUNI_PRIORITATE_PIESA, index=0)
                    with fc3:
                        stare_init_teren = st.selectbox("Stare", options=OPTIUNI_STATUS_TEREN, index=0)
                    obs_teren = st.text_input("Descriere / observații", placeholder="detalii pentru birou...")
                    salveaza_teren = st.form_submit_button("Salvează piesa", type="primary", use_container_width=True)

                if salveaza_teren:
                    try:
                        den_finala = den_implicit if not este_piesa_noua else piesa_teren
                        rez = NecesarPieseRepository.noteaza_piesa_pe_teren(
                            firma_client=firma_teren,
                            firma_id=fid_teren,
                            denumire_piesa=den_finala,
                            cantitate=cant_teren,
                            masina=masina_teren,
                            cod_producator=cod_teren,
                            prioritate_piesa=prioritate_teren,
                            status_comanda=stare_init_teren,
                            observatii=obs_teren,
                        )
                        _goleste_cache_piese_si_cataloage()
                        st.toast(f"✅ Piesă salvată: {str(den_finala).strip()} ({firma_teren})")
                        st.rerun()
                    except ValueError as ve:
                        st.error(f"⚠️ {ve}")
                    except Exception as e:
                        st.error(f"⚠️ Eroare la salvare: {e}")

    with top_b2:
        with st.popover("➕ Notiță urgentă", use_container_width=True):
            if not firme_nume:
                st.warning("⚠️ Nu există firme în baza de date.")
            else:
                with st.form("form_adauga_notita_vizita", clear_on_submit=True):
                    data_viz = st.date_input("Data *", value=datetime.date.today())
                    firma_viz = st.selectbox("Firmă *", options=firme_nume)
                    stare_viz = st.selectbox("Stare *", options=OPTIUNI_STARE_TASK_VIZITA, index=0)
                    note_viz = st.text_area("Descriere notiță *", placeholder="ce ai urgent de făcut...", height=90)
                    salveaza_nota = st.form_submit_button("Salvează notița", type="primary", use_container_width=True)

                if salveaza_nota:
                    try:
                        TaskuriVizitaRepository.insert(
                            data_vizita=data_viz,
                            firma=firma_viz,
                            firma_id=nume_to_id.get(firma_viz),
                            note_vizita=note_viz,
                            stare=stare_viz,
                        )
                        try:
                            TaskuriVizitaRepository.get_all.clear()
                        except Exception:
                            pass
                        st.toast(f"✅ Notiță salvată pentru {firma_viz}")
                        st.rerun()
                    except ValueError as ve:
                        st.error(f"⚠️ {ve}")
                    except Exception as e:
                        st.error(f"⚠️ Eroare la salvare: {e}")

    urgente = _colecteaza_urgente_azi()
    if not urgente:
        st.success("✅ Nimic urgent pentru ziua curentă.")
        return

    with st.container(border=True):
        for idx, item in enumerate(urgente):
            st.markdown(f"**{item['tip']} — {item['titlu']}**  \n{item['descriere']}")
            if idx < len(urgente) - 1:
                st.divider()


def render_notite_vizita_tab_complet():
    """Tab dedicat pentru căutarea și citirea integrală a notițelor."""
    st.subheader("📋 Toate Notițele (Căutare & Citire Integrală)")
    taskuri = TaskuriVizitaRepository.get_all() or []
    if not taskuri:
        st.info("Nu există notițe înregistrate.")
        return

    ft1, ft2, ft3 = st.columns([1.3, 1.3, 1.6])
    with ft1:
        firme_filtrare = ["Toate firmele"] + sorted({
            str(r.get("firma") or "").strip()
            for r in taskuri
            if str(r.get("firma") or "").strip()
        })
        sel_firma_t = st.selectbox("Firmă", options=firme_filtrare, key="dash_task_filtru_firma")
    with ft2:
        sel_stare_t = st.selectbox(
            "Stare",
            options=["Active (fără Finalizat)", "Toate stările"] + OPTIUNI_STARE_TASK_VIZITA,
            key="dash_task_filtru_stare",
        )
    with ft3:
        cautare_t = st.text_input("Caută în notițe", placeholder="cuvânt cheie...", key="dash_task_cautare").strip().lower()

    filtrate_t = []
    for r in taskuri:
        firma_r = str(r.get("firma") or "").strip()
        stare_r = normalizeaza_stare_task_vizita(r.get("stare"))
        nota_r = str(r.get("note_vizita") or "")
        if sel_firma_t != "Toate firmele" and firma_r != sel_firma_t:
            continue
        if sel_stare_t == "Active (fără Finalizat)" and stare_r == "Finalizat":
            continue
        if sel_stare_t not in ("Active (fără Finalizat)", "Toate stările") and stare_r != sel_stare_t:
            continue
        if cautare_t and cautare_t not in nota_r.lower() and cautare_t not in firma_r.lower():
            continue
        filtrate_t.append(r)

    if not filtrate_t:
        st.info("Nu există notițe pentru filtrele selectate.")
        return

    for r in filtrate_t:
        tid = int(r["id"])
        stare_curenta = normalizeaza_stare_task_vizita(r.get("stare"))
        with st.container(border=True):
            c_txt, c_st, c_del = st.columns([4.4, 1.3, 0.7], vertical_alignment="center")
            with c_txt:
                st.markdown(f"**{r.get('firma') or 'Fără firmă'}** • `{r.get('data_vizita') or ''}`")
                st.write(str(r.get("note_vizita") or ""))
            with c_st:
                idx_st = OPTIUNI_STARE_TASK_VIZITA.index(stare_curenta) if stare_curenta in OPTIUNI_STARE_TASK_VIZITA else 0
                stare_noua = st.selectbox(
                    "Stare",
                    options=OPTIUNI_STARE_TASK_VIZITA,
                    index=idx_st,
                    key=f"sel_stare_nota_{tid}",
                    label_visibility="collapsed",
                )
                if stare_noua != stare_curenta:
                    TaskuriVizitaRepository.update(tid, str(r.get("note_vizita") or ""), stare_noua)
                    TaskuriVizitaRepository.get_all.clear()
                    st.rerun()
            with c_del:
                if st.button("🗑️", key=f"del_nota_{tid}", help="Șterge notița", use_container_width=True):
                    TaskuriVizitaRepository.delete(tid)
                    TaskuriVizitaRepository.get_all.clear()
                    st.rerun()


def render_piese_client_birou():
    """Tab dedicat lucrului de birou pe piesele cerute de clienți."""
    st.subheader("🎯 Piese Cerute de Clienți (Lucru de Birou & Ofertare)")
    toate_prioritare = NecesarPieseRepository.get_all(include_ofertate=True) or []
    if not toate_prioritare:
        st.info("Nu există piese înregistrate de la clienți.")
        return

    fp1, fp2, fp3, fp4, fp5 = st.columns([1.4, 1.0, 1.2, 1.4, 1.2], vertical_alignment="bottom")
    with fp1:
        firme_opt = ["Toate firmele"] + sorted({
            str(r.get("firma_client") or "").strip()
            for r in toate_prioritare
            if str(r.get("firma_client") or "").strip()
        })
        sel_firma_p = st.selectbox("Client", options=firme_opt, key="dash_prio_filtru_firma")
    with fp2:
        sel_prio_p = st.selectbox("Prioritate", options=["Toate", "Urgent", "Normal"], key="dash_prio_filtru_prio")
    with fp3:
        sel_stare_p = st.selectbox("Stare", options=["Toate active"] + OPTIUNI_STATUS_TEREN, key="dash_prio_filtru_stare")
    with fp4:
        cautare_p = st.text_input("Caută", placeholder="piesă / cod / furnizor...", key="dash_prio_cautare").strip().lower()
    with fp5:
        arata_istoric_ofertate = st.checkbox("Istoric ofertate", value=False, key="dash_prio_arata_ofertate")

    lista_vizibila = [
        r for r in toate_prioritare
        if arata_istoric_ofertate or _normalizeaza_stare_comanda(r.get("status_comanda")) != "Ofertată"
    ]
    if sel_firma_p != "Toate firmele":
        lista_vizibila = [r for r in lista_vizibila if str(r.get("firma_client") or "").strip() == sel_firma_p]
    if sel_prio_p != "Toate":
        lista_vizibila = [r for r in lista_vizibila if normalizeaza_prioritate_piesa(r.get("prioritate_piesa")) == sel_prio_p]
    if sel_stare_p != "Toate active":
        lista_vizibila = [r for r in lista_vizibila if _normalizeaza_stare_comanda(r.get("status_comanda")) == sel_stare_p]
    if cautare_p:
        lista_vizibila = [
            r for r in lista_vizibila
            if cautare_p in str(r.get("denumire_piesa") or "").lower()
            or cautare_p in str(r.get("cod_producator") or "").lower()
            or cautare_p in str(r.get("furnizor_piesa") or "").lower()
        ]

    if not lista_vizibila:
        st.success("✅ Nu mai sunt piese active pentru filtrele alese.")
        return

    df_p_init = pd.DataFrame([
        {
            "id": int(r["id"]),
            "Prioritate": normalizeaza_prioritate_piesa(r.get("prioritate_piesa")),
            "Stare": _normalizeaza_stare_comanda(r.get("status_comanda")),
            "Client": str(r.get("firma_client") or ""),
            "Piesă": (
                f"{str(r.get('denumire_piesa') or '')}"
                + (f" [{str(r.get('cod_producator') or '').strip()}]" if str(r.get("cod_producator") or "").strip() else "")
            ),
            "Cant.": _safe_float(r.get("cantitate"), 1.0),
            "Furnizor": str(r.get("furnizor_piesa") or "").strip() or "Fără furnizor",
            "Observații": str(r.get("observatii") or ""),
            "Ofertată": False,
        }
        for r in lista_vizibila
    ])

    st.session_state.setdefault("dash_prio_editor_rev", 0)
    editor_prio_key = f"dash_editor_piese_prioritare_v{st.session_state['dash_prio_editor_rev']}"

    edited_p = st.data_editor(
        df_p_init,
        key=editor_prio_key,
        hide_index=True,
        num_rows="fixed",
        use_container_width=True,
        disabled=["id", "Client", "Piesă", "Cant.", "Furnizor"],
        column_config={
            "id": None,
            "Prioritate": st.column_config.SelectboxColumn("Prioritate", options=OPTIUNI_PRIORITATE_PIESA, required=True, width="small"),
            "Stare": st.column_config.SelectboxColumn("Stare", options=OPTIUNI_STATUS_TEREN, required=True, width="medium"),
            "Client": st.column_config.TextColumn("Client", width="medium"),
            "Piesă": st.column_config.TextColumn("Piesă", width="large"),
            "Cant.": st.column_config.NumberColumn("Cant.", format="%.2f", width="small"),
            "Furnizor": st.column_config.TextColumn("Furnizor", width="medium"),
            "Observații": st.column_config.TextColumn("Observații", width="medium"),
            "Ofertată": st.column_config.CheckboxColumn("📤 Ofertată", default=False, width="small"),
        },
    )

    if st.button("💾 Salvează piese client", type="primary", key="btn_dash_save_piese_prioritare"):
        df_p_final = edited_p.copy()
        state_p = st.session_state.get(editor_prio_key)
        if isinstance(state_p, dict):
            for idx_key, changes in (state_p.get("edited_rows") or {}).items():
                idx = _safe_int(idx_key)
                if idx is not None and 0 <= idx < len(df_p_final) and isinstance(changes, dict):
                    for col_name, new_val in changes.items():
                        if col_name in df_p_final.columns:
                            df_p_final.at[idx, col_name] = new_val

        orig_p_map = {
            int(r.id): (
                normalizeaza_prioritate_piesa(r.Prioritate),
                _normalizeaza_stare_comanda(r.Stare),
                str(r.Observații or "").strip(),
            )
            for r in df_p_init.itertuples(index=False)
        }

        nr_actualizate = 0
        nr_ofertate = 0
        erori_p = []

        for row in df_p_final.itertuples(index=False):
            nid = int(row.id)
            orig = orig_p_map.get(nid)
            if orig is None:
                continue

            prio_veche, stare_veche, obs_veche = orig
            prio_noua = normalizeaza_prioritate_piesa(row.Prioritate)
            stare_noua = _normalizeaza_stare_comanda(row.Stare)
            obs_noua = str(row.Observații or "").strip()
            marcat_ofertat_acum = bool(getattr(row, "Ofertată", False))

            try:
                if marcat_ofertat_acum or (stare_noua == "Ofertată" and stare_veche != "Ofertată"):
                    nota_extra = obs_noua if (obs_noua and obs_noua != obs_veche) else ""
                    NecesarPieseRepository.marcheaza_ofertat(nid, observatie_suplimentara=nota_extra)
                    nr_ofertate += 1
                    continue

                if prio_noua != prio_veche:
                    NecesarPieseRepository.update_prioritate_piesa(nid, prio_noua)
                    nr_actualizate += 1

                if stare_noua != stare_veche:
                    NecesarPieseRepository.update_status_comanda(nid, stare_noua)
                    nr_actualizate += 1

                if obs_noua != obs_veche:
                    with db_cursor() as c:
                        c.execute("UPDATE necesar_piese SET observatii = %s WHERE id = %s", (obs_noua, nid))
                    NecesarPieseRepository.get_all.clear()
                    nr_actualizate += 1
            except Exception as e:
                erori_p.append(f"#{nid} ({row.Piesă}): {e}")

        if erori_p:
            st.error("⚠️ Erori la salvare:\n" + "\n".join(erori_p))

        if nr_actualizate == 0 and nr_ofertate == 0:
            if not erori_p:
                st.info("ℹ️ Nu există modificări nesalvate.")
        else:
            _goleste_cache_piese_si_cataloage()
            st.session_state["dash_prio_editor_rev"] += 1
            st.success(f"✅ Actualizat: **{nr_ofertate}** ofertate, **{nr_actualizate}** modificări.")


def render_memento_intretinere_dashboard():
    col_z, col_info = st.columns([1.4, 3.6], vertical_alignment="bottom")
    with col_z:
        zile_avans = st.selectbox(
            "Prag scadență:",
            options=[3, 7, 14, 21, 30, 60],
            index=2,
            format_func=lambda x: f"{x} zile",
            key="dash_memento_intretinere_zile",
        )

    alerta_rows = incarca_memento_intretinere(zile_avans)
    with col_info:
        if alerta_rows:
            st.warning(
                f"⏰ **{len(alerta_rows)}** utilaje active cu întreținerea scadentă în **{zile_avans}** zile (sau depășită)."
            )
        else:
            st.success(f"✅ Nicio întreținere scadentă la utilajele active în următoarele **{zile_avans}** zile.")

    if alerta_rows:
        df_m = pd.DataFrame([
            {
                "Firmă": r.get("firma") or "Fără firmă",
                "Utilaj": r.get("utilaj") or "",
                "Scadență": str(r.get("data_scadenta") or ""),
                "Zile": int(r.get("zile_ramase") or 0),
                "Status": (
                    "🚨 Depășită"
                    if int(r.get("zile_ramase") or 0) < 0
                    else ("⚠️ Azi" if int(r.get("zile_ramase") or 0) == 0 else "🔔 În curând")
                ),
            }
            for r in alerta_rows
        ])
        st.dataframe(df_m, hide_index=True, use_container_width=True)


def _colecteaza_randuri_piese_de_comandat() -> list[dict]:
    piese_db = PieseRepository.get_all() or []
    furnizor_map: dict[str, str] = {}
    piesa_id_by_name: dict[str, int | None] = {}
    stare_catalog_by_name: dict[str, str] = {}

    for p in piese_db:
        den = str(p.get("denumire") or p.get("nume") or "").strip()
        if den:
            cheie = _norm_text(den)
            furnizor_map[cheie] = _extrage_furnizor_piesa(p)
            piesa_id_by_name[cheie] = _safe_int(p.get("id"))
            stare_catalog_by_name[cheie] = _normalizeaza_stare_comanda(p.get("stare_comandata"))

    randuri: list[dict] = []
    idx_counter = 0

    for np_row in (NecesarPieseRepository.get_all(include_ofertate=False) or []):
        den_np = str(np_row.get("denumire_piesa") or "").strip()
        if not den_np:
            continue
        cheie = _norm_text(den_np)
        furnizor_np = (
            str(np_row.get("furnizor_piesa") or "").strip()
            or furnizor_map.get(cheie, "Fără furnizor")
        )
        idx_counter += 1
        randuri.append({
            "_row_id": idx_counter,
            "_necesar_id": _safe_int(np_row.get("id")),
            "_piesa_id": _safe_int(np_row.get("piesa_id")) or piesa_id_by_name.get(cheie),
            "_sursa_tbl": "necesar_piese",
            "_sursa_rec_id": _safe_int(np_row.get("id")),
            "_json_item_idx": None,
            "Furnizor": furnizor_np,
            "Piesă": den_np,
            "Cantitate": _safe_float(np_row.get("cantitate"), 1.0),
            "Status Comandă": _normalizeaza_stare_comanda(np_row.get("status_comanda")),
            "Sursă": "Teren",
            "Firmă": str(np_row.get("firma_client") or "").strip(),
        })

    for r in (ReparatiiRepository.get_all() or []):
        if _este_stare_inchisa(r.get("stare_finala")):
            continue
        piese_raw = _parse_json_list(r.get("piese_valide") or r.get("piese_json"))
        for item_idx, item in enumerate(piese_raw):
            den_piesa = str(item.get("Piesa") or item.get("piesa") or item.get("denumire") or "").strip()
            if not den_piesa:
                continue
            tip_piesa = str(item.get("Tip") or item.get("tip") or "").strip()
            stare_item = str(item.get("stare_comandata") or item.get("Stare") or tip_piesa or "").strip()
            if (
                stare_item.lower() not in STARI_COMANDA_VALIDE_RAW
                and tip_piesa.lower() not in STARI_COMANDA_VALIDE_RAW
            ):
                continue

            cheie = _norm_text(den_piesa)
            if stare_item:
                stare_curenta = (
                    "De comandat"
                    if stare_item.lower() in ("de comandat", "necesara", "necesare")
                    else _normalizeaza_stare_comanda(stare_item)
                )
            else:
                stare_curenta = stare_catalog_by_name.get(cheie, "De comandat")

            cant = item.get("Cantitate") if item.get("Cantitate") is not None else item.get("cantitate")
            idx_counter += 1
            randuri.append({
                "_row_id": idx_counter,
                "_necesar_id": None,
                "_piesa_id": piesa_id_by_name.get(cheie),
                "_sursa_tbl": "reparatii",
                "_sursa_rec_id": _safe_int(r.get("id")),
                "_json_item_idx": item_idx,
                "Furnizor": furnizor_map.get(cheie, "Fără furnizor"),
                "Piesă": den_piesa,
                "Cantitate": _safe_float(cant, 1.0),
                "Status Comandă": stare_curenta,
                "Sursă": "Mașini",
                "Firmă": str(r.get("firma") or "").strip(),
            })

    for f_el in _incarca_fise_electronice_piese():
        comp_raw = _parse_json_list(f_el.get("componente_json"))
        for comp_idx, comp in enumerate(comp_raw):
            den_comp = str(
                comp.get("Componenta / Cod / Parametri")
                or comp.get("Componenta")
                or comp.get("piesa")
                or comp.get("denumire")
                or ""
            ).strip()
            stare_comp = str(comp.get("stare_comandata") or comp.get("Stare") or "").strip()
            if not den_comp or stare_comp.lower() not in STARI_COMANDA_VALIDE_RAW:
                continue

            cheie = _norm_text(den_comp)
            stare_curenta = (
                "De comandat"
                if stare_comp.lower() in ("de comandat", "necesara", "necesare")
                else _normalizeaza_stare_comanda(stare_comp)
            )
            idx_counter += 1
            randuri.append({
                "_row_id": idx_counter,
                "_necesar_id": None,
                "_piesa_id": piesa_id_by_name.get(cheie),
                "_sursa_tbl": "reparatii_electronice",
                "_sursa_rec_id": _safe_int(f_el.get("id")),
                "_json_item_idx": comp_idx,
                "Furnizor": furnizor_map.get(cheie, "Fără furnizor"),
                "Piesă": den_comp,
                "Cantitate": _safe_float(comp.get("Cantitate"), 1.0),
                "Status Comandă": stare_curenta,
                "Sursă": "Electronică",
                "Firmă": str(f_el.get("firma_nume") or "").strip(),
            })

    return randuri


def render_piese_de_comandat_dashboard():
    st.subheader("🛒 Piese De Comandat / Necesare & Furnizori")
    randuri = _colecteaza_randuri_piese_de_comandat()
    if not randuri:
        st.info("Nu există piese marcate ca necesare / de comandat / de căutat / de ofertat.")
        return

    df = pd.DataFrame(randuri)

    c1, c2, c3, c4 = st.columns([1.1, 1.4, 1.4, 1.5])
    with c1:
        filtru_sursa = st.selectbox("Sursă", options=["Toate", "Teren", "Mașini", "Electronică"], key="dash_piese_cmd_sursa")
    with c2:
        opt_furn = ["Toți furnizorii"] + sorted(df["Furnizor"].unique().tolist())
        filtru_furn = st.selectbox("Furnizor", options=opt_furn, key="dash_piese_cmd_furn")
    with c3:
        filtru_stare = st.selectbox("Status", options=["Toate stările"] + OPTIUNI_STARE_COMANDA, key="dash_piese_cmd_stare")
    with c4:
        cautare_piesa = st.text_input("Caută piesă", placeholder="cod / denumire...", key="dash_piese_cmd_cautare").strip().lower()

    df_f = df
    if filtru_sursa != "Toate":
        df_f = df_f[df_f["Sursă"] == filtru_sursa]
    if filtru_furn != "Toți furnizorii":
        df_f = df_f[df_f["Furnizor"] == filtru_furn]
    if filtru_stare != "Toate stările":
        df_f = df_f[df_f["Status Comandă"] == filtru_stare]
    if cautare_piesa:
        df_f = df_f[df_f["Piesă"].str.lower().str.contains(re.escape(cautare_piesa), na=False)]

    if df_f.empty:
        st.info("Nu există piese care să corespundă filtrelor selectate.")
        return

    cols_afis = ["_row_id", "Furnizor", "Piesă", "Cantitate", "Status Comandă", "Sursă", "Firmă"]
    df_editor_init = df_f[cols_afis].reset_index(drop=True)

    st.session_state.setdefault("dash_piese_editor_rev", 0)
    editor_dash_key = f"dash_editor_stare_piese_v{st.session_state['dash_piese_editor_rev']}"

    edited_df = st.data_editor(
        df_editor_init,
        key=editor_dash_key,
        hide_index=True,
        num_rows="fixed",
        use_container_width=True,
        disabled=["_row_id", "Furnizor", "Piesă", "Cantitate", "Sursă", "Firmă"],
        column_config={
            "_row_id": None,
            "Furnizor": st.column_config.TextColumn("Furnizor", width="medium"),
            "Piesă": st.column_config.TextColumn("Piesă", width="large"),
            "Cantitate": st.column_config.NumberColumn("Cant.", format="%.2f", width="small"),
            "Status Comandă": st.column_config.SelectboxColumn("Status Comandă", options=OPTIUNI_STARE_COMANDA, required=True, width="medium"),
            "Sursă": st.column_config.TextColumn("Sursă", width="small"),
            "Firmă": st.column_config.TextColumn("Firmă", width="medium"),
        },
    )

    if st.button("💾 Actualizează stările din tabel", type="primary", key="btn_dash_update_stare_piese"):
        df_final = edited_df.copy()
        if "Status Comandă" in df_final.columns:
            df_final["Status Comandă"] = df_final["Status Comandă"].astype(object)

        state_ed = st.session_state.get(editor_dash_key)
        if isinstance(state_ed, dict):
            for idx_key, changes in (state_ed.get("edited_rows") or {}).items():
                idx = _safe_int(idx_key)
                if idx is not None and 0 <= idx < len(df_final) and isinstance(changes, dict):
                    for col_name, new_val in changes.items():
                        if col_name in df_final.columns:
                            df_final.at[idx, col_name] = (
                                _normalizeaza_stare_comanda(new_val) if col_name == "Status Comandă" else new_val
                            )

        meta_map = {
            int(r["_row_id"]): {
                "_necesar_id": _safe_int(r.get("_necesar_id")),
                "_piesa_id": _safe_int(r.get("_piesa_id")),
                "_sursa_tbl": str(r.get("_sursa_tbl") or "").strip(),
                "_sursa_rec_id": _safe_int(r.get("_sursa_rec_id")),
                "_json_item_idx": _safe_int(r.get("_json_item_idx")),
            }
            for r in df_f.to_dict(orient="records")
        }

        orig_map = {
            int(r["_row_id"]): _normalizeaza_stare_comanda(r["Status Comandă"])
            for r in df_editor_init.to_dict(orient="records")
        }

        nr_mod = 0
        erori_salvare: list[str] = []

        for row in df_final.to_dict(orient="records"):
            rid = int(row["_row_id"])
            stare_noua = _normalizeaza_stare_comanda(row.get("Status Comandă"))
            stare_veche = orig_map.get(rid)
            if stare_veche == stare_noua:
                continue

            meta = meta_map.get(rid) or {}
            salvat_ceva = False
            sursa_tbl = meta.get("_sursa_tbl") or ""
            denumire_piesa = str(row.get("Piesă") or "")

            necesar_id = meta.get("_necesar_id")
            if sursa_tbl == "necesar_piese" and necesar_id is not None:
                try:
                    NecesarPieseRepository.update_status_comanda(necesar_id, stare_noua)
                    salvat_ceva = True
                except Exception as e:
                    erori_salvare.append(f"Necesar #{necesar_id} ({denumire_piesa}): {e}")

            piesa_id = meta.get("_piesa_id")
            if sursa_tbl != "necesar_piese" and piesa_id is not None:
                try:
                    PieseRepository.update_stare_comandata(piesa_id, stare_noua)
                    salvat_ceva = True
                except Exception as e:
                    erori_salvare.append(f"Piesa #{piesa_id} ({denumire_piesa}): {e}")

            sursa_rec_id = meta.get("_sursa_rec_id")
            if sursa_tbl in ("reparatii", "reparatii_electronice") and sursa_rec_id is not None:
                try:
                    if _actualizeaza_stare_in_raport_json(
                        sursa_tbl,
                        sursa_rec_id,
                        denumire_piesa,
                        stare_noua,
                        item_idx=meta.get("_json_item_idx"),
                    ):
                        salvat_ceva = True
                except Exception as e:
                    erori_salvare.append(f"{sursa_tbl} #{sursa_rec_id} ({denumire_piesa}): {e}")

            if salvat_ceva:
                nr_mod += 1

        if erori_salvare:
            st.error("⚠️ Erori la salvare:\n" + "\n".join(erori_salvare))

        if nr_mod == 0:
            if not erori_salvare:
                st.info("ℹ️ Nu există modificări nesalvate.")
        else:
            _goleste_cache_piese_si_cataloage()
            st.session_state["dash_piese_editor_rev"] += 1
            st.success(f"✅ Stări actualizate pentru **{nr_mod}** poziții.")


def _comuta_sectiune_activa(nume_sectiune: str):
    curenta = st.session_state.get("dash_sectiune_activa")
    st.session_state["dash_sectiune_activa"] = None if curenta == nume_sectiune else nume_sectiune


def _ascunde_sectiune_activa():
    st.session_state["dash_sectiune_activa"] = None


def render_dashboard():
    if not st.session_state.get("dash_auto_sync_done", False):
        try:
            rez_sync = _executa_update_automat_db_sesiune()
            st.session_state["dash_auto_sync_done"] = True
            if rez_sync.get("adaugate_catalog", 0) > 0:
                st.toast(f"🔄 Sincronizate automat {rez_sync['adaugate_catalog']} piese noi în catalog.")
        except Exception as exc:
            st.session_state["dash_auto_sync_done"] = True
            st.warning(f"⚠️ Actualizarea automată a întâmpinat o problemă: {exc}")

    # 1. PRIMA VEDERE: Urgențele zilei + introducere rapidă piesă / notiță
    render_panou_urgent_azi_si_introducere_rapida()

    # 2. Indicatori compacți pe un singur rând
    kpi_res, masini_rep_res, el_rep_res, top_def, top_cli, top_ut = incarca_date_dashboard()

    interventii_luna = int(kpi_res.get("interventii") or 0)
    ore_lucrate = round(_safe_float(kpi_res.get("minute"), 0.0) / 60.0, 1)
    clienti_activi = int(kpi_res.get("clienti") or 0)
    utilaje_active = int(kpi_res.get("utilaje") or 0)
    utilaje_oprite = int(kpi_res.get("utilaje_oprite") or 0)
    utilaje_supr = int(kpi_res.get("utilaje_supraveghere") or 0)

    c1, c2, c3, c4, c5, c6, c_ref = st.columns([1, 1, 1, 1, 1, 1, 0.45], vertical_alignment="center")
    c1.metric("🔧 Intervenții", interventii_luna)
    c2.metric("⏱ Ore", ore_lucrate)
    c3.metric("🏢 Clienți", clienti_activi)
    c4.metric("⚙️ Active", utilaje_active)
    c5.metric("🚨 Oprite", utilaje_oprite)
    c6.metric("👀 Supraveghere", utilaje_supr)
    with c_ref:
        if st.button("🔄", help="Reîmprospătează datele", use_container_width=True, key="btn_dash_refresh_unic"):
            _goleste_toate_cache_dashboard()
            st.session_state["dash_auto_sync_done"] = False
            st.rerun()

    # 3. Filtre rapide pe stări utilaje
    st.session_state.setdefault("dash_sectiune_activa", None)
    sectiune_activa = st.session_state.get("dash_sectiune_activa")

    b1, b2, b3, b4, b5 = st.columns([1.35, 1.5, 1.35, 1.4, 0.8])
    with b1:
        st.button(
            "🛑 Utilaje oprite",
            use_container_width=True,
            type="primary" if sectiune_activa == "utilaje_oprite" else "secondary",
            key="btn_dash_utilaje_oprite",
            on_click=_comuta_sectiune_activa,
            args=("utilaje_oprite",),
        )
    with b2:
        st.button(
            "👀 Sub supraveghere",
            use_container_width=True,
            type="primary" if sectiune_activa == "sub_supraveghere" else "secondary",
            key="btn_dash_sub_supraveghere",
            on_click=_comuta_sectiune_activa,
            args=("sub_supraveghere",),
        )
    with b3:
        st.button(
            "💤 Clienți inactivi",
            use_container_width=True,
            type="primary" if sectiune_activa == "clienti_inactivi" else "secondary",
            key="btn_dash_clienti_inactivi",
            on_click=_comuta_sectiune_activa,
            args=("clienti_inactivi",),
        )
    with b4:
        st.button(
            "🔒 Mașini închise",
            use_container_width=True,
            type="primary" if sectiune_activa == "masini_inchise" else "secondary",
            key="btn_dash_masini_inchise",
            on_click=_comuta_sectiune_activa,
            args=("masini_inchise",),
        )
    with b5:
        if sectiune_activa is not None:
            st.button(
                "✖ Ascunde",
                use_container_width=True,
                key="btn_dash_ascunde",
                on_click=_ascunde_sectiune_activa,
            )

    if sectiune_activa == "utilaje_oprite":
        with st.container(border=True):
            date_oprite = incarca_utilaje_dupa_stare("oprite")
            if date_oprite:
                _randare_lista_utilaje_stare(date_oprite, este_supraveghere=False)
            else:
                st.info("Nu există utilaje oprite în acest moment.")
    elif sectiune_activa == "sub_supraveghere":
        with st.container(border=True):
            date_supr = incarca_utilaje_dupa_stare("supraveghere")
            if date_supr:
                _randare_lista_utilaje_stare(date_supr, este_supraveghere=True)
            else:
                st.info("Nu există utilaje sub supraveghere.")
    elif sectiune_activa == "clienti_inactivi":
        with st.container(border=True):
            zile_prag = st.selectbox(
                "Fără intervenții de cel puțin:",
                options=[30, 60, 90, 180],
                index=2,
                format_func=lambda x: f"{x} zile",
                key="sel_zile_clienti_inactivi",
            )
            date_inactivi = incarca_clienti_inactivi(zile_prag)
            if date_inactivi:
                st.dataframe(pd.DataFrame(date_inactivi), use_container_width=True, hide_index=True)
            else:
                st.info(f"Nu există clienți inactivi în ultimele {zile_prag} de zile.")
    elif sectiune_activa == "masini_inchise":
        with st.container(border=True):
            st.caption("Utilajele marcate ca **Închisă** sunt excluse din alerte și KPI-urile active. Le poți redeschide aici oricând.")
            date_inchise = incarca_utilaje_dupa_stare("inchise")
            _randare_lista_utilaje_inchise(date_inchise)

    # 4. Restul fluxurilor (birou, căutare notițe, comenzi, analiză) separate în tab-uri
    tab_birou_piese, tab_notite, tab_comenzi, tab_analiza = st.tabs([
        "🎯 Piese Client (Birou)",
        "📋 Notițe (Căutare)",
        "🛒 Comenzi & Furnizori",
        "📊 Întrețineri & Analiză",
    ])

    with tab_birou_piese:
        render_piese_client_birou()

    with tab_notite:
        render_notite_vizita_tab_complet()

    with tab_comenzi:
        render_piese_de_comandat_dashboard()

    with tab_analiza:
        reusite_masini = int(masini_rep_res.get("reusite_masini_rep") or 0)
        total_masini = int(masini_rep_res.get("total_masini_rep") or 0)
        pct_masini = f"{round((reusite_masini / total_masini) * 100)}%" if total_masini > 0 else "0%"

        reusite_el = int(el_rep_res.get("reusite_el_rep") or 0)
        total_el = int(el_rep_res.get("total_el_rep") or 0)
        pct_el = f"{round((reusite_el / total_el) * 100)}%" if total_el > 0 else "0%"

        m_r1, m_r2 = st.columns(2)
        m_r1.metric("⚙️ Reparații Mașini Reușite", f"{reusite_masini} / {total_masini}", delta=pct_masini)
        m_r2.metric("⚡ Reparații Electronice Reușite", f"{reusite_el} / {total_el}", delta=pct_el)

        st.markdown("---")
        st.subheader("📅 Întrețineri Scadente")
        render_memento_intretinere_dashboard()

        st.markdown("---")
        st.subheader("⚠️ Defecte Recurente")
        f_col1, f_col2, f_col3 = st.columns(3)
        with f_col1:
            zile_defecte = st.selectbox(
                "Perioadă:",
                options=[30, 60, 90, 180, 365, 730, 1095],
                index=3,
                format_func=lambda x: f"Ultimele {x} zile",
                key="dash_defecte_recurente_zile",
            )

        def_rec_toate = incarca_defecte_recurente(zile_defecte)
        firme_disp = ["Toate firmele"] + sorted({d["firma"] for d in def_rec_toate if d.get("firma")})
        with f_col2:
            firma_sel = st.selectbox("Firmă:", options=firme_disp, key="dash_defecte_recurente_firma")

        masini_disp = ["Toate mașinile"] + sorted({
            d["masina"]
            for d in def_rec_toate
            if d.get("masina") and (firma_sel == "Toate firmele" or d.get("firma") == firma_sel)
        })
        with f_col3:
            masina_sel = st.selectbox("Mașină:", options=masini_disp, key="dash_defecte_recurente_masina")

        def_rec_filtrate = [
            d
            for d in def_rec_toate
            if (firma_sel == "Toate firmele" or d.get("firma") == firma_sel)
            and (masina_sel == "Toate mașinile" or d.get("masina") == masina_sel)
        ]

        if def_rec_filtrate:
            for d in def_rec_filtrate:
                st.warning(
                    f"⚠️ **{d['firma']} — {d['masina']}**  \n"
                    f"Defect: {d['defect']} • Apariții: **{d['repetitii']}**"
                )
        else:
            st.success(f"Nu există defecte recurente în ultimele {zile_defecte} zile pentru filtrele selectate.")

        st.markdown("---")
        if top_def:
            fig_defecte = px.bar(pd.DataFrame(top_def), x="aparitii", y="defect", orientation="h", title="Top 10 Defecte")
            st.plotly_chart(fig_defecte, use_container_width=True, key="grafic_top_defecte_dashboard")

        col1, col2 = st.columns(2)
        with col1:
            if top_cli:
                fig_clienti = px.bar(
                    pd.DataFrame(top_cli),
                    x="interventii",
                    y="firma",
                    orientation="h",
                    title="Top Clienți după număr intervenții",
                )
                st.plotly_chart(fig_clienti, use_container_width=True, key="grafic_top_clienti_dashboard")
        with col2:
            if top_ut:
                fig_utilaje = px.bar(
                    pd.DataFrame(top_ut),
                    x="masina",
                    y="interventii",
                    title="Top Utilaje după număr intervenții",
                )
                st.plotly_chart(fig_utilaje, use_container_width=True, key="grafic_top_utilaje_dashboard")