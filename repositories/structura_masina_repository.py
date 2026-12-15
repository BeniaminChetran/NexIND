# ----------------------------------------------------------
# ------- repositories/structura_masina_repository.py ------
# ----------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime, timedelta
import streamlit as st
from config import db_cursor

OPERATORI_PRAG_PARAMETRU = (
    ">= (La atingere / depășire maxim)",
    "<= (Sub prag minim)",
    "Interval (Min - Max)",
    "La interval de zile (periodic)",
    "Diferit de valoarea de referință",
)

TIPURI_PARAMETRU_SUBANSAMBLU = (
    "Cumulativ / Contor (ore, cicluri, km)",
    "Măsurătoare / Senzor (temp., presiune, vibrații, %)",
    "Periodic / Timp (zile de funcționare)",
    "Stare / Calitate (vizual, joc, uzură)",
)


def _to_float_or_none(val) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _to_date_or_none(val) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def evalueaza_declansare_parametru(param: dict, ref_date: date | None = None) -> dict:
    """
    Evaluează un parametru definit pe un subansamblu / subsubansamblu.
    Returnează:
      - declansat (bool)
      - motiv (str)
      - data_scadenta_efectiva (date | None)
      - zile_ramase (int | None)
    """
    azi = ref_date or date.today()
    operator = str(param.get("operator_prag") or ">= (La atingere / depășire maxim)").strip()
    val_curenta = _to_float_or_none(param.get("valoare_curenta"))
    prag_min = _to_float_or_none(param.get("prag_min"))
    prag_max = _to_float_or_none(param.get("prag_max"))
    val_ref_text = str(param.get("valoare_referinta_text") or "").strip()
    val_cur_text = str(param.get("valoare_curenta_text") or "").strip()

    data_scad = _to_date_or_none(param.get("data_scadenta"))
    interval_zile = int(param.get("interval_zile") or 0)
    ultima_revizie = _to_date_or_none(param.get("ultima_resetare"))

    if data_scad is None and interval_zile > 0:
        baza = ultima_revizie or _to_date_or_none(param.get("creat_la")) or azi
        data_scad = baza + timedelta(days=interval_zile)

    declansat = False
    motiv = "În parametri normali"

    if operator.startswith(">="):
        if val_curenta is not None and prag_max is not None and val_curenta >= prag_max:
            declansat = True
            motiv = f"Valoare {val_curenta:g} >= prag {prag_max:g}"
    elif operator.startswith("<="):
        if val_curenta is not None and prag_min is not None and val_curenta <= prag_min:
            declansat = True
            motiv = f"Valoare {val_curenta:g} <= minim {prag_min:g}"
    elif operator.startswith("Interval"):
        if val_curenta is not None:
            if prag_min is not None and val_curenta < prag_min:
                declansat = True
                motiv = f"Sub interval ({val_curenta:g} < {prag_min:g})"
            elif prag_max is not None and val_curenta > prag_max:
                declansat = True
                motiv = f"Peste interval ({val_curenta:g} > {prag_max:g})"
    elif operator.startswith("La interval de zile"):
        if data_scad is not None and data_scad <= azi:
            declansat = True
            motiv = f"Interval de {interval_zile} zile atins ({data_scad.isoformat()})"
    elif operator.startswith("Diferit"):
        cur_cmp = val_cur_text or (f"{val_curenta:g}" if val_curenta is not None else "")
        if cur_cmp and val_ref_text and cur_cmp.strip().lower() != val_ref_text.strip().lower():
            declansat = True
            motiv = f"Valoare '{cur_cmp}' != referință '{val_ref_text}'"

    # Dacă parametrul a fost declanșat prin depășire de prag și nu are dată explicită,
    # folosim termenul de reacție (sau data curentă) ca scadență efectivă în dashboard.
    data_scadenta_efectiva = data_scad
    if declansat and data_scadenta_efectiva is None:
        zile_reactie = max(0, int(param.get("zile_termen_reactie") or 0))
        data_scadenta_efectiva = azi + timedelta(days=zile_reactie)

    zile_ramase = (data_scadenta_efectiva - azi).days if data_scadenta_efectiva is not None else None

    return {
        "declansat": declansat,
        "motiv": motiv,
        "data_scadenta_efectiva": data_scadenta_efectiva,
        "zile_ramase": zile_ramase,
    }


