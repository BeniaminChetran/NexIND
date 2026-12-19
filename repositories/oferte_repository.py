# -----------------------------------------
# ----repositories/oferte_repository.py
# -----------------------------------------

import json
import re
from typing import Any

import streamlit as st

from config import db_cursor
from services.oferte_constants import ISTORIC_OFERTE_LIMIT, OPT_FARA_MASINA, STATUS_SALVATA

ISTORIC_CACHE_TTL_SEC = 120


def normalizeaza_text_cautare(val: str | None) -> str:
    txt = str(val or "").strip().lower()
    txt = re.sub(r"[^a-z0-9ăâîșț]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _clear_istoric_cache() -> None:
    _fetch_istoric_oferte_cached.clear()


@st.cache_data(ttl=ISTORIC_CACHE_TTL_SEC, show_spinner=False)
def _fetch_istoric_oferte_cached(
    firma_id: int | None,
    nume_firma: str | None,
    masina: str | None,
    status_oferta: str | None,
    data_start: str | None,
    data_end: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    conditii: list[str] = []
    params: list[Any] = []

    nume_clean = str(nume_firma or "").strip()
    masina_clean = str(masina or "").strip()
    status_clean = str(status_oferta or "").strip()
    d_start_clean = str(data_start or "").strip()
    d_end_clean = str(data_end or "").strip()

    if firma_id is not None and nume_clean:
        conditii.append("(firma_id = %s OR LOWER(TRIM(nume_firma)) = LOWER(%s))")
        params.extend([int(firma_id), nume_clean])
    elif firma_id is not None:
        conditii.append("firma_id = %s")
        params.append(int(firma_id))
    elif nume_clean:
        conditii.append("LOWER(TRIM(nume_firma)) = LOWER(%s)")
        params.append(nume_clean)

    if masina_clean and masina_clean != OPT_FARA_MASINA:
        conditii.append("LOWER(TRIM(COALESCE(masina, ''))) = LOWER(%s)")
        params.append(masina_clean)

    if status_clean and status_clean != "Toate":
        conditii.append("TRIM(COALESCE(status_oferta, '')) = %s")
        params.append(status_clean)

    if d_start_clean:
        conditii.append("data_oferta >= %s")
        params.append(d_start_clean)

    if d_end_clean:
        conditii.append("data_oferta <= %s")
        params.append(d_end_clean)

    where_sql = f"WHERE {' AND '.join(conditii)}" if conditii else ""
    params.append(max(1, int(limit)))

    query = f"""
        SELECT id, firma_id, nume_firma, masina, data_oferta, moneda_oferta,
               curs_valutar, adaos_comercial_pct, discount_pct, discount_val,
               cota_tva_pct, subtotal, total_general, status_oferta,
               trimisa_la_client, data_trimitere, linii_json,
               COALESCE(observatii, '') AS observatii, updated_at
        FROM oferte_client
        {where_sql}
        ORDER BY id DESC
        LIMIT %s
    """

    with db_cursor() as cur:
        cur.execute(query, tuple(params))
        rows = cur.fetchall() or []
        cols = [d[0] for d in cur.description] if cur.description else []
        return [r if isinstance(r, dict) else dict(zip(cols, r)) for r in rows]


class OferteRepository:
    @staticmethod
    def init_schema() -> None:
        """Se apelează o singură dată la startup-ul aplicației."""
        with db_cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS oferte_client (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER,
                    nume_firma TEXT NOT NULL,
                    masina TEXT,
                    data_oferta TEXT NOT NULL,
                    moneda_oferta TEXT DEFAULT 'EUR',
                    curs_valutar DOUBLE PRECISION DEFAULT 0.0,
                    adaos_comercial_pct DOUBLE PRECISION NOT NULL,
                    discount_pct DOUBLE PRECISION DEFAULT 0.0,
                    discount_val DOUBLE PRECISION DEFAULT 0.0,
                    cota_tva_pct DOUBLE PRECISION NOT NULL,
                    subtotal DOUBLE PRECISION DEFAULT 0.0,
                    total_general DOUBLE PRECISION DEFAULT 0.0,
                    status_oferta TEXT DEFAULT 'Ciornă',
                    trimisa_la_client BOOLEAN DEFAULT FALSE,
                    data_trimitere TEXT,
                    linii_json TEXT NOT NULL,
                    observatii TEXT DEFAULT '',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS moneda_oferta TEXT DEFAULT 'EUR'")
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS curs_valutar DOUBLE PRECISION DEFAULT 0.0")
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS observatii TEXT DEFAULT ''")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_oferte_client_firma_id ON oferte_client(firma_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_oferte_client_nume_firma ON oferte_client(LOWER(TRIM(nume_firma)))")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_oferte_client_data ON oferte_client(data_oferta)")

    @staticmethod
    def clear_cache() -> None:
        _clear_istoric_cache()

    @staticmethod
    def save(
        *,
        oferta_id: int | None,
        firma_id: int | None,
        nume_firma: str,
        masina: str,
        data_oferta: str,
        moneda_oferta: str,
        curs_valutar: float | None,
        adaos_pct: float,
        discount_pct: float,
        discount_val: float,
        cota_tva_pct: float,
        subtotal: float,
        total_general: float,
        linii_clean: list[dict[str, Any]],
        status_oferta: str = STATUS_SALVATA,
        trimisa_la_client: bool = False,
        data_trimitere: str | None = None,
        observatii: str = "",
    ) -> int:
        linii_json = json.dumps(linii_clean, ensure_ascii=False)
        fid_int = int(firma_id) if firma_id is not None else None
        curs_float = float(curs_valutar) if curs_valutar else 0.0
        obs_clean = str(observatii or "").strip()

        with db_cursor() as cur:
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS observatii TEXT DEFAULT ''")
            if oferta_id is not None:
                cur.execute(
                    """
                    UPDATE oferte_client
                    SET firma_id = %s,
                        nume_firma = %s,
                        masina = %s,
                        data_oferta = %s,
                        moneda_oferta = %s,
                        curs_valutar = %s,
                        adaos_comercial_pct = %s,
                        discount_pct = %s,
                        discount_val = %s,
                        cota_tva_pct = %s,
                        subtotal = %s,
                        total_general = %s,
                        status_oferta = %s,
                        trimisa_la_client = %s,
                        data_trimitere = COALESCE(%s, data_trimitere),
                        linii_json = %s,
                        observatii = %s,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (
                        fid_int,
                        nume_firma,
                        masina,
                        data_oferta,
                        moneda_oferta,
                        curs_float,
                        float(adaos_pct),
                        float(discount_pct),
                        float(discount_val),
                        float(cota_tva_pct),
                        float(subtotal),
                        float(total_general),
                        status_oferta,
                        bool(trimisa_la_client),
                        data_trimitere,
                        linii_json,
                        obs_clean,
                        int(oferta_id),
                    ),
                )
                _clear_istoric_cache()
                return int(oferta_id)

            cur.execute(
                """
                INSERT INTO oferte_client (
                    firma_id, nume_firma, masina, data_oferta,
                    moneda_oferta, curs_valutar,
                    adaos_comercial_pct, discount_pct, discount_val, cota_tva_pct,
                    subtotal, total_general, status_oferta, trimisa_la_client,
                    data_trimitere, linii_json, observatii
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    fid_int,
                    nume_firma,
                    masina,
                    data_oferta,
                    moneda_oferta,
                    curs_float,
                    float(adaos_pct),
                    float(discount_pct),
                    float(discount_val),
                    float(cota_tva_pct),
                    float(subtotal),
                    float(total_general),
                    status_oferta,
                    bool(trimisa_la_client),
                    data_trimitere,
                    linii_json,
                    obs_clean,
                ),
            )
            row = cur.fetchone()
            _clear_istoric_cache()
            return int(row["id"] if isinstance(row, dict) else row[0])

    @staticmethod
    def update_status(oferta_id: int, status_nou: str) -> int:
        st_clean = str(status_nou or STATUS_SALVATA).strip() or STATUS_SALVATA
        with db_cursor() as cur:
            cur.execute(
                """
                UPDATE oferte_client
                SET status_oferta = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (st_clean, int(oferta_id)),
            )
            updated = int(cur.rowcount or 0)
        _clear_istoric_cache()
        return updated
        

    @staticmethod
    def list_istoric(
        *,
        firma_id: int | None = None,
        nume_firma: str | None = None,
        masina: str | None = None,
        status_oferta: str | None = None,
        data_start: str | None = None,
        data_end: str | None = None,
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        fid_int = None
        if firma_id is not None:
            try:
                fid_int = int(firma_id)
            except (TypeError, ValueError):
                fid_int = None

        return _fetch_istoric_oferte_cached(
            firma_id=fid_int,
            nume_firma=str(nume_firma or "").strip() or None,
            masina=str(masina or "").strip() or None,
            status_oferta=str(status_oferta or "").strip() or None,
            data_start=str(data_start or "").strip() or None,
            data_end=str(data_end or "").strip() or None,
            limit=max(1, int(limit)),
        )

    @staticmethod
    def list_by_client(
        firma_id: int | None = None,
        nume_firma: str | None = None,
        masina: str | None = None,
        limit: int = ISTORIC_OFERTE_LIMIT,
    ) -> list[dict[str, Any]]:
        return OferteRepository.list_istoric(
            firma_id=firma_id,
            nume_firma=nume_firma,
            masina=masina,
            limit=limit,
        )

    @staticmethod
    def get_by_id(oferta_id: int) -> dict[str, Any] | None:
        with db_cursor() as cur:
            cur.execute("SELECT * FROM oferte_client WHERE id = %s", (int(oferta_id),))
            row = cur.fetchone()
            if not row:
                return None
            if isinstance(row, dict):
                return row
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
