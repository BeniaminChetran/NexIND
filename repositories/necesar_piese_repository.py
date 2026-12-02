# ----------------------------------------
# ---repositories/necesar_piese_repository.py---
# ----------------------------------------

from datetime import datetime
import json
import logging
from typing import Any, Optional
import streamlit as st
from config import db_cursor
from repositories.base_repository import BaseRepository

logger = logging.getLogger("NexIndCMMS.NecesarPieseRepository")

STATUS_COMANDA_DEFAULT = "De ofertat"
PRIORITATE_DEFAULT = "Normal"
PRIORITATI_PERMISE = ("Normal", "Urgent")
OPTIUNI_PRIORITATE_PIESA = list(PRIORITATI_PERMISE)
OPTIUNI_STATUS_TEREN = [
    "De ofertat",
    "De comandat",
    "De căutat",
    "Ofertată",
    "Comandată",
    "În așteptare",
    "Anulată",
]
VALUTE_PERMISE = ("RON", "EUR", "USD")

@st.cache_resource
def _asigura_schema_necesar_piese_once() -> bool:
    ddl = """
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS firma_id INTEGER NULL;
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS furnizor_piesa VARCHAR(255) DEFAULT '';
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS prioritate_piesa VARCHAR(30) NOT NULL DEFAULT 'Normal';
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS data_ofertare TIMESTAMP NULL;
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS pret_estimat NUMERIC(12, 2) NOT NULL DEFAULT 0.00;
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS valuta VARCHAR(10) NOT NULL DEFAULT 'RON';
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS locatie_piesa VARCHAR(255) DEFAULT '';
        ALTER TABLE necesar_piese ADD COLUMN IF NOT EXISTS creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP;

        CREATE INDEX IF NOT EXISTS idx_necesar_piese_status ON necesar_piese (status_comanda);
        CREATE INDEX IF NOT EXISTS idx_necesar_piese_prioritate ON necesar_piese (prioritate_piesa);
        CREATE INDEX IF NOT EXISTS idx_necesar_piese_firma ON necesar_piese (firma_id);
        CREATE INDEX IF NOT EXISTS idx_necesar_piese_data_ofertare ON necesar_piese (data_ofertare);
    """
    with db_cursor() as c:
        c.execute(ddl)
    return True


def normalizeaza_prioritate_piesa(val: Any) -> str:
    s = str(val or "").strip().lower()
    return (
        "Urgent"
        if s in ("urgent", "urgenta", "urgență", "ridicata", "ridicată", "high")
        else PRIORITATE_DEFAULT
    )


def _normalizeaza_prioritate(val: Any) -> str:
    return normalizeaza_prioritate_piesa(val)

def _normalizeaza_valuta_np(val: Any) -> str:
    v = str(val or "RON").strip().upper()
    return v if v in VALUTE_PERMISE else "RON"