class StructuraMasinaRepository:
    @staticmethod
    def ensure_tables() -> None:
        with db_cursor() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS masini_subansambluri (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER NOT NULL,
                    masina_id INTEGER NOT NULL,
                    parinte_id INTEGER NULL REFERENCES masini_subansambluri(id) ON DELETE CASCADE,
                    denumire TEXT NOT NULL,
                    cod_intern TEXT DEFAULT '',
                    descriere TEXT DEFAULT '',
                    ordine INTEGER DEFAULT 1,
                    creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS masini_subansamblu_piese (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER NOT NULL,
                    masina_id INTEGER NOT NULL,
                    subansamblu_id INTEGER NOT NULL REFERENCES masini_subansambluri(id) ON DELETE CASCADE,
                    piesa_id INTEGER NULL,
                    denumire_piesa TEXT NOT NULL,
                    cod_producator TEXT DEFAULT '',
                    cod_achizitie TEXT DEFAULT '',
                    furnizor TEXT DEFAULT '',
                    proprietati TEXT DEFAULT '',
                    cantitate NUMERIC(12, 2) DEFAULT 1.0,
                    observatii TEXT DEFAULT '',
                    creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS masini_subansamblu_parametri (
                    id SERIAL PRIMARY KEY,
                    firma_id INTEGER NOT NULL,
                    masina_id INTEGER NOT NULL,
                    subansamblu_id INTEGER NOT NULL REFERENCES masini_subansambluri(id) ON DELETE CASCADE,
                    piesa_asociata_id INTEGER NULL REFERENCES masini_subansamblu_piese(id) ON DELETE SET NULL,
                    denumire_parametru TEXT NOT NULL,
                    tip_parametru TEXT DEFAULT 'Măsurătoare / Senzor (temp., presiune, vibrații, %)',
                    unitate_masura TEXT DEFAULT '',
                    operator_prag TEXT DEFAULT '>= (La atingere / depășire maxim)',
                    prag_min NUMERIC(14, 4) NULL,
                    prag_max NUMERIC(14, 4) NULL,
                    valoare_referinta_text TEXT DEFAULT '',
                    valoare_curenta NUMERIC(14, 4) NULL,
                    valoare_curenta_text TEXT DEFAULT '',
                    interval_zile INTEGER DEFAULT 0,
                    ultima_resetare DATE NULL,
                    data_scadenta DATE NULL,
                    zile_termen_reactie INTEGER DEFAULT 3,
                    sarcina_preventiva TEXT NOT NULL,
                    activ BOOLEAN DEFAULT TRUE,
                    ultima_masurare_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    creat_la TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

    @staticmethod
    def clear_cache() -> None:
        for fn in (
            StructuraMasinaRepository.get_structura_masina,
            StructuraMasinaRepository.get_scadente_preventive_perioada,
        ):
            if hasattr(fn, "clear"):
                try:
                    fn.clear()
                except Exception:
                    pass

    # ---------------- SUBANSAMBLURI & SUBSUBANSAMBLURI ----------------

    @staticmethod
    def adauga_nod_structura(
        *,
        firma_id: int,
        masina_id: int,
        denumire: str,
        parinte_id: int | None = None,
        cod_intern: str = "",
        descriere: str = "",
    ) -> int:
        StructuraMasinaRepository.ensure_tables()
        den_clean = str(denumire or "").strip()
        if not den_clean:
            raise ValueError("Denumirea subansamblului / subsubansamblului este obligatorie.")

        with db_cursor() as c:
            c.execute(
                """
                INSERT INTO masini_subansambluri (
                    firma_id, masina_id, parinte_id, denumire, cod_intern, descriere
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    int(firma_id),
                    int(masina_id),
                    int(parinte_id) if parinte_id is not None else None,
                    den_clean,
                    str(cod_intern or "").strip(),
                    str(descriere or "").strip(),
                ),
            )
            row = c.fetchone()
            new_id = int(row["id"] if isinstance(row, dict) else row[0])
        StructuraMasinaRepository.clear_cache()
        return new_id

    @staticmethod
    def actualizeaza_nod_structura(
        nod_id: int,
        *,
        denumire: str,
        cod_intern: str = "",
        descriere: str = "",
    ) -> None:
        StructuraMasinaRepository.ensure_tables()
        den_clean = str(denumire or "").strip()
        if not den_clean:
            raise ValueError("Denumirea nu poate fi goală.")
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini_subansambluri
                SET denumire = %s,
                    cod_intern = %s,
                    descriere = %s
                WHERE id = %s
                """,
                (
                    den_clean,
                    str(cod_intern or "").strip(),
                    str(descriere or "").strip(),
                    int(nod_id),
                ),
            )
        StructuraMasinaRepository.clear_cache()

    @staticmethod
    def sterge_nod_structura(nod_id: int) -> None:
        StructuraMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute("DELETE FROM masini_subansambluri WHERE id = %s", (int(nod_id),))
        StructuraMasinaRepository.clear_cache()

    # ---------------- PIESE PE SUBANSAMBLU / SUBSUBANSAMBLU ----------------

    @staticmethod
    def adauga_piesa_subansamblu(
        *,
        firma_id: int,
        masina_id: int,
        subansamblu_id: int,
        denumire_piesa: str,
        piesa_id: int | None = None,
        cod_producator: str = "",
        cod_achizitie: str = "",
        furnizor: str = "",
        proprietati: str = "",
        cantitate: float = 1.0,
        observatii: str = "",
    ) -> int:
        StructuraMasinaRepository.ensure_tables()
        den_clean = str(denumire_piesa or "").strip()
        if not den_clean:
            raise ValueError("Denumirea piesei este obligatorie.")

        with db_cursor() as c:
            c.execute(
                """
                INSERT INTO masini_subansamblu_piese (
                    firma_id, masina_id, subansamblu_id, piesa_id,
                    denumire_piesa, cod_producator, cod_achizitie,
                    furnizor, proprietati, cantitate, observatii
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    int(firma_id),
                    int(masina_id),
                    int(subansamblu_id),
                    int(piesa_id) if piesa_id is not None else None,
                    den_clean,
                    str(cod_producator or "").strip(),
                    str(cod_achizitie or "").strip(),
                    str(furnizor or "").strip(),
                    str(proprietati or "").strip(),
                    max(0.01, float(cantitate or 1.0)),
                    str(observatii or "").strip(),
                ),
            )
            row = c.fetchone()
            new_id = int(row["id"] if isinstance(row, dict) else row[0])
        StructuraMasinaRepository.clear_cache()
        return new_id

    @staticmethod
    def sterge_piesa_subansamblu(piesa_legatura_id: int) -> None:
        StructuraMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute("DELETE FROM masini_subansamblu_piese WHERE id = %s", (int(piesa_legatura_id),))
        StructuraMasinaRepository.clear_cache()

    # ---------------- PARAMETRI MULTIPLI PE SUBANSAMBLU / SUBSUBANSAMBLU ----------------

    @staticmethod
    def adauga_parametru_subansamblu(
        *,
        firma_id: int,
        masina_id: int,
        subansamblu_id: int,
        denumire_parametru: str,
        sarcina_preventiva: str,
        piesa_asociata_id: int | None = None,
        tip_parametru: str = TIPURI_PARAMETRU_SUBANSAMBLU[1],
        unitate_masura: str = "",
        operator_prag: str = OPERATORI_PRAG_PARAMETRU[0],
        prag_min: float | None = None,
        prag_max: float | None = None,
        valoare_referinta_text: str = "",
        valoare_curenta: float | None = None,
        valoare_curenta_text: str = "",
        interval_zile: int = 0,
        ultima_resetare: date | None = None,
        data_scadenta: date | None = None,
        zile_termen_reactie: int = 3,
    ) -> int:
        StructuraMasinaRepository.ensure_tables()
        den_p = str(denumire_parametru or "").strip()
        sarcina_p = str(sarcina_preventiva or "").strip()
        if not den_p:
            raise ValueError("Denumirea parametrului este obligatorie.")
        if not sarcina_p:
            raise ValueError("Descrierea sarcinii preventive declanșate este obligatorie.")

        int_z = max(0, int(interval_zile or 0))
        ult_res = ultima_resetare or date.today()
        scad_finala = data_scadenta
        if scad_finala is None and int_z > 0:
            scad_finala = ult_res + timedelta(days=int_z)

        with db_cursor() as c:
            c.execute(
                """
                INSERT INTO masini_subansamblu_parametri (
                    firma_id, masina_id, subansamblu_id, piesa_asociata_id,
                    denumire_parametru, tip_parametru, unitate_masura,
                    operator_prag, prag_min, prag_max,
                    valoare_referinta_text, valoare_curenta, valoare_curenta_text,
                    interval_zile, ultima_resetare, data_scadenta,
                    zile_termen_reactie, sarcina_preventiva, activ
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                RETURNING id
                """,
                (
                    int(firma_id),
                    int(masina_id),
                    int(subansamblu_id),
                    int(piesa_asociata_id) if piesa_asociata_id is not None else None,
                    den_p,
                    str(tip_parametru or "").strip(),
                    str(unitate_masura or "").strip(),
                    str(operator_prag or "").strip(),
                    prag_min,
                    prag_max,
                    str(valoare_referinta_text or "").strip(),
                    valoare_curenta,
                    str(valoare_curenta_text or "").strip(),
                    int_z,
                    ult_res,
                    scad_finala,
                    max(0, int(zile_termen_reactie or 0)),
                    sarcina_p,
                ),
            )
            row = c.fetchone()
            new_id = int(row["id"] if isinstance(row, dict) else row[0])
        StructuraMasinaRepository.clear_cache()
        return new_id

    @staticmethod
    def actualizeaza_valoare_parametru(
        param_id: int,
        *,
        valoare_curenta: float | None = None,
        valoare_curenta_text: str = "",
        data_scadenta: date | None = None,
        reseteaza_ciclu: bool = False,
        interval_zile: int | None = None,
    ) -> None:
        StructuraMasinaRepository.ensure_tables()
        with db_cursor() as c:
            if reseteaza_ciclu:
                azi = date.today()
                c.execute(
                    "SELECT interval_zile FROM masini_subansamblu_parametri WHERE id = %s",
                    (int(param_id),),
                )
                r = c.fetchone() or {}
                int_db = int((r["interval_zile"] if isinstance(r, dict) else r[0]) or 0)
                int_ef = int(interval_zile) if interval_zile is not None else int_db
                noua_scad = (azi + timedelta(days=int_ef)) if int_ef > 0 else data_scadenta
                c.execute(
                    """
                    UPDATE masini_subansamblu_parametri
                    SET valoare_curenta = %s,
                        valoare_curenta_text = %s,
                        ultima_resetare = %s,
                        data_scadenta = %s,
                        ultima_masurare_la = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (
                        valoare_curenta,
                        str(valoare_curenta_text or "").strip(),
                        azi,
                        noua_scad,
                        int(param_id),
                    ),
                )
            else:
                c.execute(
                    """
                    UPDATE masini_subansamblu_parametri
                    SET valoare_curenta = %s,
                        valoare_curenta_text = %s,
                        data_scadenta = %s,
                        ultima_masurare_la = CURRENT_TIMESTAMP
                    WHERE id = %s
                    """,
                    (
                        valoare_curenta,
                        str(valoare_curenta_text or "").strip(),
                        data_scadenta,
                        int(param_id),
                    ),
                )
        StructuraMasinaRepository.clear_cache()

    @staticmethod
    def sterge_parametru_subansamblu(param_id: int) -> None:
        StructuraMasinaRepository.ensure_tables()
        with db_cursor() as c:
            c.execute("DELETE FROM masini_subansamblu_parametri WHERE id = %s", (int(param_id),))
        StructuraMasinaRepository.clear_cache()

    # ---------------- CITIRE ARBORELUI COMPLET PE MAȘINĂ ----------------

    @staticmethod
    @st.cache_data(ttl=120, show_spinner=False)
    def get_structura_masina(masina_id: int) -> list[dict]:
        """
        Returnează lista subansamblurilor principale ale mașinii, fiecare având:
          - 'piese': listă piese asociate direct subansamblului
          - 'parametri': listă parametri (cu cheie 'evaluare') asociați subansamblului
          - 'subsubansambluri': listă subsubansambluri, fiecare cu 'piese' și 'parametri'
        """
        StructuraMasinaRepository.ensure_tables()
        mid = int(masina_id)

        with db_cursor() as c:
            c.execute(
                """
                SELECT *
                FROM masini_subansambluri
                WHERE masina_id = %s
                ORDER BY COALESCE(parinte_id, 0) ASC, ordine ASC, id ASC
                """,
                (mid,),
            )
            noduri = [dict(r) for r in (c.fetchall() or [])]

            c.execute(
                """
                SELECT *
                FROM masini_subansamblu_piese
                WHERE masina_id = %s
                ORDER BY id ASC
                """,
                (mid,),
            )
            piese_all = [dict(r) for r in (c.fetchall() or [])]

            c.execute(
                """
                SELECT p.*, ps.denumire_piesa AS piesa_asociata_nume,
                       ps.cod_achizitie AS piesa_asociata_cod_achizitie,
                       ps.cod_producator AS piesa_asociata_cod_producator
                FROM masini_subansamblu_parametri p
                LEFT JOIN masini_subansamblu_piese ps ON ps.id = p.piesa_asociata_id
                WHERE p.masina_id = %s
                ORDER BY p.id ASC
                """,
                (mid,),
            )
            param_all = [dict(r) for r in (c.fetchall() or [])]

        piese_by_sub: dict[int, list[dict]] = {}
        for ps in piese_all:
            sid = int(ps["subansamblu_id"])
            piese_by_sub.setdefault(sid, []).append(ps)

        param_by_sub: dict[int, list[dict]] = {}
        azi = date.today()
        for pr in param_all:
            sid = int(pr["subansamblu_id"])
            pr["evaluare"] = evalueaza_declansare_parametru(pr, azi)
            param_by_sub.setdefault(sid, []).append(pr)

        principale: list[dict] = []
        copii_by_parinte: dict[int, list[dict]] = {}

        for n in noduri:
            nid = int(n["id"])
            n["piese"] = piese_by_sub.get(nid, [])
            n["parametri"] = param_by_sub.get(nid, [])
            n["subsubansambluri"] = []
            pid = n.get("parinte_id")
            if pid is None:
                principale.append(n)
            else:
                copii_by_parinte.setdefault(int(pid), []).append(n)

        for p_nod in principale:
            p_nod["subsubansambluri"] = copii_by_parinte.get(int(p_nod["id"]), [])

        return principale

    # ---------------- SCADENȚE PREVENTIVE PENTRU DASHBOARD & DE FĂCUT ----------------

    @staticmethod
    @st.cache_data(ttl=120, show_spinner=False)
    def get_scadente_preventive_perioada(
        zile_inainte: int = 14,
        data_start: date | None = None,
        data_end: date | None = None,
    ) -> list[dict]:
        """
        Returnează toate sarcinile preventive de pe subansambluri / subsubansambluri
        care au scadența în perioada selectată SAU sunt declanșate de depășirea parametrilor
        cu scadență efectivă până la sfârșitul perioadei.
        """
        StructuraMasinaRepository.ensure_tables()
        azi = date.today()
        limita_sus = data_end if data_end is not None else (azi + timedelta(days=max(0, int(zile_inainte))))

        with db_cursor() as c:
            c.execute(
                """
                SELECT
                    pr.*,
                    s.denumire AS subansamblu_nume,
                    s.parinte_id AS subansamblu_parinte_id,
                    sp.denumire AS subansamblu_parinte_nume,
                    m.denumire AS utilaj_nume,
                    COALESCE(m.fara_intretinere, FALSE) AS masina_fara_intretinere,
                    COALESCE(NULLIF(TRIM(f.nume_firma), ''), 'Fără firmă') AS firma_nume,
                    ps.denumire_piesa AS piesa_nume,
                    ps.cod_achizitie AS piesa_cod_achizitie,
                    ps.cod_producator AS piesa_cod_producator
                FROM masini_subansamblu_parametri pr
                JOIN masini_subansambluri s ON s.id = pr.subansamblu_id
                LEFT JOIN masini_subansambluri sp ON sp.id = s.parinte_id
                JOIN masini m ON m.id = pr.masina_id
                LEFT JOIN firme f ON f.id = m.firma_id
                LEFT JOIN masini_subansamblu_piese ps ON ps.id = pr.piesa_asociata_id
                WHERE COALESCE(pr.activ, TRUE) = TRUE
                ORDER BY pr.id ASC
                """
            )
            rows = [dict(r) for r in (c.fetchall() or [])]

        rezultat: list[dict] = []
        for r in rows:
            ev = evalueaza_declansare_parametru(r, azi)
            scad_ef = ev["data_scadenta_efectiva"]
            declansat = ev["declansat"]

            if scad_ef is None and not declansat:
                continue

            if scad_ef is not None:
                if scad_ef > limita_sus:
                    continue
                if data_start is not None and scad_ef < data_start and not declansat:
                    continue

            cale_sub = (
                f"{r['subansamblu_parinte_nume']} → {r['subansamblu_nume']}"
                if r.get("subansamblu_parinte_nume")
                else str(r.get("subansamblu_nume") or "")
            )
            piesa_info = ""
            if r.get("piesa_nume"):
                cod_afis = r.get("piesa_cod_achizitie") or r.get("piesa_cod_producator") or ""
                piesa_info = f"{r['piesa_nume']}" + (f" [{cod_afis}]" if cod_afis else "")

            rezultat.append({
                "parametru_id": int(r["id"]),
                "masina_id": int(r["masina_id"]),
                "firma": r.get("firma_nume") or "Fără firmă",
                "utilaj": r.get("utilaj_nume") or "",
                "subansamblu_cale": cale_sub,
                "parametru": r.get("denumire_parametru") or "",
                "sarcina_preventiva": r.get("sarcina_preventiva") or "",
                "piesa_asociata": piesa_info,
                "declansat": declansat,
                "motiv": ev["motiv"],
                "data_scadenta": scad_ef,
                "zile_ramase": ev["zile_ramase"] if ev["zile_ramase"] is not None else 0,
            })

        rezultat.sort(
            key=lambda x: (
                0 if x["declansat"] else 1,
                x["data_scadenta"] or date.max,
                str(x["firma"]).lower(),
                str(x["utilaj"]).lower(),
            )
        )
        return rezultat