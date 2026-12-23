# ----------------------------------------------------------
# ------- repositories/audit_masina_repository.py ----------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date
import importlib
import json
import logging
from typing import Any
from config import db_cursor

logger = logging.getLogger("NexIndCMMS.AuditMasinaRepository")

DOMENII_AUDIT_IMPLICITE = [
    {"domeniu": "1. Mecanică generală și ghidaje", "stare": "Bună", "risc": "Scăzut", "observatie": ""},
    {"domeniu": "2. Cutie de viteze și arbore principal", "stare": "Bună", "risc": "Scăzut", "observatie": ""},
    {"domeniu": "3. Tablou electric și termoviziune", "stare": "Bună", "risc": "Scăzut", "observatie": ""},
    {"domeniu": "4. Automatizare (PLC și variatoare)", "stare": "Bună", "risc": "Scăzut", "observatie": ""},
    {"domeniu": "5. Putere de rezervă și infrastructură IT", "stare": "Bună", "risc": "Scăzut", "observatie": ""},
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


def curata_linii_hash(text: Any) -> str:
    """
    Elimină rândurile goale lăsate intenționat în timpul scrierii și normalizează
    fiecare element astfel încât să înceapă curat cu '# '.
    """
    if not text:
        return ""
    rezultat: list[str] = []
    for linie_bruta in str(text).splitlines():
        linie = linie_bruta.strip()
        if not linie:
            continue
        continut = linie.lstrip("#").strip()
        if not continut:
            continue
        rezultat.append(f"# {continut}")
    return "\n".join(rezultat)


def extrage_lista_linii_hash(text: Any) -> list[str]:
    curat = curata_linii_hash(text)
    if not curat:
        return []
    return [ln.lstrip("#").strip() for ln in curat.splitlines() if ln.strip()]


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
            "reclamatii_operatori": "",
        },
        "mecanica": {
            "subansambluri_stare": "",
            "masuratori_jocuri": "",
            "comportament_functionare": "",
        },
        "electric": {
            "tablouri_componente": "",
            "temperaturi_ir": "",
            "conformitate_siguranta": "",
        },
        "automatizare": {
            "diagnostic_plc": "",
            "diagnostic_variatoare": "",
            "recomandari_diagnoza": "",
        },
        "ups_it": {
            "continuitate_ups": "",
            "conectivitate_retea": "",
        },
        "masuri_corective": [
            {
                "nr": i,
                "masura": "",
                "prioritate": "Urgent (0-7 zile)" if i <= 2 else ("Mediu (30 zile)" if i <= 4 else "Planificat / Pilot"),
                "termen": "",
                "responsabil": "Client / Furnizor",
            }
            for i in range(1, 6)
        ],
        "rezumat_domenii": [dict(d) for d in DOMENII_AUDIT_IMPLICITE],
        "concluzii": {
            "optiunea_a": TEXT_OPTIUNEA_A_IMPLICIT,
            "optiunea_b": TEXT_OPTIUNEA_B_IMPLICIT,
            "auditor_nume": "",
            "auditor_functie": "",
            "auditor_data_semnatura": "",
            "beneficiar_nume": "",
            "beneficiar_functie": "",
            "beneficiar_data_semnatura": "",
        },
    }


def _parse_date_json(raw_j: Any) -> dict[str, Any]:
    if isinstance(raw_j, dict):
        return raw_j
    if isinstance(raw_j, str) and raw_j.strip():
        try:
            parsed = json.loads(raw_j)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            logger.warning("Nu s-a putut parsa date_json pentru audit; se folosește payload implicit.")
    return payload_audit_implicit()


def _extract_id(row: Any) -> int | None:
    if not row:
        return None
    val = row["id"] if isinstance(row, dict) else row[0]
    return int(val) if val is not None else None


