# ----------------------------------------------------------
# ------- repositories/autovehicule_repository.py ----------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date
import json
import logging
from typing import Any

from config import db_cursor
from repositories.base_repository import BaseRepository
from repositories.structura_masina_repository import StructuraMasinaRepository

logger = logging.getLogger("NexIndCMMS.AutovehiculeRepository")

SUBANSAMBLURI_AUTO_STANDARDE: tuple[tuple[str, str, str], ...] = (
    ("SUB-AUTO-01", "Motor & Lubrifiere", "Bloc motor, distribuție, baie ulei, filtre, turbină, evacuare"),
    ("SUB-AUTO-02", "Transmisie & Ambreiaj", "Cutie de viteze, ambreiaj, volantă, planetare, cardan, diferențial"),
    ("SUB-AUTO-03", "Frâne", "Discuri/tambur, plăcuțe/saboti, etriere, pompă frână, servofrână, ABS"),
    ("SUB-AUTO-04", "Direcție & Suspensie", "Casetă direcție, capete bară, bielete, amortizoare, arcuri, brațe"),
    ("SUB-AUTO-05", "Sistem electric & Baterie", "Baterie, alternator, electromotor, cablaje, lumini, senzori"),
    ("SUB-AUTO-06", "Răcire & Climatizare", "Radiator, pompă apă, termostat, vas expansiune, compresor AC"),
    ("SUB-AUTO-07", "Anvelope & Roți", "Anvelope vară/iarnă/all-season, jante, prezoane, presiune/uzură"),
    ("SUB-AUTO-08", "Caroserie & Șasiu", "Șasiu, cabină/caroserie, parbriz/geamuri, portiere, încuietori"),
)

TARI_AUTO_FRECVENTE: tuple[str, ...] = (
    "România",
    "Ungaria",
    "Bulgaria",
    "Austria",
    "Germania",
    "Italia",
    "Franța",
    "Slovacia",
    "Cehia",
    "Polonia",
    "Grecia",
    "Serbia",
    "Moldova",
    "Altă țară",
)


def _data_iso_sau_gol(val: Any) -> str:
    if isinstance(val, date):
        return val.isoformat()
    s = str(val or "").strip()
    return s[:10] if len(s) >= 10 else s


