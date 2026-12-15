# ----------------------------------------------------------
# ------- repositories/audit_masina_repository.py ----------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime
import json
from typing import Any
import streamlit as st

from config import db_cursor

DOMENII_AUDIT_IMPLICITE = [
    {
        "domeniu": "1. Mecanică generală și ghidaje",
        "stare": "Bună",
        "risc": "Scăzut",
        "observatie": "",
    },
    {
        "domeniu": "2. Cutie de viteze și arbore principal",
        "stare": "Bună",
        "risc": "Scăzut",
        "observatie": "",
    },
    {
        "domeniu": "3. Tablou electric și termoviziune",
        "stare": "Bună",
        "risc": "Scăzut",
        "observatie": "",
    },
    {
        "domeniu": "4. Automatizare (PLC și variatoare)",
        "stare": "Bună",
        "risc": "Scăzut",
        "observatie": "",
    },
    {
        "domeniu": "5. Putere de rezervă și infrastructură IT",
        "stare": "Bună",
        "risc": "Scăzut",
        "observatie": "",
    },
]

OPT_STARE_GENERALA = ("Operațional", "Cu restricții", "Oprit")
OPT_STARE_DOMENIU = ("Bună", "Medie", "Critică")
OPT_NIVEL_RISC = ("Scăzut", "Mediu", "Ridicat")
OPT_PRIORITATE_MASURA = ("Urgent (0-7 zile)", "Mediu (30 zile)", "Planificat / Pilot")
OPT_RESPONSABIL_MASURA = ("Client", "Furnizor", "Client / Furnizor")

TEXT_OPTIUNEA_A_IMPLICIT = (
    "• Remedierea neconformităților critice identificate (ex. strângere/înlocuire componente "
    "supraîncălzite în tablou, schimb ulei cutie viteze, reglaje mecanice).\n"
    "• Extragere și arhivare backup-uri complete PLC și parametri variatoare.\n"
    "• Repunere în parametri nominali cu risc minim de oprire neplanificată."
)

TEXT_OPTIUNEA_B_IMPLICIT = (
    "• Implementare sistem de diagnoză și istoric erori în PLC (Ladder) și conectare "
    "centralizată variatoare.\n"
    "• Monitorizare continuă parametri critici (temperaturi, vibrații, consumuri, alarme).\n"
    "• Extindere ulterioară a soluției către celelalte utilaje din secție."
)


def payload_audit_implicit(
    *,
    firma_nume: str = "",
    masina_nume: str = "",
    model_serie: str = "",
    locatie_sectie: str = "",
    nr_raport: str = "",
    data_raport: str = "",
    referinta_fisa: str = "FA-MEC-01",
    echipa_audit: str = "",
    status_general: str = "Operațional",
) -> dict[str, Any]:
    return {
        "info": {
            "beneficiar": firma_nume,
            "nr_raport": nr_raport,
            "data_raport": data_raport or date.today().isoformat(),
            "echipament": masina_nume,
            "model_serie": model_serie,
            "locatie_sectie": locatie_sectie,
            "referinta_fisa": referinta_fisa or "FA-MEC-01",
            "echipa_audit": echipa_audit,
            "status_general": status_general if status_general in OPT_STARE_GENERALA else "Operațional",
        },
        "rezumat_domenii": [dict(d) for d in DOMENII_AUDIT_IMPLICITE],
        "mecanica": {
            "ulei_lubrifiere": "",
            "masuratori_jocuri": "",
            "comportament_functionare": "",
            "notite_extra": "",
        },
        "electric": {
            "zone_fierbinti": "",
            "temperaturi_ir": "",
            "conformitate_siguranta": "",
            "notite_extra": "",
        },
        "automatizare": {
            "diagnostic_plc": "",
            "diagnostic_variatoare": "",
            "recomandari_diagnoza": "",
            "notite_extra": "",
        },
        "ups_it": {
            "continuitate_ups": "",
            "conectivitate_retea": "",
            "notite_extra": "",
        },
        "masuri_corective": [
            {"nr": i, "masura": "", "prioritate": "Urgent (0-7 zile)" if i <= 2 else ("Mediu (30 zile)" if i <= 4 else "Planificat / Pilot"), "termen": "", "responsabil": "Client / Furnizor"}
            for i in range(1, 6)
        ],
        "concluzii": {
            "optiunea_a": TEXT_OPTIUNEA_A_IMPLICIT,
            "optiunea_b": TEXT_OPTIUNEA_B_IMPLICIT,
            "observatii_finale": "",
            "auditor_nume": "",
            "auditor_functie": "",
            "auditor_data_semnatura": "",
            "beneficiar_nume": "",
            "beneficiar_functie": "",
            "beneficiar_data_semnatura": "",
        },
    }


