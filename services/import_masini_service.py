# ----------------------------------------------------------
# ----- services/import_masini_service.py ------------------
# ----------------------------------------------------------
"""
Serviciu separat și idempotent pentru importul mașinilor / utilajelor
în NexInd CMMS dintr-un dicționar / JSON structurat, fără a suprascrie
mașini asemănătoare.
"""

from __future__ import annotations

from typing import Any

from config import db_cursor
from repositories.masini_repository import ALL_SISTEME_DEFAULT, MasiniRepository
from repositories.structura_masina_repository import StructuraMasinaRepository

MODURI_CONFLICT_MASINA: tuple[str, ...] = ("sar", "eroare", "actualizeaza", "nou")


def curata_text_import(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).split()).strip()


def cauta_masina_existenta(firma_id: int, denumire: str, serie: str) -> dict[str, Any] | None:
    """
    Evită confundarea a două mașini asemănătoare:
    - Dacă există 'serie' (serie fabricație / nr. inventar / cod unic), caută strict după (firma_id, serie).
    - Dacă nu există 'serie', caută după (firma_id, denumire).
    """
    fid = int(firma_id)
    den_curat = curata_text_import(denumire)
    ser_curat = curata_text_import(serie)

    with db_cursor() as c:
        if ser_curat:
            c.execute(
                """
                SELECT id, denumire, serie
                FROM masini
                WHERE firma_id = %s
                  AND LOWER(TRIM(COALESCE(serie, ''))) = LOWER(%s)
                ORDER BY id ASC
                LIMIT 1
                """,
                (fid, ser_curat),
            )
            row = c.fetchone()
            return dict(row) if row else None

        c.execute(
            """
            SELECT id, denumire, serie
            FROM masini
            WHERE firma_id = %s
              AND LOWER(TRIM(denumire)) = LOWER(%s)
            ORDER BY id ASC
            LIMIT 1
            """,
            (fid, den_curat),
        )
        row = c.fetchone()
        return dict(row) if row else None


def actualizeaza_parametri_tehnici_masina(masina_id: int, spec: dict[str, Any]) -> None:
    param_raw = spec.get("parametri_tehnici")
    parametri_tehnici = dict(param_raw) if isinstance(param_raw, dict) else {}

    MasiniRepository.update_parametri_echipament(
        int(masina_id),
        alimentare_electrica=curata_text_import(spec.get("alimentare_electrica")),
        presiune_lucru=curata_text_import(spec.get("presiune_lucru")),
        locatie_utilaj=curata_text_import(spec.get("locatie_utilaj")),
        tipuri_fluide=curata_text_import(spec.get("tipuri_fluide")),
        observatii_tehnice=curata_text_import(spec.get("observatii_tehnice")),
        parametri_tehnici=parametri_tehnici,
    )