def _invalideaza_cache_entitati(firme: bool = False, masini: bool = False) -> None:
    targets: list[tuple[str, str, str]] = []
    if firme:
        targets.append(("repositories.firme_repository", "FirmeRepository", "get_all"))
    if masini:
        targets.append(("repositories.masini_repository", "MasiniRepository", "get_all"))
    for mod_name, cls_name, fn_name in targets:
        try:
            mod = importlib.import_module(mod_name)
            cls = getattr(mod, cls_name, None)
            fn = getattr(cls, fn_name, None) if cls else None
            clear_fn = getattr(fn, "clear", None) if fn else None
            if callable(clear_fn):
                clear_fn()
        except Exception:
            pass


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
            c.execute("ALTER TABLE masini_audituri ADD COLUMN IF NOT EXISTS este_incomplet BOOLEAN DEFAULT TRUE")

    @staticmethod
    def _asigura_coloana_incomplet_pe_tabele() -> None:
        with db_cursor() as c:
            for sql in (
                "ALTER TABLE firme ADD COLUMN IF NOT EXISTS incomplet BOOLEAN DEFAULT FALSE",
                "ALTER TABLE masini ADD COLUMN IF NOT EXISTS incomplet BOOLEAN DEFAULT FALSE",
            ):
                try:
                    c.execute("SAVEPOINT sp_alt_incomplet")
                    c.execute(sql)
                    c.execute("RELEASE SAVEPOINT sp_alt_incomplet")
                except Exception as exc:
                    try:
                        c.execute("ROLLBACK TO SAVEPOINT sp_alt_incomplet")
                    except Exception:
                        pass
                    logger.warning("Nu s-a putut verifica/adăuga coloana 'incomplet': %s", exc)

    @staticmethod
    def gaseste_sau_creeaza_firma_incompleta(nume_firma: str) -> tuple[int, bool]:
        """Returnează (firma_id, a_fost_creata)."""
        nume = (nume_firma or "").strip()
        if not nume:
            raise ValueError("Numele firmei nu poate fi gol.")

        AuditMasinaRepository._asigura_coloana_incomplet_pe_tabele()
        placeholder = "---"

        with db_cursor(commit=True) as c:
            c.execute(
                "SELECT id FROM firme WHERE LOWER(TRIM(nume_firma)) = LOWER(%s) LIMIT 1",
                (nume,),
            )
            row = c.fetchone()
            existing_id = _extract_id(row)
            if existing_id is not None:
                return existing_id, False

            try:
                c.execute("SAVEPOINT sp_insert_firma")
                c.execute(
                    """
                    INSERT INTO firme (nume_firma, nume_persoana, email, incomplet)
                    VALUES (%s, %s, %s, TRUE)
                    RETURNING id
                    """,
                    (nume, placeholder, placeholder),
                )
                firma_id = _extract_id(c.fetchone())
                c.execute("RELEASE SAVEPOINT sp_insert_firma")
            except Exception as exc:
                logger.warning("Fallback la INSERT firmă incompletă pentru '%s': %s", nume, exc)
                c.execute("ROLLBACK TO SAVEPOINT sp_insert_firma")
                c.execute(
                    """
                    INSERT INTO firme (nume_firma, nume_persoana, email)
                    VALUES (%s, %s, %s)
                    RETURNING id
                    """,
                    (nume, placeholder, placeholder),
                )
                firma_id = _extract_id(c.fetchone())

        _invalideaza_cache_entitati(firme=True)
        if firma_id is None:
            raise RuntimeError(f"Nu s-a putut crea firma '{nume}'.")
        return firma_id, True

    @staticmethod
    def gaseste_sau_creeaza_masina_incompleta(
        *,
        firma_id: int | None,
        denumire_masina: str,
        model_serie: str = "",
        locatie_sectie: str = "",
    ) -> tuple[int | None, bool]:
        den = str(denumire_masina or "").strip()
        if not den:
            return None, False

        AuditMasinaRepository._asigura_coloana_incomplet_pe_tabele()
        placeholder = "---"
        serie_curat = str(model_serie or "").strip() or placeholder
        loc_curat = str(locatie_sectie or "").strip() or placeholder
        tip_curat = serie_curat

        with db_cursor(commit=True) as c:
            if firma_id is not None:
                c.execute(
                    "SELECT id FROM masini WHERE firma_id = %s AND LOWER(TRIM(denumire)) = LOWER(%s) LIMIT 1",
                    (int(firma_id), den),
                )
            else:
                c.execute(
                    "SELECT id FROM masini WHERE LOWER(TRIM(denumire)) = LOWER(%s) LIMIT 1",
                    (den,),
                )
            row = c.fetchone()
            existing_id = _extract_id(row)
            if existing_id is not None:
                return existing_id, False

            try:
                c.execute("SAVEPOINT sp_insert_masina")
                c.execute(
                    """
                    INSERT INTO masini (
                        firma_id, denumire, tip_masina, serie, locatie_utilaj,
                        fara_intretinere, incomplet
                    )
                    VALUES (%s, %s, %s, %s, %s, TRUE, TRUE)
                    RETURNING id
                    """,
                    (firma_id, den, tip_curat, serie_curat, loc_curat),
                )
                masina_id = _extract_id(c.fetchone())
                c.execute("RELEASE SAVEPOINT sp_insert_masina")
            except Exception as exc:
                logger.warning("Fallback la INSERT mașină incompletă pentru '%s': %s", den, exc)
                c.execute("ROLLBACK TO SAVEPOINT sp_insert_masina")
                c.execute(
                    """
                    INSERT INTO masini (firma_id, denumire, tip_masina, serie, fara_intretinere)
                    VALUES (%s, %s, %s, %s, TRUE)
                    RETURNING id
                    """,
                    (firma_id, den, tip_curat, serie_curat),
                )
                masina_id = _extract_id(c.fetchone())

        _invalideaza_cache_entitati(masini=True)
        return masina_id, True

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
                upd_id = _extract_id(c.fetchone())
                if upd_id is not None:
                    return upd_id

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
            new_id = _extract_id(c.fetchone())
            if new_id is None:
                raise RuntimeError("Nu s-a putut salva auditul în masini_audituri.")
            return new_id

    @staticmethod
    def seteaza_stare_incomplet(audit_id: int, este_incomplet: bool) -> None:
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini_audituri
                SET este_incomplet = %s,
                    actualizat_la = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (bool(este_incomplet), int(audit_id)),
            )

    @staticmethod
    def get_ultimul_audit_incomplet() -> dict[str, Any] | None:
        """
        Returnează cel mai recent audit lăsat INCOMPLET (util când revii după 60+ minute
        sau după reinițializarea sesiunii din browser).
        """
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute(
                """
                SELECT id, firma_id, masina_id, firma_nume, masina_nume,
                       nr_raport, data_audit, status_general, este_incomplet,
                       actualizat_la, date_json
                FROM masini_audituri
                WHERE COALESCE(este_incomplet, TRUE) = TRUE
                ORDER BY actualizat_la DESC, id DESC
                LIMIT 1
                """
            )
            row = c.fetchone()
        if not row:
            return None
        d = dict(row)
        d["date_dict"] = _parse_date_json(d.get("date_json"))
        return d

    @staticmethod
    def get_lista_audituri(limit: int = 30) -> list[dict[str, Any]]:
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
                (max(1, int(limit)),),
            )
            rows = [dict(r) for r in (c.fetchall() or [])]

        for r in rows:
            r["date_dict"] = _parse_date_json(r.get("date_json"))
        return rows

    @staticmethod
    def get_audituri_pentru_masina(masina_id: int, masina_nume: str = "") -> list[dict[str, Any]]:
        """
        Returnează auditurile unei mașini (pentru afișare în fișa mașinii la reparații și întreținere).
        """
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            if masina_nume.strip():
                c.execute(
                    """
                    SELECT id, firma_nume, masina_nume, nr_raport, data_audit,
                           status_general, este_incomplet, date_json
                    FROM masini_audituri
                    WHERE masina_id = %s
                       OR LOWER(TRIM(masina_nume)) = LOWER(%s)
                    ORDER BY data_audit DESC, id DESC
                    LIMIT 20
                    """,
                    (int(masina_id), masina_nume.strip()),
                )
            else:
                c.execute(
                    """
                    SELECT id, firma_nume, masina_nume, nr_raport, data_audit,
                           status_general, este_incomplet, date_json
                    FROM masini_audituri
                    WHERE masina_id = %s
                    ORDER BY data_audit DESC, id DESC
                    LIMIT 20
                    """,
                    (int(masina_id),),
                )
            rows = [dict(r) for r in (c.fetchall() or [])]

        for r in rows:
            r["date_dict"] = _parse_date_json(r.get("date_json"))
        return rows

    @staticmethod
    def sterge_audit(audit_id: int) -> None:
        AuditMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute("DELETE FROM masini_audituri WHERE id = %s", (int(audit_id),))