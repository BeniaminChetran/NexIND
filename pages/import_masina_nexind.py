# ----------------------------------------------------------
# ----- import_masina_nexind.py ----------------------------
# ----------------------------------------------------------
"""
Script universal și idempotent pentru importul oricărei mașini / utilaj
în NexInd CMMS dintr-un fișier JSON structurat, cu protecție împotriva
suprascrierii mașinilor asemănătoare.

Rulare din rădăcina proiectului NexInd:
    python import_masina_nexind.py cale/catre/masina.json
    python import_masina_nexind.py cale/catre/masina.json --mod-conflict sar
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import db_cursor  # noqa: E402
from repositories.masini_repository import ALL_SISTEME_DEFAULT, MasiniRepository  # noqa: E402
from repositories.structura_masina_repository import StructuraMasinaRepository  # noqa: E402

MODURI_CONFLICT = ("sar", "eroare", "actualizeaza", "nou")


def _curata_str(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).split()).strip()


def _rezolva_firma(firma_nume: str, firma_id: Any) -> tuple[int, str]:
    nume_curat = _curata_str(firma_nume)
    with db_cursor() as c:
        if nume_curat:
            c.execute(
                "SELECT id, nume_firma FROM firme WHERE LOWER(TRIM(nume_firma)) = LOWER(%s) LIMIT 1",
                (nume_curat,),
            )
            row = c.fetchone()
            if not row:
                raise RuntimeError(f"Firma '{nume_curat}' nu a fost găsită în tabela 'firme'.")
            return int(row["id"]), str(row["nume_firma"])

        if firma_id is not None and str(firma_id).strip() != "":
            fid = int(firma_id)
            c.execute("SELECT id, nume_firma FROM firme WHERE id = %s LIMIT 1", (fid,))
            row = c.fetchone()
            if not row:
                raise RuntimeError(f"Firma cu ID={fid} nu a fost găsită în tabela 'firme'.")
            return int(row["id"]), str(row["nume_firma"])

        c.execute("SELECT id, nume_firma FROM firme ORDER BY id ASC LIMIT 1")
        row = c.fetchone()
        if not row:
            raise RuntimeError("Nu există nicio firmă în tabela 'firme'.")
        return int(row["id"]), str(row["nume_firma"])


def _cauta_masina_existenta(firma_id: int, denumire: str, serie: str) -> dict[str, Any] | None:
    """
    Evită confundarea a două mașini asemănătoare:
    - Dacă există 'serie' (ex. serie fabricație / nr. inventar / VIN), caută strict după (firma_id, serie).
    - Dacă nu există 'serie', caută după (firma_id, denumire).
    """
    with db_cursor() as c:
        if serie:
            c.execute(
                """
                SELECT id, denumire, serie
                FROM masini
                WHERE firma_id = %s
                  AND LOWER(TRIM(COALESCE(serie, ''))) = LOWER(%s)
                ORDER BY id ASC
                LIMIT 1
                """,
                (firma_id, serie),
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
            (firma_id, denumire),
        )
        row = c.fetchone()
        return dict(row) if row else None


def _actualizeaza_parametri_tehnici_masina(masina_id: int, spec: dict[str, Any]) -> None:
    param_raw = spec.get("parametri_tehnici")
    parametri_tehnici = dict(param_raw) if isinstance(param_raw, dict) else {}

    MasiniRepository.update_parametri_echipament(
        int(masina_id),
        alimentare_electrica=_curata_str(spec.get("alimentare_electrica")),
        presiune_lucru=_curata_str(spec.get("presiune_lucru")),
        locatie_utilaj=_curata_str(spec.get("locatie_utilaj")),
        tipuri_fluide=_curata_str(spec.get("tipuri_fluide")),
        observatii_tehnice=_curata_str(spec.get("observatii_tehnice")),
        parametri_tehnici=parametri_tehnici,
    )


def _asigura_masina(
    firma_id: int,
    spec: dict[str, Any],
    mod_conflict: str,
) -> tuple[int, str]:
    """
    Returnează (masina_id, actiune_efectuata):
    actiune_efectuata poate fi: 'creat', 'actualizat', 'sarit' (nu suprascrie).
    """
    denumire = _curata_str(spec.get("denumire"))
    if not denumire:
        raise ValueError("Câmpul 'masina.denumire' este obligatoriu.")

    serie = _curata_str(spec.get("serie"))
    existing = None if mod_conflict == "nou" else _cauta_masina_existenta(firma_id, denumire, serie)

    if existing:
        mid = int(existing["id"])
        ex_den = str(existing.get("denumire") or "")
        ex_ser = str(existing.get("serie") or "")

        if mod_conflict == "eroare":
            raise RuntimeError(
                f"Conflict la import: există deja mașina ID={mid} ('{ex_den}', serie='{ex_ser}'). "
                "Nu s-a suprascris nimic."
            )

        if mod_conflict == "sar":
            return mid, "sarit"

        if mod_conflict == "actualizeaza":
            _actualizeaza_parametri_tehnici_masina(mid, spec)
            return mid, "actualizat"

    tip_masina = _curata_str(spec.get("tip_masina"))
    tip_intretinere = _curata_str(spec.get("tip_intretinere")) or "Lunară"
    fara_intretinere = bool(spec.get("fara_intretinere", True))
    interval_zile = 0 if fara_intretinere else max(0, int(spec.get("interval_intretinere_zile") or 0))
    ultima_intretinere = None if fara_intretinere else spec.get("ultima_intretinere")
    data_intretinere = None if fara_intretinere else spec.get("data_intretinere")

    MasiniRepository.insert(
        {
            "firma_id": firma_id,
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
                (firma_id, serie),
            )
        else:
            c.execute(
                """
                SELECT id FROM masini
                WHERE firma_id = %s AND LOWER(TRIM(denumire)) = LOWER(%s)
                ORDER BY id DESC LIMIT 1
                """,
                (firma_id, denumire),
            )
        row = c.fetchone()
        if not row:
            raise RuntimeError(f"Nu s-a putut regăsi mașina '{denumire}' după inserare.")
        masina_id = int(row["id"])

    _actualizeaza_parametri_tehnici_masina(masina_id, spec)
    return masina_id, "creat"


def _gaseste_sau_creeaza_nod(
    firma_id: int,
    masina_id: int,
    parinte_id: int | None,
    nod_spec: dict[str, Any],
) -> int:
    denumire = _curata_str(nod_spec.get("denumire"))
    if not denumire:
        raise ValueError("Fiecare nod din 'structura' trebuie să aibă 'denumire'.")
    cod_intern = _curata_str(nod_spec.get("cod_intern"))
    descriere = _curata_str(nod_spec.get("descriere"))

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
                (masina_id, denumire, cod_intern, cod_intern),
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
                (masina_id, parinte_id, denumire, cod_intern, cod_intern),
            )
        row = c.fetchone()
        if row:
            return int(row["id"])

    new_id = StructuraMasinaRepository.adauga_nod_structura(
        firma_id=firma_id,
        masina_id=masina_id,
        parinte_id=parinte_id,
        denumire=denumire,
        cod_intern=cod_intern,
        descriere=descriere,
    )
    return int(new_id)


def _asigura_piesa_pe_nod(firma_id: int, masina_id: int, subansamblu_id: int, piesa: dict[str, Any]) -> None:
    den_piesa = _curata_str(piesa.get("denumire_piesa"))
    if not den_piesa:
        return

    with db_cursor() as c:
        c.execute(
            """
            SELECT id FROM masini_subansamblu_piese
            WHERE subansamblu_id = %s AND LOWER(TRIM(denumire_piesa)) = LOWER(%s)
            LIMIT 1
            """,
            (subansamblu_id, den_piesa),
        )
        if c.fetchone():
            return

    cant_raw = piesa.get("cantitate", 1.0)
    try:
        cant_val = float(cant_raw if cant_raw is not None else 1.0)
    except (TypeError, ValueError):
        cant_val = 1.0

    StructuraMasinaRepository.adauga_piesa_subansamblu(
        firma_id=firma_id,
        masina_id=masina_id,
        subansamblu_id=subansamblu_id,
        piesa_id=None,
        denumire_piesa=den_piesa,
        cod_producator=_curata_str(piesa.get("cod_producator")),
        cod_achizitie=_curata_str(piesa.get("cod_achizitie")),
        furnizor=_curata_str(piesa.get("furnizor")),
        proprietati=_curata_str(piesa.get("proprietati")),
        cantitate=cant_val,
    )


def _asigura_parametru_pe_nod(firma_id: int, masina_id: int, subansamblu_id: int, prm: dict[str, Any]) -> None:
    den_prm = _curata_str(prm.get("denumire_parametru"))
    if not den_prm:
        return

    with db_cursor() as c:
        c.execute(
            """
            SELECT id FROM masini_subansamblu_parametri
            WHERE subansamblu_id = %s AND LOWER(TRIM(denumire_parametru)) = LOWER(%s)
            LIMIT 1
            """,
            (subansamblu_id, den_prm),
        )
        if c.fetchone():
            return

    StructuraMasinaRepository.adauga_parametru_subansamblu(
        firma_id=firma_id,
        masina_id=masina_id,
        subansamblu_id=subansamblu_id,
        piesa_asociata_id=None,
        denumire_parametru=den_prm,
        tip_parametru=_curata_str(prm.get("tip_parametru")) or "Măsurătoare / Senzor",
        unitate_masura=_curata_str(prm.get("unitate_masura")),
        operator_prag=_curata_str(prm.get("operator_prag")) or ">=",
        prag_min=prm.get("prag_min"),
        prag_max=prm.get("prag_max"),
        valoare_referinta_text=_curata_str(prm.get("valoare_referinta_text")),
        valoare_curenta=prm.get("valoare_curenta"),
        valoare_curenta_text="",
        interval_zile=max(0, int(prm.get("interval_zile") or 0)),
        zile_termen_reactie=max(0, int(prm.get("zile_termen_reactie") or 3)),
        sarcina_preventiva=_curata_str(prm.get("sarcina_preventiva")) or f"Verificare {den_prm}",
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


def importa_din_json(json_path: Path, mod_conflict_override: str | None = None) -> dict[str, Any]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Fișierul JSON trebuie să conțină un obiect la nivel rădăcină.")

    mod_raw = mod_conflict_override or data.get("mod_conflict") or "sar"
    mod_conflict = _curata_str(mod_raw).lower()
    if mod_conflict not in MODURI_CONFLICT:
        raise ValueError(f"Mod conflict invalid '{mod_conflict}'. Valori permise: {MODURI_CONFLICT}")

    StructuraMasinaRepository.ensure_tables()
    firma_id, firma_nume = _rezolva_firma(
        str(data.get("firma_nume") or ""),
        data.get("firma_id"),
    )
    masina_spec = data.get("masina")
    if not isinstance(masina_spec, dict):
        raise ValueError("Lipsă sau format invalid pentru cheia 'masina'.")

    masina_id, actiune = _asigura_masina(firma_id, masina_spec, mod_conflict)

    if actiune != "sarit":
        for sub in data.get("structura") or []:
            if isinstance(sub, dict):
                _importa_ramura(firma_id, masina_id, None, sub)

    return {
        "status": "ok",
        "actiune": actiune,
        "mod_conflict": mod_conflict,
        "fisier": str(json_path),
        "firma_id": firma_id,
        "firma_nume": firma_nume,
        "masina_id": masina_id,
        "denumire_masina": _curata_str(masina_spec.get("denumire")),
        "serie": _curata_str(masina_spec.get("serie")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Importă o mașină în NexInd CMMS dintr-un fișier JSON fără a suprascrie utilaje asemănătoare."
    )
    parser.add_argument("json_file", help="Calea către fișierul JSON de import")
    parser.add_argument(
        "--mod-conflict",
        choices=list(MODURI_CONFLICT),
        default=None,
        help="Comportament la potrivire existentă: 'sar' (implicit), 'eroare', 'actualizeaza' sau 'nou'.",
    )
    args = parser.parse_args()

    rezultat = importa_din_json(Path(args.json_file), args.mod_conflict)
    print(json.dumps(rezultat, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()