class AutovehiculeRepository(BaseRepository):
    _schema_verificata = False

    @classmethod
    def ensure_schema(cls) -> None:
        if cls._schema_verificata:
            return
        try:
            with db_cursor() as c:
                c.execute("""
                    CREATE TABLE IF NOT EXISTS autovehicule_profil (
                        masina_id INTEGER PRIMARY KEY,
                        firma_id INTEGER NOT NULL,
                        este_auto BOOLEAN NOT NULL DEFAULT TRUE,
                        data_itp DATE NULL,
                        expira_itp DATE NULL,
                        km_curent INTEGER NULL,
                        km_ultima_revizie INTEGER NULL,
                        interval_revizie_km INTEGER NOT NULL DEFAULT 15000,
                        asigurari_json TEXT NOT NULL DEFAULT '[]',
                        vignete_json TEXT NOT NULL DEFAULT '[]',
                        actualizat_la TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                    )
                """)
                c.execute(
                    "CREATE INDEX IF NOT EXISTS idx_autovehicule_profil_firma ON autovehicule_profil (firma_id)"
                )
            cls._schema_verificata = True
        except Exception as exc:
            logger.error(f"Eroare la crearea tabelei autovehicule_profil: {exc}")

    @staticmethod
    def _parse_lista_json(raw: Any) -> list[dict[str, str]]:
        if isinstance(raw, list):
            items = raw
        else:
            txt = str(raw or "").strip()
            if not txt:
                return []
            try:
                parsed = json.loads(txt)
                items = parsed if isinstance(parsed, list) else []
            except Exception:
                return []

        curat: list[dict[str, str]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            curat.append({
                "tara": str(it.get("tara") or "").strip(),
                "document": str(it.get("document") or "").strip(),
                "data_start": _data_iso_sau_gol(it.get("data_start")),
                "data_expirare": _data_iso_sau_gol(it.get("data_expirare")),
                "observatii": str(it.get("observatii") or "").strip(),
            })
        return curat

    @classmethod
    def get_profil(cls, masina_id: int, firma_id: int | None = None) -> dict[str, Any]:
        cls.ensure_schema()
        mid = int(masina_id)
        try:
            with db_cursor() as c:
                c.execute(
                    """
                    SELECT masina_id, firma_id, este_auto, data_itp, expira_itp,
                           km_curent, km_ultima_revizie, interval_revizie_km,
                           asigurari_json, vignete_json
                    FROM autovehicule_profil
                    WHERE masina_id = %s
                    """,
                    (mid,),
                )
                row = c.fetchone()
        except Exception as exc:
            logger.error(f"Eroare la citirea profilului auto #{mid}: {exc}")
            row = None

        if not row:
            return {
                "masina_id": mid,
                "firma_id": int(firma_id or 0),
                "este_auto": False,
                "data_itp": None,
                "expira_itp": None,
                "km_curent": None,
                "km_ultima_revizie": None,
                "interval_revizie_km": 15000,
                "asigurari": [],
                "vignete": [],
            }

        r = dict(row)
        return {
            "masina_id": int(r["masina_id"]),
            "firma_id": int(r.get("firma_id") or firma_id or 0),
            "este_auto": bool(r.get("este_auto")),
            "data_itp": r.get("data_itp"),
            "expira_itp": r.get("expira_itp"),
            "km_curent": r.get("km_curent"),
            "km_ultima_revizie": r.get("km_ultima_revizie"),
            "interval_revizie_km": int(r.get("interval_revizie_km") or 15000),
            "asigurari": cls._parse_lista_json(r.get("asigurari_json")),
            "vignete": cls._parse_lista_json(r.get("vignete_json")),
        }

    @classmethod
    def salveaza_profil(
        cls,
        *,
        masina_id: int,
        firma_id: int,
        este_auto: bool,
        data_itp: date | str | None = None,
        expira_itp: date | str | None = None,
        km_curent: int | None = None,
        km_ultima_revizie: int | None = None,
        interval_revizie_km: int = 15000,
        asigurari: list[dict[str, Any]] | None = None,
        vignete: list[dict[str, Any]] | None = None,
    ) -> None:
        cls.ensure_schema()
        mid = int(masina_id)
        fid = int(firma_id)
        d_itp = _data_iso_sau_gol(data_itp) or None
        e_itp = _data_iso_sau_gol(expira_itp) or None

        asig_clean = cls._parse_lista_json(asigurari or [])
        vig_clean = cls._parse_lista_json(vignete or [])

        query = """
            INSERT INTO autovehicule_profil (
                masina_id, firma_id, este_auto, data_itp, expira_itp,
                km_curent, km_ultima_revizie, interval_revizie_km,
                asigurari_json, vignete_json, actualizat_la
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (masina_id) DO UPDATE SET
                firma_id = EXCLUDED.firma_id,
                este_auto = EXCLUDED.este_auto,
                data_itp = EXCLUDED.data_itp,
                expira_itp = EXCLUDED.expira_itp,
                km_curent = EXCLUDED.km_curent,
                km_ultima_revizie = EXCLUDED.km_ultima_revizie,
                interval_revizie_km = EXCLUDED.interval_revizie_km,
                asigurari_json = EXCLUDED.asigurari_json,
                vignete_json = EXCLUDED.vignete_json,
                actualizat_la = NOW()
        """
        params = (
            mid,
            fid,
            bool(este_auto),
            d_itp,
            e_itp,
            int(km_curent) if km_curent is not None else None,
            int(km_ultima_revizie) if km_ultima_revizie is not None else None,
            max(0, int(interval_revizie_km or 0)),
            json.dumps(asig_clean, ensure_ascii=False),
            json.dumps(vig_clean, ensure_ascii=False),
        )
        cls().execute(query, params)

    @classmethod
    def asigura_subansambluri_auto(cls, firma_id: int, masina_id: int) -> int:
        """Creează subansamblurile standard de autovehicul dacă nu există deja."""
        StructuraMasinaRepository.ensure_schema()
        structura_existenta = StructuraMasinaRepository.get_structura_masina(int(masina_id)) or []
        denumiri_existente = {
            str(n.get("denumire") or "").strip().lower()
            for n in structura_existenta
        }
        coduri_existente = {
            str(n.get("cod_intern") or "").strip().lower()
            for n in structura_existenta
            if n.get("cod_intern")
        }

        adaugate = 0
        for cod_sub, den_sub, desc_sub in SUBANSAMBLURI_AUTO_STANDARDE:
            if den_sub.lower() in denumiri_existente or cod_sub.lower() in coduri_existente:
                continue
            StructuraMasinaRepository.adauga_nod_structura(
                firma_id=int(firma_id),
                masina_id=int(masina_id),
                parinte_id=None,
                denumire=den_sub,
                cod_intern=cod_sub,
                descriere=desc_sub,
            )
            adaugate += 1
        return adaugate

    @classmethod
    def asigura_parametru_km_revizie(
        cls,
        *,
        firma_id: int,
        masina_id: int,
        km_curent: int | None,
        km_ultima_revizie: int | None,
        interval_revizie_km: int,
    ) -> int | None:
        """Asigură un subansamblu principal și adaugă parametrul de km parcurși între revizii."""
        StructuraMasinaRepository.ensure_schema()
        structura = StructuraMasinaRepository.get_structura_masina(int(masina_id)) or []
        if not structura:
            cls.asigura_subansambluri_auto(firma_id, masina_id)
            structura = StructuraMasinaRepository.get_structura_masina(int(masina_id)) or []
        if not structura:
            return None

        sub_id = int(structura[0]["id"])
        for nod in structura:
            if "motor" in str(nod.get("denumire") or "").lower():
                sub_id = int(nod["id"])
                break

        interval_val = max(1, int(interval_revizie_km or 15000))
        km_cur = int(km_curent) if km_curent is not None else 0
        km_ult = int(km_ultima_revizie) if km_ultima_revizie is not None else km_cur
        km_parcursi_ciclu = max(0, km_cur - km_ult)

        return StructuraMasinaRepository.adauga_parametru_subansamblu(
            firma_id=int(firma_id),
            masina_id=int(masina_id),
            subansamblu_id=sub_id,
            piesa_asociata_id=None,
            denumire_parametru="Km parcurși de la ultima revizie",
            tip_parametru="Contor / Ore / Km",
            unitate_masura="km",
            operator_prag=">=",
            prag_min=None,
            prag_max=float(interval_val),
            valoare_referinta_text="",
            valoare_curenta=float(km_parcursi_ciclu),
            valoare_curenta_text="",
            interval_zile=0,
            zile_termen_reactie=7,
            sarcina_preventiva=f"Revizie tehnică autovehicul (schimb ulei motor, filtre, verificare generală la {interval_val:,} km)".replace(",", "."),
        )
        

    @classmethod
    def ensure_schema(cls) -> None:
    cls.ensure_tables()
    