# --------------------------------
# -----piese_repository.py--------
# --------------------------------

import logging
import re
import unicodedata
from typing import Any, Iterable, Optional
import streamlit as st
from config import db_cursor
from repositories.base_repository import BaseRepository

logger = logging.getLogger("NexIndCMMS.PieseRepository")

OPTIUNI_STARE_COMANDA = [
    "De căutat",
    "De ofertat",
    "De comandat",
    "Comandată",
    "Ofertată",
    "În așteptare",
    "Anulată",
]

VALUTE_PERMISE = ("RON", "EUR", "USD")

_MAPA_STARI = {
    "de cautat": "De căutat",
    "de căutat": "De căutat",
    "de ofertat": "De ofertat",
    "ofertare": "De ofertat",
    "de comandat": "De comandat",
    "necesara": "De comandat",
    "necesare": "De comandat",
    "comandat": "Comandată",
    "comandata": "Comandată",
    "comandată": "Comandată",
    "ofertat": "Ofertată",
    "ofertata": "Ofertată",
    "ofertată": "Ofertată",
    "in asteptare": "În așteptare",
    "în așteptare": "În așteptare",
    "anulata": "Anulată",
    "anulată": "Anulată",
}


def normalizeaza_text_compact(val: Any, default: str = "") -> str:
    if val is None:
        return default
    txt = " ".join(str(val).strip().split())
    return txt if txt else default


def normalizeaza_cuvinte_incrucisate(val: Any) -> str:
    """Normalizează textul și sortează cuvintele pentru a prinde duplicatele cu ordine diferită."""
    txt = normalizeaza_text_compact(val)
    if not txt:
        return ""
    fara_diacritice = "".join(
        ch for ch in unicodedata.normalize("NFD", txt.lower())
        if unicodedata.category(ch) != "Mn"
    )
    curat = re.sub(r"[^a-z0-9]+", " ", fara_diacritice).strip()
    if not curat:
        return ""
    tokens = sorted(set(curat.split()))
    return " ".join(tokens)


def normalizeaza_cheie_piesa(
    denumire: Any,
    cod_producator: Any = "",
    masina_montaj: Any = "General",
) -> tuple[str, str, str]:
    return (
        normalizeaza_text_compact(denumire).lower(),
        normalizeaza_text_compact(cod_producator).lower(),
        (normalizeaza_text_compact(masina_montaj) or "General").lower(),
    )


def _normalizeaza_stare_comanda(val: Any, fallback: str = "De căutat") -> str:
    s = normalizeaza_text_compact(val).lower()
    if s in _MAPA_STARI:
        return _MAPA_STARI[s]
    fb = normalizeaza_text_compact(fallback).lower()
    return _MAPA_STARI.get(fb, "De căutat")


def _normalizeaza_valuta(val: Any, fallback: str = "RON") -> str:
    v = normalizeaza_text_compact(val).upper()
    if v in VALUTE_PERMISE:
        return v
    fb = normalizeaza_text_compact(fallback).upper()
    return fb if fb in VALUTE_PERMISE else "RON"