def asigura_masina(firma_id: int, spec: dict[str, Any], mod_conflict: str = "sar") -> tuple[int, str]:
    """
    Returnează (masina_id, actiune_efectuata):
    actiune_efectuata poate fi: 'creat', 'actualizat', 'sarit'.
    """
    mod_norm = curata_text_import(mod_conflict).lower() or "sar"
    if mod_norm not in MODURI_CONFLICT_MASINA:
        raise ValueError(f"Mod conflict invalid '{mod_norm}'. Valori permise: {MODURI_CONFLICT_MASINA}")

    denumire = curata_text_import(spec.get("denumire"))
    if not denumire:
        raise ValueError("Câmpul 'masina.denumire' este obligatoriu.")

    serie = curata_text_import(spec.get("serie"))
    existing = None if mod_norm == "nou" else cauta_masina_existenta(firma_id, denumire, serie)

    if existing:
        mid = int(existing["id"])
        ex_den = str(existing.get("denumire") or "")
        ex_ser = str(existing.get("serie") or "")

        if mod_norm == "eroare":
            raise RuntimeError(
                f"Conflict la import: există deja mașina ID={mid} ('{ex_den}', serie='{ex_ser}'). "
                "Nu s-a suprascris nimic."
            )
        if mod_norm == "sar":
            return mid, "sarit"
        if mod_norm == "actualizeaza":
            actualizeaza_parametri_tehnici_masina(mid, spec)
            return mid, "actualizat"

    tip_masina = curata_text_import(spec.get("tip_masina"))
    tip_intretinere = curata_text_import(spec.get("tip_intretinere")) or "Lunară"
    fara_intretinere = bool(spec.get("fara_intretinere", True))
    interval_zile = 0 if fara_intretinere else max(0, int(spec.get("interval_intretinere_zile") or 0))
    ultima_intretinere = None if fara_intretinere else spec.get("ultima_intretinere")
    data_intretinere = None if fara_intretinere else spec.get("data_intretinere")

    MasiniRepository.insert(
        {
            "firma_id": int(firma_id),
            "denumire": denumire,
            "tip_masina": tip_masina,
            "serie": serie,
            "tip_intretinere": tip_intretinere,
            "data_intretinere": data_intretinere,
            "fara_intretinere": fara_intretinere,
            "interval_intretinere_zile": interval_zile,
            "ultima_intretinere": ultima_intretinere,
            "sisteme_active": ALL_SISTEME_DEFAULT,
        }
    )

    with db_cursor() as c:
        if serie:
            c.execute(
                """
                SELECT id FROM masini
                WHERE firma_id = %s AND LOWER(TRIM(COALESCE(serie, ''))) = LOWER(%s)
                ORDER BY id DESC LIMIT 1
                """,
                (int(firma_id), serie),
            )
        else:
            c.execute(
                """
                SELECT id FROM masini
                WHERE firma_id = %s AND LOWER(TRIM(denumire)) = LOWER(%s)
                ORDER BY id DESC LIMIT 1
                """,
                (int(firma_id), denumire),
            )
        row = c.fetchone()
        if not row:
            raise RuntimeError(f"Nu s-a putut regăsi mașina '{denumire}' după inserare.")
        masina_id = int(row["id"])

    actualizeaza_parametri_tehnici_masina(masina_id, spec)
    return masina_id, "creat"


def _gaseste_sau_creeaza_nod(
    firma_id: int,
    masina_id: int,
    parinte_id: int | None,
    nod_spec: dict[str, Any],
) -> int:
    denumire = curata_text_import(nod_spec.get("denumire"))
    if not denumire:
        raise ValueError("Fiecare nod din 'structura' trebuie să aibă 'denumire'.")
    cod_intern = curata_text_import(nod_spec.get("cod_intern"))
    descriere = curata_text_import(nod_spec.get("descriere"))

    with db_cursor() as c:
        if parinte_id is None:
            c.execute(
                """
                SELECT id FROM masini_subansambluri
                WHERE masina_id = %s AND parinte_id IS NULL
                  AND (
                      LOWER(TRIM(denumire)) = LOWER(%s)
                      OR (%s <> '' AND LOWER(TRIM(COALESCE(cod_intern, ''))) = LOWER(%s))
                  )
                ORDER BY id ASC LIMIT 1
                """,
                (int(masina_id), denumire, cod_intern, cod_intern),
            )
        else:
            c.execute(
                """
                SELECT id FROM masini_subansambluri
                WHERE masina_id = %s AND parinte_id = %s
                  AND (
                      LOWER(TRIM(denumire)) = LOWER(%s)
                      OR (%s <> '' AND LOWER(TRIM(COALESCE(cod_intern, ''))) = LOWER(%s))
                  )
                ORDER BY id ASC LIMIT 1
                """,
                (int(masina_id), int(parinte_id), denumire, cod_intern, cod_intern),
            )
        row = c.fetchone()
        if row:
            return int(row["id"])

    return int(
        StructuraMasinaRepository.adauga_nod_structura(
            firma_id=int(firma_id),
            masina_id=int(masina_id),
            parinte_id=parinte_id,
            denumire=denumire,
            cod_intern=cod_intern,
            descriere=descriere,
        )
    )


def _asigura_piesa_pe_nod(firma_id: int, masina_id: int, subansamblu_id: int, piesa: dict[str, Any]) -> None:
    den_piesa = curata_text_import(piesa.get("denumire_piesa"))
    if not den_piesa:
        return

    with db_cursor() as c:
        c.execute(
            """
            SELECT id FROM masini_subansamblu_piese
            WHERE subansamblu_id = %s AND LOWER(TRIM(denumire_piesa)) = LOWER(%s)
            LIMIT 1
            """,
            (int(subansamblu_id), den_piesa),
        )
        if c.fetchone():
            return

    try:
        cant_val = float(piesa.get("cantitate", 1.0) if piesa.get("cantitate") is not None else 1.0)
    except (TypeError, ValueError):
        cant_val = 1.0

    StructuraMasinaRepository.adauga_piesa_subansamblu(
        firma_id=int(firma_id),
        masina_id=int(masina_id),
        subansamblu_id=int(subansamblu_id),
        piesa_id=None,
        denumire_piesa=den_piesa,
        cod_producator=curata_text_import(piesa.get("cod_producator")),
        cod_achizitie=curata_text_import(piesa.get("cod_achizitie")),
        furnizor=curata_text_import(piesa.get("furnizor")),
        proprietati=curata_text_import(piesa.get("proprietati")),
        cantitate=cant_val,
    )


