# ----------------------------------------------------------
# ------- repositories/alarme_masini_repository.py ---------
# ----------------------------------------------------------

from __future__ import annotations

import logging
from typing import Any
import streamlit as st

from config import db_cursor
from repositories.base_repository import BaseRepository

logger = logging.getLogger("NexIndCMMS.AlarmeMasiniRepository")

SEVERITATI_ALARMA_AUTO: tuple[str, ...] = ("Info", "Atenție", "Critic")
STARI_ALARMA_AUTO: tuple[str, ...] = ("Activă", "În verificare", "Rezolvată")


class AlarmeMasiniRepository(BaseRepository):
    _schema_verificata = False

    @classmethod
    def ensure_schema(cls) -> None:
        if cls._schema_verificata:
            return
        with db_cursor() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS alarme_masini (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER NOT NULL,
                    masina_id INTEGER NOT NULL REFERENCES masini(id) ON DELETE CASCADE,
                    cod_alarma VARCHAR(80) NOT NULL,
                    denumire VARCHAR(255) NOT NULL,
                    sistem VARCHAR(80) DEFAULT 'Auto',
                    severitate VARCHAR(30) NOT NULL DEFAULT 'Atenție',
                    stare VARCHAR(30) NOT NULL DEFAULT 'Activă',
                    cauza_probabila TEXT DEFAULT '',
                    actiune_recomandata TEXT DEFAULT '',
                    observatii TEXT DEFAULT '',
                    creat_la TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    actualizat_la TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_alarme_masini_masina_id ON alarme_masini (masina_id)"
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_alarme_masini_firma_id ON alarme_masini (firma_id)"
            )
        cls._schema_verificata = True

    @classmethod
    @st.cache_data(ttl=120, show_spinner=False)
    def get_by_masina(cls, masina_id: int) -> list[dict[str, Any]]:
        cls.ensure_schema()
        with db_cursor() as c:
            c.execute(
                """
                SELECT
                    a.id,
                    a.firma_id,
                    f.nume_firma,
                    a.masina_id,
                    m.denumire AS denumire_masina,
                    a.cod_alarma,
                    a.denumire,
                    COALESCE(a.sistem, '') AS sistem,
                    COALESCE(a.severitate, 'Atenție') AS severitate,
                    COALESCE(a.stare, 'Activă') AS stare,
                    COALESCE(a.cauza_probabila, '') AS cauza_probabila,
                    COALESCE(a.actiune_recomandata, '') AS actiune_recomandata,
                    COALESCE(a.observatii, '') AS observatii,
                    a.creat_la,
                    a.actualizat_la
                FROM alarme_masini a
                LEFT JOIN firme f ON f.id = a.firma_id
                LEFT JOIN masini m ON m.id = a.masina_id
                WHERE a.masina_id = %s
                ORDER BY a.id DESC
                """,
                (int(masina_id),),
            )
            rows = c.fetchall() or []
        return [dict(r) for r in rows]

    @classmethod
    def insert(
        cls,
        *,
        firma_id: int,
        masina_id: int,
        cod_alarma: str,
        denumire: str,
        sistem: str = "Auto",
        severitate: str = "Atenție",
        stare: str = "Activă",
        cauza_probabila: str = "",
        actiune_recomandata: str = "",
        observatii: str = "",
    ) -> int:
        cls.ensure_schema()
        with db_cursor() as c:
            c.execute(
                """
                INSERT INTO alarme_masini (
                    firma_id, masina_id, cod_alarma, denumire, sistem,
                    severitate, stare, cauza_probabila, actiune_recomandata, observatii
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    int(firma_id),
                    int(masina_id),
                    str(cod_alarma).strip(),
                    str(denumire).strip(),
                    str(sistem or "Auto").strip(),
                    str(severitate or "Atenție").strip(),
                    str(stare or "Activă").strip(),
                    str(cauza_probabila or "").strip(),
                    str(actiune_recomandata or "").strip(),
                    str(observatii or "").strip(),
                ),
            )
            row = c.fetchone()
        cls.get_by_masina.clear()
        return int(row["id"]) if row else 0

    @classmethod
    def update(
        cls,
        alarme_id: int,
        *,
        cod_alarma: str,
        denumire: str,
        sistem: str = "Auto",
        severitate: str = "Atenție",
        stare: str = "Activă",
        cauza_probabila: str = "",
        actiune_recomandata: str = "",
        observatii: str = "",
    ) -> None:
        cls.ensure_schema()
        with db_cursor() as c:
            c.execute(
                """
                UPDATE alarme_masini
                SET cod_alarma = %s,
                    denumire = %s,
                    sistem = %s,
                    severitate = %s,
                    stare = %s,
                    cauza_probabila = %s,
                    actiune_recomandata = %s,
                    observatii = %s,
                    actualizat_la = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (
                    str(cod_alarma).strip(),
                    str(denumire).strip(),
                    str(sistem or "Auto").strip(),
                    str(severitate or "Atenție").strip(),
                    str(stare or "Activă").strip(),
                    str(cauza_probabila or "").strip(),
                    str(actiune_recomandata or "").strip(),
                    str(observatii or "").strip(),
                    int(alarme_id),
                ),
            )
        cls.get_by_masina.clear()

    @classmethod
    def delete(cls, alarme_id: int) -> None:
        cls.ensure_schema()
        with db_cursor() as c:
            c.execute("DELETE FROM alarme_masini WHERE id = %s", (int(alarme_id),))
        cls.get_by_masina.clear()