class AuditMasinaRepository:
    @staticmethod
    def ensure_tables() -> None:
        with db_cursor() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS masini_audituri (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER NULL,
                    masina_id INTEGER NULL,
                    firma_nume TEXT DEFAULT '',
                    masina_nume TEXT DEFAULT '',
                    nr_raport TEXT DEFAULT '',
                    data_audit DATE DEFAULT CURRENT_DATE,
                    status_general TEXT DEFAULT 'Operațional',
                    este_incomplet BOOLEAN DEFAULT TRUE,
                    date_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    actualizat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            c.execute("""
                ALTER TABLE masini_audituri
                ADD COLUMN IF NOT EXISTS este_incomplet BOOLEAN DEFAULT TRUE
            """)

    @staticmethod
    def _asigura_coloana_incomplet_pe_tabele() -> None:
        with db_cursor() as c:
            try:
                c.execute("ALTER TABLE firme ADD COLUMN IF NOT EXISTS incomplet BOOLEAN DEFAULT FALSE")
            except Exception:
                pass
            try:
                c.execute("ALTER TABLE masini ADD COLUMN IF NOT EXISTS incomplet BOOLEAN DEFAULT FALSE")
            except Exception:
                pass

    @staticmethod
    def gaseste_sau_creeaza_firma_incompleta(nume_firma: str) -> tuple[int | None, bool]:
        """
        Returnează (firma_id, creata_noua_incompleta).
        Dacă firma nu există, o inserează minimal fără a bloca fluxul.
        """
        nume = str(nume_firma or "").strip()
        if not nume:
            return None, False

        AuditMasinaRepository._asigura_coloana_incomplet_pe_tabele()
        with db_cursor() as c:
            c.execute(
                "SELECT id FROM firme WHERE LOWER(TRIM(nume_firma)) = LOWER(%s) LIMIT 1",
                (nume,),
            )
            row = c.fetchone()
            if row:
                fid = int(row["id"] if isinstance(row, dict) else row[0])
                return fid, False

            try:
                c.execute(
                    """
                    INSERT INTO firme (nume_firma, incomplet)
                    VALUES (%s, TRUE)
                    RETURNING id
                    """,
                    (nume,),
                )
            except Exception:
                c.execute(
                    """
                    INSERT INTO firme (nume_firma)
                    VALUES (%s)
                    RETURNING id
                    """,
                    (nume,),
                )
            r_new = c.fetchone()
            fid_new = int(r_new["id"] if isinstance(r_new, dict) else r_new[0])

        for fn_name in ("get_all",):
            fn = getattr(st, "cache_data", None)
            if hasattr(fn, "clear"):
                try:
                    fn.clear()
                except Exception:
                    pass
        return fid_new, True

    @staticmethod
    def gaseste_sau_creeaza_masina_incompleta(
        *,
        firma_id: int | None,
        denumire_masina: str,
        model_serie: str = "",
        locatie_sectie: str = "",
    ) -> tuple[int | None, bool]:
        """
        Returnează (masina_id, creata_noua_incompleta).
        Dacă mașina nu există pe firmă, o creează incompletă pentru revizuire ulterioară.
        """
        den = str(denumire_masina or "").strip()
        if not den:
            return None, False

        AuditMasinaRepository._asigura_coloana_incomplet_pe_tabele()
        with db_cursor() as c:
            if firma_id is not None:
                c.execute(
                    """
                    SELECT id FROM masini
                    WHERE firma_id = %s AND LOWER(TRIM(denumire)) = LOWER(%s)
                    LIMIT 1
                    """,
                    (int(firma_id), den),
                )
            else:
                c.execute(
                    """
                    SELECT id FROM masini
                    WHERE LOWER(TRIM(denumire)) = LOWER(%s)
                    LIMIT 1
                    """,
                    (den,),
                )
            row = c.fetchone()
            if row:
                mid = int(row["id"] if isinstance(row, dict) else row[0])
                return mid, False

            serie_curat = str(model_serie or "").strip()
            loc_curat = str(locatie_sectie or "").strip()
            try:
                c.execute(
                    """
                    INSERT INTO masini (
                        firma_id, denumire, tip_masina, serie, locatie_utilaj,
                        fara_intretinere, incomplet
                    )
                    VALUES (%s, %s, %s, %s, %s, TRUE, TRUE)
                    RETURNING id
                    """,
                    (firma_id, den, serie_curat, serie_curat, loc_curat),
                )
            except Exception:
                c.execute(
                    """
                    INSERT INTO masini (firma_id, denumire, tip_masina, serie, fara_intretinere)
                    VALUES (%s, %s, %s, %s, TRUE)
                    RETURNING id
                    """,
                    (firma_id, den, serie_curat, serie_curat),
                )
            r_new = c.fetchone()
            mid_new = int(r_new["id"] if isinstance(r_new, dict) else r_new[0])
        return mid_new, True

    @staticmethod
    def salveaza_sau_actualizeaza_audit(
        *,
        audit_id: int | None,
        firma_id: int | None,
        masina_id: int | None,
        firma_nume: str,
        masina_nume: str,
        date_audit: dict[str, Any],
        este_incomplet: bool = True,
    ) -> int:
        AuditMasinaRepository.ensure_tables()
        info = date_audit.get("info") or {}
        nr_rap = str(info.get("nr_raport") or "").strip()
        status_gen = str(info.get("status_general") or "Operațional").strip()
        data_str = str(info.get("data_raport") or date.today().isoformat())[:10]
        try:
            data_val = date.fromisoformat(data_str)
        except ValueError:
            data_val = date.today()

        payload_json = json.dumps(date_audit, ensure_ascii=False, default=str)

        with db_cursor() as c:
            if audit_id is not None:
                c.execute(
                    """
                    UPDATE masini_audituri
                    SET firma_id = %s,
                        masina_id = %s,
                        firma_nume = %s,
                        masina_nume = %s,
                        nr_raport = %s,
                        data_audit = %s,
                        status_general = %s,
                        este_incomplet = %s,
                        date_json = %s::jsonb,
                        actualizat_la = CURRENT_TIMESTAMP
                    WHERE id = %s
                    RETURNING id
                    """,
                    (
                        firma_id,
                        masina_id,
                        str(firma_nume or "").strip(),
                        str(masina_nume or "").strip(),
                        nr_rap,
                        data_val,
                        status_gen,
                        bool(este_incomplet),
                        payload_json,
                        int(audit_id),
                    ),
                )
                row = c.fetchone()
                return int(row["id"] if isinstance(row, dict) else row[0])

            c.execute(
                """
                INSERT INTO masini_audituri (
                    firma_id, masina_id, firma_nume, masina_nume,
                    nr_raport, data_audit, status_general, este_incomplet, date_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id
                """,
                (
                    firma_id,
                    masina_id,
                    str(firma_nume or "").strip(),
                    str(masina_nume or "").strip(),
                    nr_rap,
                    data_val,
                    status_gen,
                    bool(este_incomplet),
                    payload_json,
                ),
            )
            row = c.fetchone()
            return int(row["id"] if isinstance(row, dict) else row[0])

    @staticmethod
    def get_lista_audituri(limit: int = 100) -> list[dict[str, Any]]:
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute(
                """
                SELECT id, firma_id, masina_id, firma_nume, masina_nume,
                       nr_raport, data_audit, status_general, este_incomplet,
                       actualizat_la, date_json
                FROM masini_audituri
                ORDER BY actualizat_la DESC, id DESC
                LIMIT %s
                """,
                (int(limit),),
            )
            rows = [dict(r) for r in (c.fetchall() or [])]

        for r in rows:
            raw_j = r.get("date_json")
            if isinstance(raw_j, str):
                try:
                    r["date_dict"] = json.loads(raw_j)
                except Exception:
                    r["date_dict"] = payload_audit_implicit()
            elif isinstance(raw_j, dict):
                r["date_dict"] = raw_j
            else:
                r["date_dict"] = payload_audit_implicit()
        return rows

    @staticmethod
    def sterge_audit(audit_id: int) -> None:
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute("DELETE FROM masini_audituri WHERE id = %s", (int(audit_id),))