def _asigura_parametru_pe_nod(firma_id: int, masina_id: int, subansamblu_id: int, prm: dict[str, Any]) -> None:
    den_prm = curata_text_import(prm.get("denumire_parametru"))
    if not den_prm:
        return

    with db_cursor() as c:
        c.execute(
            """
            SELECT id FROM masini_subansamblu_parametri
            WHERE subansamblu_id = %s AND LOWER(TRIM(denumire_parametru)) = LOWER(%s)
            LIMIT 1
            """,
            (int(subansamblu_id), den_prm),
        )
        if c.fetchone():
            return

    StructuraMasinaRepository.adauga_parametru_subansamblu(
        firma_id=int(firma_id),
        masina_id=int(masina_id),
        subansamblu_id=int(subansamblu_id),
        piesa_asociata_id=None,
        denumire_parametru=den_prm,
        tip_parametru=curata_text_import(prm.get("tip_parametru")) or "Măsurătoare / Senzor",
        unitate_masura=curata_text_import(prm.get("unitate_masura")),
        operator_prag=curata_text_import(prm.get("operator_prag")) or ">=",
        prag_min=prm.get("prag_min"),
        prag_max=prm.get("prag_max"),
        valoare_referinta_text=curata_text_import(prm.get("valoare_referinta_text")),
        valoare_curenta=prm.get("valoare_curenta"),
        valoare_curenta_text="",
        interval_zile=max(0, int(prm.get("interval_zile") or 0)),
        zile_termen_reactie=max(0, int(prm.get("zile_termen_reactie") or 3)),
        sarcina_preventiva=curata_text_import(prm.get("sarcina_preventiva")) or f"Verificare {den_prm}",
    )


def _importa_ramura(firma_id: int, masina_id: int, parinte_id: int | None, nod_spec: dict[str, Any]) -> None:
    nod_id = _gaseste_sau_creeaza_nod(firma_id, masina_id, parinte_id, nod_spec)
    for ps in nod_spec.get("piese") or []:
        if isinstance(ps, dict):
            _asigura_piesa_pe_nod(firma_id, masina_id, nod_id, ps)
    for prm in nod_spec.get("parametri") or []:
        if isinstance(prm, dict):
            _asigura_parametru_pe_nod(firma_id, masina_id, nod_id, prm)
    for copil in nod_spec.get("subsubansambluri") or []:
        if isinstance(copil, dict):
            _importa_ramura(firma_id, masina_id, nod_id, copil)


def importa_date_masina(
    firma_id: int,
    data: dict[str, Any],
    mod_conflict_override: str | None = None,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Structura JSON trebuie să fie un obiect.")

    masina_spec = data.get("masina")
    if not isinstance(masina_spec, dict):
        raise ValueError("Lipsește sau este invalid obiectul 'masina'.")

    mod_raw = mod_conflict_override or data.get("mod_conflict") or "sar"
    mod_conflict = curata_text_import(mod_raw).lower()
    if mod_conflict not in MODURI_CONFLICT_MASINA:
        raise ValueError(f"Mod conflict invalid '{mod_conflict}'. Valori permise: {MODURI_CONFLICT_MASINA}")

    StructuraMasinaRepository.ensure_tables()
    masina_id, actiune = asigura_masina(int(firma_id), masina_spec, mod_conflict)

    if actiune != "sarit":
        for sub in data.get("structura") or []:
            if isinstance(sub, dict):
                _importa_ramura(int(firma_id), masina_id, None, sub)

    try:
        MasiniRepository.get_all.clear()
    except Exception:
        pass

    return {
        "status": "ok",
        "actiune": actiune,
        "mod_conflict": mod_conflict,
        "firma_id": int(firma_id),
        "masina_id": masina_id,
        "denumire_masina": curata_text_import(masina_spec.get("denumire")),
        "serie": curata_text_import(masina_spec.get("serie")),
    }