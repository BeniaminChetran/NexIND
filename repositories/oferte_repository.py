# -----------------------------------------
# ----repositories/oferte_repository.py
# -----------------------------------------

import json
import re
from typing import Any

from config import db_cursor
from services.oferte_constants import ISTORIC_OFERTE_LIMIT, OPT_FARA_MASINA, STATUS_SALVATA


def normalizeaza_text_cautare(val: str | None) -> str:
    txt = str(val or "").strip().lower()
    txt = re.sub(r"[^a-z0-9ăâîșț]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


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
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS moneda_oferta TEXT DEFAULT 'EUR'")
            cur.execute("ALTER TABLE oferte_client ADD COLUMN IF NOT EXISTS curs_valutar DOUBLE PRECISION DEFAULT 0.0")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_oferte_client_firma_id ON oferte_client(firma_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_oferte_client_nume_firma ON oferte_client(LOWER(TRIM(nume_firma)))")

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
    ) -> int:
        linii_json = json.dumps(linii_clean, ensure_ascii=False)
        fid_int = int(firma_id) if firma_id is not None else None
        curs_float = float(curs_valutar) if curs_valutar else 0.0

        with db_cursor() as cur:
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
                        int(oferta_id),
                    ),
                )
                return int(oferta_id)

            cur.execute(
                """
                INSERT INTO oferte_client (
                    firma_id, nume_firma, masina, data_oferta,
                    moneda_oferta, curs_valutar,
                    adaos_comercial_pct, discount_pct, discount_val, cota_tva_pct,
                    subtotal, total_general, status_oferta, trimisa_la_client,
                    data_trimitere, linii_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                ),
            )
            row = cur.fetchone()
            return int(row["id"] if isinstance(row, dict) else row[0])

    @staticmethod
    def list_by_client(
        firma_id: int | None = None,
        nume_firma: str | None = None,
        masina: str | None = None,
        limit: int = ISTORIC_OFERTE_LIMIT,
    ) -> list[dict[str, Any]]:
        fid_int = None
        if firma_id is not None:
            try:
                fid_int = int(firma_id)
            except (TypeError, ValueError):
                fid_int = None

        nume_clean = str(nume_firma or "").strip()
        masina_clean = str(masina or "").strip()
        are_filtru_masina = bool(masina_clean and masina_clean != OPT_FARA_MASINA)

        conditii: list[str] = []
        params: list[Any] = []

        if fid_int is not None and nume_clean:
            conditii.append("(firma_id = %s OR LOWER(TRIM(nume_firma)) = LOWER(%s))")
            params.extend([fid_int, nume_clean])
        elif fid_int is not None:
            conditii.append("firma_id = %s")
            params.append(fid_int)
        elif nume_clean:
            conditii.append("LOWER(TRIM(nume_firma)) = LOWER(%s)")
            params.append(nume_clean)

        if are_filtru_masina:
            conditii.append("LOWER(TRIM(COALESCE(masina, ''))) = LOWER(%s)")
            params.append(masina_clean)

        where_sql = f"WHERE {' AND '.join(conditii)}" if conditii else ""
        params.append(int(limit))

        query = f"""
            SELECT id, firma_id, nume_firma, masina, data_oferta, moneda_oferta,
                   total_general, status_oferta, trimisa_la_client, data_trimitere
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