def _normalizeaza_pret(val: Any, fallback: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return fallback
    try:
        num = float(str(val).strip().replace(",", "."))
        return round(num, 2) if num >= 0 else fallback
    except (TypeError, ValueError):
        return fallback


def _normalizeaza_stoc(val: Any, fallback: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return fallback
    try:
        num = float(str(val).strip().replace(",", "."))
        return round(num, 2)
    except (TypeError, ValueError):
        return fallback


@st.cache_resource
def _asigura_coloane_piese_once() -> bool:
    ddl_si_indexuri = """
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS termen_livrare VARCHAR(100) DEFAULT '1';
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS stare_comandata VARCHAR(50) DEFAULT 'De căutat';
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS furnizor VARCHAR(255) DEFAULT '';
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS locatie_stoc VARCHAR(255) DEFAULT '';
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS stoc_curent DOUBLE PRECISION DEFAULT 0.0;
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS cod_bare VARCHAR(120) DEFAULT '';
        ALTER TABLE piese ADD COLUMN IF NOT EXISTS actualizat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP;

        WITH duplicate_piese AS (
            SELECT
                id,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(denumire, '')), '\\s+', ' ', 'g')),
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(cod_producator, '')), '\\s+', ' ', 'g')),
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(masina_montaj, 'General')), '\\s+', ' ', 'g'))
                    ORDER BY id ASC
                ) AS rn
            FROM piese
            WHERE TRIM(COALESCE(denumire, '')) <> ''
        )
        DELETE FROM piese
        WHERE id IN (SELECT id FROM duplicate_piese WHERE rn > 1);

        CREATE INDEX IF NOT EXISTS idx_piese_denumire ON piese (denumire);
        CREATE INDEX IF NOT EXISTS idx_piese_cod_producator ON piese (cod_producator);
        CREATE INDEX IF NOT EXISTS idx_piese_stare_comandata ON piese (stare_comandata);
        CREATE INDEX IF NOT EXISTS idx_piese_cod_bare ON piese (cod_bare);

        CREATE UNIQUE INDEX IF NOT EXISTS uq_piese_den_cod_masina_norm
        ON piese (
            LOWER(REGEXP_REPLACE(TRIM(COALESCE(denumire, '')), '\\s+', ' ', 'g')),
            LOWER(REGEXP_REPLACE(TRIM(COALESCE(cod_producator, '')), '\\s+', ' ', 'g')),
            LOWER(REGEXP_REPLACE(TRIM(COALESCE(masina_montaj, 'General')), '\\s+', ' ', 'g'))
        );
    """
    with db_cursor() as cur:
        cur.execute(ddl_si_indexuri)
    return True


class PieseRepository(BaseRepository):
    @staticmethod
    def _asigura_coloane_piese():
        _asigura_coloane_piese_once()

    @classmethod
    def _goleste_cache_piese(cls):
        if hasattr(cls.get_all, "clear"):
            cls.get_all.clear()
        if hasattr(cls.get_filtrate, "clear"):
            cls.get_filtrate.clear()

    @staticmethod
    def _pregateste_payload(data: dict[str, Any]) -> tuple[Any, ...]:
        den = normalizeaza_text_compact(data.get("denumire"))
        if not den:
            raise ValueError("Denumirea piesei este obligatorie.")
        cod_prod = normalizeaza_text_compact(data.get("cod_producator"))
        cod_com = normalizeaza_text_compact(data.get("cod_comercial")) or cod_prod
        masina_val = normalizeaza_text_compact(data.get("masina_montaj")) or "General"
        subansamblu = normalizeaza_text_compact(data.get("subansamblu"))
        parametri = normalizeaza_text_compact(data.get("parametri"))
        pret = _normalizeaza_pret(data.get("pret_achizitie"), 0.0)
        valuta = _normalizeaza_valuta(data.get("valuta_achizitie"), "RON")
        furnizor = normalizeaza_text_compact(data.get("furnizor"))
        locatie = normalizeaza_text_compact(data.get("locatie_stoc"))
        cod_bare = normalizeaza_text_compact(data.get("cod_bare"))
        stoc_curent = _normalizeaza_stoc(data.get("stoc_curent"), 0.0)
        link_furn = normalizeaza_text_compact(data.get("link_furnizor"))
        termen = normalizeaza_text_compact(data.get("termen_livrare")) or "1"
        stare_cmd = _normalizeaza_stare_comanda(data.get("stare_comandata"))

        return (
            den,
            cod_prod,
            cod_com,
            masina_val,
            subansamblu,
            parametri,
            pret,
            valuta,
            furnizor,
            locatie,
            cod_bare,
            stoc_curent,
            link_furn,
            termen,
            stare_cmd,
        )

    @classmethod
    def gaseste_posibile_duplicate(
        cls,
        denumire: str,
        parametri: str = "",
        masina_montaj: str = "",
        limita: int = 5,
    ) -> list[dict[str, Any]]:
        """Caută piese existente care seamănă după cuvinte încrucișate / parametri."""
        toate = cls.get_all() or []
        cuv_target = normalizeaza_cuvinte_incrucisate(f"{denumire} {parametri}")
        tokens_target = set(cuv_target.split())
        if not tokens_target:
            return []

        masina_low = normalizeaza_text_compact(masina_montaj).lower()
        rezultate: list[tuple[float, dict[str, Any]]] = []

        for p in toate:
            if not isinstance(p, dict):
                continue
            cuv_p = normalizeaza_cuvinte_incrucisate(
                f"{p.get('denumire') or ''} {p.get('parametri') or ''} {p.get('cod_producator') or ''}"
            )
            tokens_p = set(cuv_p.split())
            if not tokens_p:
                continue
            comune = len(tokens_target & tokens_p)
            if comune == 0:
                continue
            scor = comune / max(1, min(len(tokens_target), len(tokens_p)))
            if cuv_target == cuv_p:
                scor += 2.0
            if masina_low and masina_low in str(p.get("masina_montaj") or "").lower():
                scor += 0.25
            if scor >= 0.65:
                rezultate.append((scor, p))

        rezultate.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in rezultate[:limita]]

    @classmethod
    @st.cache_data(ttl=300)
    def get_all(cls_or_self=None):
        cls = cls_or_self if isinstance(cls_or_self, type) else PieseRepository
        cls._asigura_coloane_piese()
        query = """
            SELECT id, denumire, cod_producator, cod_comercial, masina_montaj,
                   subansamblu, parametri, pret_achizitie,
                   COALESCE(NULLIF(TRIM(valuta_achizitie), ''), 'RON') AS valuta_achizitie,
                   COALESCE(TRIM(furnizor), '') AS furnizor,
                   COALESCE(TRIM(locatie_stoc), '') AS locatie_stoc,
                   COALESCE(TRIM(cod_bare), '') AS cod_bare,
                   COALESCE(stoc_curent, 0.0) AS stoc_curent,
                   link_furnizor, COALESCE(termen_livrare, '1') AS termen_livrare,
                   COALESCE(NULLIF(TRIM(stare_comandata), ''), 'De căutat') AS stare_comandata
            FROM piese
            ORDER BY denumire
        """
        rows = cls().fetch_all(query) or []
        for r in rows:
            r["stare_comandata"] = _normalizeaza_stare_comanda(r.get("stare_comandata"))
            r["valuta_achizitie"] = _normalizeaza_valuta(r.get("valuta_achizitie"))
            r["stoc_curent"] = _normalizeaza_stoc(r.get("stoc_curent"), 0.0)
        return rows

    @classmethod
    @st.cache_data(ttl=180)
    def get_filtrate(cls_or_self, select_masina_unica: str):
        cls = cls_or_self if isinstance(cls_or_self, type) else PieseRepository
        cls._asigura_coloane_piese()
        if select_masina_unica != "Toate mașinile / General":
            query = """
                SELECT id, denumire, cod_producator, cod_comercial, masina_montaj,
                       subansamblu, parametri, pret_achizitie,
                       COALESCE(NULLIF(TRIM(valuta_achizitie), ''), 'RON') AS valuta_achizitie,
                       COALESCE(TRIM(furnizor), '') AS furnizor,
                       COALESCE(TRIM(locatie_stoc), '') AS locatie_stoc,
                       COALESCE(TRIM(cod_bare), '') AS cod_bare,
                       COALESCE(stoc_curent, 0.0) AS stoc_curent,
                       link_furnizor, COALESCE(termen_livrare, '1') AS termen_livrare,
                       COALESCE(NULLIF(TRIM(stare_comandata), ''), 'De căutat') AS stare_comandata
                FROM piese
                WHERE LOWER(TRIM(masina_montaj)) LIKE LOWER(%s)
                   OR LOWER(masina_montaj) LIKE LOWER(%s)
                   OR LOWER(masina_montaj) LIKE LOWER(%s)
                   OR LOWER(TRIM(masina_montaj)) = 'general'
                   OR masina_montaj = ''
                   OR masina_montaj IS NULL
                ORDER BY denumire
            """
            params = (
                f"%{select_masina_unica.strip()}%",
                f"{select_masina_unica.strip()},%",
                f"%, {select_masina_unica.strip()}%",
            )
            rows = cls().fetch_all(query, params) or []
            for r in rows:
                r["stare_comandata"] = _normalizeaza_stare_comanda(r.get("stare_comandata"))
                r["valuta_achizitie"] = _normalizeaza_valuta(r.get("valuta_achizitie"))
                r["stoc_curent"] = _normalizeaza_stoc(r.get("stoc_curent"), 0.0)
            return rows
        return cls.get_all()

    @classmethod
    def insert(cls, data: dict):
        cls._asigura_coloane_piese()
        params = cls._pregateste_payload(data)
        query = """
            INSERT INTO piese (
                denumire, cod_producator, cod_comercial, masina_montaj,
                subansamblu, parametri, pret_achizitie, valuta_achizitie,
                furnizor, locatie_stoc, cod_bare, stoc_curent,
                link_furnizor, termen_livrare, stare_comandata,
                actualizat_la
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(denumire, '')), '\\s+', ' ', 'g')),
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(cod_producator, '')), '\\s+', ' ', 'g')),
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(masina_montaj, 'General')), '\\s+', ' ', 'g'))
            )
            DO UPDATE SET
                cod_comercial = COALESCE(NULLIF(EXCLUDED.cod_comercial, ''), piese.cod_comercial),
                subansamblu = COALESCE(NULLIF(EXCLUDED.subansamblu, ''), piese.subansamblu),
                parametri = COALESCE(NULLIF(EXCLUDED.parametri, ''), piese.parametri),
                pret_achizitie = CASE WHEN EXCLUDED.pret_achizitie > 0 THEN EXCLUDED.pret_achizitie ELSE piese.pret_achizitie END,
                valuta_achizitie = COALESCE(NULLIF(EXCLUDED.valuta_achizitie, ''), piese.valuta_achizitie),
                furnizor = COALESCE(NULLIF(EXCLUDED.furnizor, ''), piese.furnizor),
                locatie_stoc = COALESCE(NULLIF(EXCLUDED.locatie_stoc, ''), piese.locatie_stoc),
                cod_bare = COALESCE(NULLIF(EXCLUDED.cod_bare, ''), piese.cod_bare),
                stoc_curent = COALESCE(EXCLUDED.stoc_curent, piese.stoc_curent),
                link_furnizor = COALESCE(NULLIF(EXCLUDED.link_furnizor, ''), piese.link_furnizor),
                actualizat_la = CURRENT_TIMESTAMP
        """
        cls().execute(query, params)
        cls._goleste_cache_piese()
        logger.info(f"Piesă salvată/deduplicată: {params[0]} ({params[3]}, {params[7]})")

    @classmethod
    def upsert_batch(cls, items: Iterable[dict[str, Any]]) -> int:
        cls._asigura_coloane_piese()
        batch_params: list[tuple[Any, ...]] = []
        for item in items:
            if not isinstance(item, dict) or not normalizeaza_text_compact(item.get("denumire")):
                continue
            batch_params.append(cls._pregateste_payload(item))

        if not batch_params:
            return 0

        query = """
            INSERT INTO piese (
                denumire, cod_producator, cod_comercial, masina_montaj,
                subansamblu, parametri, pret_achizitie, valuta_achizitie,
                furnizor, locatie_stoc, cod_bare, stoc_curent,
                link_furnizor, termen_livrare, stare_comandata,
                actualizat_la
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(denumire, '')), '\\s+', ' ', 'g')),
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(cod_producator, '')), '\\s+', ' ', 'g')),
                LOWER(REGEXP_REPLACE(TRIM(COALESCE(masina_montaj, 'General')), '\\s+', ' ', 'g'))
            )
            DO NOTHING
        """
        with db_cursor() as cur:
            cur.executemany(query, batch_params)
            inserted_cnt = cur.rowcount or 0

        if inserted_cnt > 0:
            cls._goleste_cache_piese()
        return inserted_cnt

    @classmethod
    def update(cls, piesa_id: int, data: dict):
        cls._asigura_coloane_piese()
        params = cls._pregateste_payload(data)
        query = """
            UPDATE piese
            SET denumire=%s, cod_producator=%s, cod_comercial=%s, masina_montaj=%s,
                subansamblu=%s, parametri=%s, pret_achizitie=%s, valuta_achizitie=%s,
                furnizor=%s, locatie_stoc=%s, cod_bare=%s, stoc_curent=%s,
                link_furnizor=%s, termen_livrare=%s, stare_comandata=%s,
                actualizat_la=CURRENT_TIMESTAMP
            WHERE id=%s
        """
        cls().execute(query, (*params, int(piesa_id)))
        cls._goleste_cache_piese()
        logger.info(f"Piesa #{piesa_id} actualizată.")

    @classmethod
    def ajusteaza_stoc_si_trigger_comanda(
        cls,
        denumire_piesa: str,
        delta_stoc: float,
        *,
        furnizor: str = "",
        masina_montaj: str = "General",
        parametri: str = "",
        marcheaza_de_comandat_la_minus: bool = True,
    ) -> tuple[float, bool]:
        """Ajustează stocul (permite valori negative) și setează 'De comandat' când stocul devine < 0."""
        cls._asigura_coloane_piese()
        den_clean = normalizeaza_text_compact(denumire_piesa)
        if not den_clean:
            return 0.0, False

        delta_val = _normalizeaza_stoc(delta_stoc, 0.0)
        furn_clean = normalizeaza_text_compact(furnizor)
        masina_clean = normalizeaza_text_compact(masina_montaj) or "General"
        param_clean = normalizeaza_text_compact(parametri)

        stoc_nou = 0.0
        trigger_comanda = False

        with db_cursor() as cur:
            cur.execute(
                """
                SELECT id, COALESCE(stoc_curent, 0.0) AS stoc_curent, COALESCE(furnizor, '') AS furnizor
                FROM piese
                WHERE LOWER(TRIM(denumire)) = LOWER(%s)
                ORDER BY id ASC
                LIMIT 1
                """,
                (den_clean,),
            )
            row = cur.fetchone()
            if row:
                rec = row if isinstance(row, dict) else dict(row)
                pid = int(rec["id"])
                stoc_vechi = _normalizeaza_stoc(rec.get("stoc_curent"), 0.0)
                stoc_nou = round(stoc_vechi + delta_val, 2)
                trigger_comanda = bool(marcheaza_de_comandat_la_minus and stoc_nou < 0)

                if trigger_comanda:
                    cur.execute(
                        """
                        UPDATE piese
                        SET stoc_curent = %s,
                            stare_comandata = 'De comandat',
                            furnizor = CASE WHEN TRIM(COALESCE(furnizor, '')) = '' AND %s <> '' THEN %s ELSE furnizor END,
                            actualizat_la = CURRENT_TIMESTAMP
                        WHERE id = %s
                        """,
                        (stoc_nou, furn_clean, furn_clean, pid),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE piese
                        SET stoc_curent = %s,
                            furnizor = CASE WHEN TRIM(COALESCE(furnizor, '')) = '' AND %s <> '' THEN %s ELSE furnizor END,
                            actualizat_la = CURRENT_TIMESTAMP
                        WHERE id = %s
                        """,
                        (stoc_nou, furn_clean, furn_clean, pid),
                    )
            else:
                stoc_nou = round(delta_val, 2)
                trigger_comanda = bool(marcheaza_de_comandat_la_minus and stoc_nou < 0)
                stare_init = "De comandat" if trigger_comanda else "De căutat"
                cur.execute(
                    """
                    INSERT INTO piese (
                        denumire, cod_producator, cod_comercial, masina_montaj,
                        subansamblu, parametri, pret_achizitie, valuta_achizitie,
                        furnizor, locatie_stoc, cod_bare, stoc_curent,
                        link_furnizor, termen_livrare, stare_comandata, actualizat_la
                    )
                    VALUES (%s, '', '', %s, '', %s, 0.0, 'RON', %s, '', '', %s, '', '1', %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(denumire, '')), '\\s+', ' ', 'g')),
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(cod_producator, '')), '\\s+', ' ', 'g')),
                        LOWER(REGEXP_REPLACE(TRIM(COALESCE(masina_montaj, 'General')), '\\s+', ' ', 'g'))
                    )
                    DO UPDATE SET
                        stoc_curent = COALESCE(piese.stoc_curent, 0.0) + EXCLUDED.stoc_curent,
                        stare_comandata = CASE
                            WHEN (COALESCE(piese.stoc_curent, 0.0) + EXCLUDED.stoc_curent) < 0 THEN 'De comandat'
                            ELSE piese.stare_comandata
                        END,
                        actualizat_la = CURRENT_TIMESTAMP
                    """,
                    (den_clean, masina_clean, param_clean, furn_clean, stoc_nou, stare_init),
                )

        cls._goleste_cache_piese()
        return stoc_nou, trigger_comanda

    @classmethod
    def update_stare_comandata(cls, piesa_id: int, stare_noua: str):
        cls._asigura_coloane_piese()
        stare_cmd = _normalizeaza_stare_comanda(stare_noua)
        cls().execute(
            "UPDATE piese SET stare_comandata=%s, actualizat_la=CURRENT_TIMESTAMP WHERE id=%s",
            (stare_cmd, int(piesa_id)),
        )
        cls._goleste_cache_piese()

    @classmethod
    def delete(cls, piesa_id: int):
        query = "DELETE FROM piese WHERE id=%s"
        cls().execute(query, (int(piesa_id),))
        cls._goleste_cache_piese()
        logger.info(f"Piesa #{piesa_id} ștearsă.")