def _normalizeaza_pret_np(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return 0.0
    try:
        num = float(str(val).strip().replace(",", "."))
        return round(num, 2) if num >= 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _goleste_cache_necesar_piese() -> None:
    if hasattr(NecesarPieseRepository.get_all, "clear"):
        NecesarPieseRepository.get_all.clear()


class NecesarPieseRepository(BaseRepository):
    @staticmethod
    def _ensure_schema():
        _asigura_schema_necesar_piese_once()

    @classmethod
    @st.cache_data(ttl=120)
    def get_all(cls_or_self=None, include_ofertate: bool = True):
        cls = cls_or_self if isinstance(cls_or_self, type) else NecesarPieseRepository
        cls._ensure_schema()
        where_clause = "" if include_ofertate else "WHERE COALESCE(TRIM(status_comanda), '') <> 'Ofertată'"
        query = f"""
            SELECT id, piesa_id, denumire_piesa, cod_producator, furnizor_piesa,
                   COALESCE(TRIM(locatie_piesa), '') AS locatie_piesa,
                   cantitate, status_comanda, prioritate_piesa,
                   COALESCE(pret_estimat, 0.00) AS pret_estimat,
                   COALESCE(NULLIF(TRIM(valuta), ''), 'RON') AS valuta,
                   firma_id, firma_client, masina, observatii, data_ofertare, creat_la
            FROM necesar_piese
            {where_clause}
            ORDER BY
                CASE WHEN LOWER(TRIM(COALESCE(prioritate_piesa, 'Normal'))) = 'urgent' THEN 0 ELSE 1 END,
                COALESCE(creat_la, data_ofertare, TIMESTAMP '1970-01-01 00:00:00') DESC,
                id DESC
        """
        rows = cls().fetch_all(query) or []
        for r in rows:
            r["prioritate_piesa"] = _normalizeaza_prioritate(r.get("prioritate_piesa"))
            r["valuta"] = _normalizeaza_valuta_np(r.get("valuta"))
            r["pret_estimat"] = _normalizeaza_pret_np(r.get("pret_estimat"))
        return rows

    @classmethod
    def insert(cls, data: dict[str, Any]) -> Optional[int]:
        cls._ensure_schema()
        den = " ".join(str(data.get("denumire_piesa") or data.get("denumire") or "").split()).strip()
        if not den:
            raise ValueError("Denumirea piesei este obligatorie.")

        prioritate = _normalizeaza_prioritate(data.get("prioritate_piesa") or data.get("prioritate"))
        status_cmd = str(data.get("status_comanda") or STATUS_COMANDA_DEFAULT).strip() or STATUS_COMANDA_DEFAULT
        valuta = _normalizeaza_valuta_np(data.get("valuta") or data.get("valuta_achizitie"))
        pret_est = _normalizeaza_pret_np(data.get("pret_estimat") or data.get("pret_achizitie"))
        locatie = " ".join(str(data.get("locatie_piesa") or data.get("locatie_stoc") or "").split()).strip()

        try:
            cant = float(data.get("cantitate") or 1.0)
            if cant <= 0:
                cant = 1.0
        except (TypeError, ValueError):
            cant = 1.0

        data_ofertare = data.get("data_ofertare")
        if status_cmd.lower() == "ofertată" and not data_ofertare:
            data_ofertare = datetime.now()

        query = """
            INSERT INTO necesar_piese (
                piesa_id, denumire_piesa, cod_producator, furnizor_piesa,
                locatie_piesa, cantitate, status_comanda, prioritate_piesa,
                pret_estimat, valuta, firma_id, firma_client, masina, observatii,
                data_ofertare
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """
        params = (
            data.get("piesa_id"),
            den,
            str(data.get("cod_producator") or "").strip(),
            str(data.get("furnizor_piesa") or data.get("furnizor") or "").strip(),
            locatie,
            cant,
            status_cmd,
            prioritate,
            pret_est,
            valuta,
            data.get("firma_id"),
            str(data.get("firma_client") or "").strip(),
            str(data.get("masina") or "").strip(),
            str(data.get("observatii") or "").strip(),
            data_ofertare,
        )
        res = cls().execute_returning(query, params)
        _goleste_cache_necesar_piese()
        return int(res["id"]) if isinstance(res, dict) and res.get("id") is not None else None

    @classmethod
    def update_status_comanda(cls, rec_id: int, status_nou: str) -> None:
        cls._ensure_schema()
        st_clean = str(status_nou or STATUS_COMANDA_DEFAULT).strip() or STATUS_COMANDA_DEFAULT
        data_ofertare_sql = "CURRENT_TIMESTAMP" if st_clean.lower() == "ofertată" else "data_ofertare"
        cls().execute(
            f"""
            UPDATE necesar_piese
            SET status_comanda = %s,
                data_ofertare = {data_ofertare_sql}
            WHERE id = %s
            """,
            (st_clean, int(rec_id)),
        )
        _goleste_cache_necesar_piese()

    @classmethod
    def update_detalii(cls, rec_id: int, data: dict[str, Any]) -> None:
        cls._ensure_schema()
        prioritate = _normalizeaza_prioritate(data.get("prioritate_piesa") or data.get("prioritate"))
        status_cmd = str(data.get("status_comanda") or STATUS_COMANDA_DEFAULT).strip() or STATUS_COMANDA_DEFAULT
        valuta = _normalizeaza_valuta_np(data.get("valuta") or data.get("valuta_achizitie"))
        pret_est = _normalizeaza_pret_np(data.get("pret_estimat") or data.get("pret_achizitie"))
        locatie = " ".join(str(data.get("locatie_piesa") or data.get("locatie_stoc") or "").split()).strip()
        furnizor = str(data.get("furnizor_piesa") or data.get("furnizor") or "").strip()

        cls().execute(
            """
            UPDATE necesar_piese
            SET denumire_piesa = COALESCE(NULLIF(%s, ''), denumire_piesa),
                cod_producator = %s,
                furnizor_piesa = %s,
                locatie_piesa = %s,
                cantitate = %s,
                status_comanda = %s,
                prioritate_piesa = %s,
                pret_estimat = %s,
                valuta = %s,
                observatii = %s
            WHERE id = %s
            """,
            (
                str(data.get("denumire_piesa") or "").strip(),
                str(data.get("cod_producator") or "").strip(),
                furnizor,
                locatie,
                float(data.get("cantitate") or 1.0),
                status_cmd,
                prioritate,
                pret_est,
                valuta,
                str(data.get("observatii") or "").strip(),
                int(rec_id),
            ),
        )
        _goleste_cache_necesar_piese()

    @classmethod
    def delete(cls, rec_id: int) -> None:
        cls._ensure_schema()
        cls().execute("DELETE FROM necesar_piese WHERE id = %s", (int(rec_id),))
        _goleste_cache_necesar_piese()
        
    @classmethod
    def update_prioritate_piesa(cls, rec_id: int, prioritate_noua: str) -> None:
        cls._ensure_schema()
        prio_clean = _normalizeaza_prioritate(prioritate_noua)
        cls().execute(
            """
            UPDATE necesar_piese
            SET prioritate_piesa = %s
            WHERE id = %s
            """,
            (prio_clean, int(rec_id)),
        )
        _goleste_cache_necesar_piese()

    @classmethod
    def noteaza_piesa_pe_teren(
        cls,
        *,
        firma_client: str,
        firma_id: Optional[int] = None,
        denumire_piesa: str,
        cantitate: float = 1.0,
        masina: str = "",
        cod_producator: str = "",
        prioritate_piesa: str = PRIORITATE_DEFAULT,
        status_comanda: str = "De căutat",
        observatii: str = "",
        piesa_id: Optional[int] = None,
    ) -> dict[str, Any]:
        cls._ensure_schema()
        den_clean = " ".join(str(denumire_piesa or "").split()).strip()
        if not den_clean:
            raise ValueError("Denumirea piesei este obligatorie.")

        firma_clean = str(firma_client or "").strip()
        if not firma_clean:
            raise ValueError("Clientul / firma este obligatorie.")

        masina_clean = str(masina or "").strip()
        if masina_clean.startswith("--"):
            masina_clean = ""

        existenta_in_catalog = piesa_id is not None
        if not existenta_in_catalog:
            try:
                from repositories.piese_repository import PieseRepository

                piese_all = PieseRepository.get_all() or []
                den_low = den_clean.lower()
                cod_low = str(cod_producator or "").strip().lower()
                for p in piese_all:
                    p_den = str(p.get("denumire") or p.get("nume") or "").strip().lower()
                    p_cod = str(p.get("cod_producator") or "").strip().lower()
                    if p_den == den_low or (cod_low and p_cod == cod_low):
                        piesa_id = p.get("id")
                        existenta_in_catalog = True
                        break
            except Exception:
                pass

        new_id = cls.insert(
            {
                "piesa_id": piesa_id,
                "denumire_piesa": den_clean,
                "cod_producator": str(cod_producator or "").strip(),
                "cantitate": cantitate,
                "status_comanda": str(status_comanda or "De căutat").strip() or "De căutat",
                "prioritate_piesa": _normalizeaza_prioritate(prioritate_piesa),
                "firma_id": firma_id,
                "firma_client": firma_clean,
                "masina": masina_clean,
                "observatii": str(observatii or "").strip(),
            }
        )
        return {
            "id": new_id,
            "piesa_id": piesa_id,
            "existenta_in_catalog": existenta_in_catalog,
        }