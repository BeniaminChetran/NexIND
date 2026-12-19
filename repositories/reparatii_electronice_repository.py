# ---------------------------------------------------------------
# ------- repositories/reparatii_electronice_repository.py ------
# ---------------------------------------------------------------




import json
import streamlit as st
from config import db_cursor
from repositories.base_repository import BaseRepository


@st.cache_resource
def _asigura_coloane_reparatii_electronice_once() -> bool:
    with db_cursor() as cur:
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_rep_elec_firma_id ON reparatii_electronice (firma_id);
            CREATE INDEX IF NOT EXISTS idx_rep_elec_data_creare ON reparatii_electronice (data_creare DESC, id DESC);
            ALTER TABLE reparatii_electronice ADD COLUMN IF NOT EXISTS revizie_nr INTEGER DEFAULT 1;
            ALTER TABLE reparatii_electronice ADD COLUMN IF NOT EXISTS modificat_dupa_verificare BOOLEAN DEFAULT FALSE;
            ALTER TABLE reparatii_electronice ADD COLUMN IF NOT EXISTS status_raport VARCHAR(64) DEFAULT 'Ciornă';
            ALTER TABLE reparatii_electronice ADD COLUMN IF NOT EXISTS verificat_la TIMESTAMP NULL;
            ALTER TABLE reparatii_electronice ADD COLUMN IF NOT EXISTS verificat_de VARCHAR(128) DEFAULT '';
            """
        )
    return True


class ReparatiiElectroniceRepository(BaseRepository):
    @classmethod
    @st.cache_data(ttl=300)
    def get_all(cls):
        _asigura_coloane_reparatii_electronice_once()
        with db_cursor() as c:
            c.execute(
                """
                SELECT
                    id, firma_id, masina_id, firma_nume, masina_nume,
                    piesa_subansamblu, defect_reclamat, componente_json,
                    stare_finala, tehnician, verificator, data_creare,
                    COALESCE(revizie_nr, 1) AS revizie_nr,
                    COALESCE(modificat_dupa_verificare, FALSE) AS modificat_dupa_verificare,
                    COALESCE(status_raport, 'Ciornă') AS status_raport,
                    verificat_la, verificat_de
                FROM reparatii_electronice
                ORDER BY id DESC
                """
            )
            return c.fetchall() or []

    @classmethod
    def get_by_id(cls, record_id: int):
        _asigura_coloane_reparatii_electronice_once()
        with db_cursor() as c:
            c.execute(
                """
                SELECT
                    id, firma_id, masina_id, firma_nume, masina_nume,
                    piesa_subansamblu, defect_reclamat, componente_json,
                    stare_finala, tehnician, verificator, data_creare,
                    COALESCE(revizie_nr, 1) AS revizie_nr,
                    COALESCE(modificat_dupa_verificare, FALSE) AS modificat_dupa_verificare,
                    COALESCE(status_raport, 'Ciornă') AS status_raport,
                    verificat_la, verificat_de
                FROM reparatii_electronice
                WHERE id = %s
                """,
                (int(record_id),),
            )
            return c.fetchone()

    @classmethod
    def insert(cls, data: dict):
        _asigura_coloane_reparatii_electronice_once()
        revizie_nr = int(data.get("revizie_nr") or 1)
        modificat_dupa_verificare = bool(data.get("modificat_dupa_verificare", False))
        status_raport = str(data.get("status_raport") or "Ciornă")
        query = """
            INSERT INTO reparatii_electronice (
                firma_id, masina_id, firma_nume, masina_nume,
                piesa_subansamblu, defect_reclamat, componente_json,
                stare_finala, tehnician, verificator,
                revizie_nr, modificat_dupa_verificare, status_raport,
                data_creare
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """
        params = (
            data.get("firma_id"),
            data.get("masina_id"),
            data.get("firma_nume"),
            data.get("masina_nume"),
            data.get("piesa_subansamblu"),
            data.get("defect_reclamat"),
            json.dumps(data.get("componente_json") or [], ensure_ascii=False),
            data.get("stare_finala"),
            data.get("tehnician"),
            data.get("verificator"),
            revizie_nr,
            modificat_dupa_verificare,
            status_raport,
        )
        with db_cursor() as c:
            c.execute(query, params)
            res = c.fetchone()
        cls.get_all.clear()
        return res["id"] if res else None

    @classmethod
    def update(cls, record_id: int, data: dict) -> bool:
        _asigura_coloane_reparatii_electronice_once()
        curent = cls.get_by_id(int(record_id)) or {}

        firma_id = data.get("firma_id", curent.get("firma_id"))
        masina_id = data.get("masina_id", curent.get("masina_id"))
        firma_nume = data.get("firma_nume", curent.get("firma_nume"))
        masina_nume = data.get("masina_nume", curent.get("masina_nume"))
        revizie_nr = int(data.get("revizie_nr", curent.get("revizie_nr") or 1))
        modificat_dupa_verificare = bool(
            data.get("modificat_dupa_verificare", curent.get("modificat_dupa_verificare", False))
        )
        status_raport = str(data.get("status_raport", curent.get("status_raport") or "Revizuit"))
        verificat_la = data.get("verificat_la", curent.get("verificat_la"))
        verificat_de = data.get("verificat_de", curent.get("verificat_de") or "")

        componente_raw = data.get("componente_json")
        if isinstance(componente_raw, str):
            componente_json_str = componente_raw
        else:
            componente_json_str = json.dumps(componente_raw or [], ensure_ascii=False)

        query = """
            UPDATE reparatii_electronice
            SET firma_id = %s,
                masina_id = %s,
                firma_nume = %s,
                masina_nume = %s,
                piesa_subansamblu = %s,
                defect_reclamat = %s,
                componente_json = %s,
                stare_finala = %s,
                tehnician = %s,
                verificator = %s,
                revizie_nr = %s,
                modificat_dupa_verificare = %s,
                status_raport = %s,
                verificat_la = %s,
                verificat_de = %s
            WHERE id = %s
        """
        params = (
            firma_id,
            masina_id,
            firma_nume,
            masina_nume,
            data.get("piesa_subansamblu"),
            data.get("defect_reclamat"),
            componente_json_str,
            data.get("stare_finala"),
            data.get("tehnician"),
            data.get("verificator"),
            revizie_nr,
            modificat_dupa_verificare,
            status_raport,
            verificat_la,
            verificat_de,
            int(record_id),
        )
        with db_cursor() as c:
            c.execute(query, params)
            ok = (c.rowcount or 0) > 0
        if ok:
            cls.get_all.clear()
        return ok

    @classmethod
    def delete(cls, record_id: int) -> bool:
        _asigura_coloane_reparatii_electronice_once()
        with db_cursor() as c:
            c.execute("DELETE FROM reparatii_electronice WHERE id = %s", (int(record_id),))
            ok = (c.rowcount or 0) > 0
        if ok:
            cls.get_all.clear()
        return ok


def sincronizeaza_componente_in_piese_generale(
    componente_lista: list[dict],
    sursa_info: str = "",
    masina_tinta: str = "General",
) -> int:
    """
    Comasează componentele din reparațiile electronice în tabelul `piese`
    o singură dată per mașină (`masina_montaj`), permițând aceeași piesă pe mașini diferite.
    Returnează numărul de piese procesate.
    """
    if not componente_lista:
        return 0

    masina_curata = str(masina_tinta or "").strip()
    if not masina_curata or masina_curata == "General / Fără mașină":
        masina_curata = "General"

    procesate = 0
    vazute_in_lot = set()

    with db_cursor() as c:
        c.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'piese'
            """
        )
        cols_piese = {row["column_name"] for row in (c.fetchall() or [])}
        if not cols_piese:
            return 0

        col_den = "denumire" if "denumire" in cols_piese else ("nume" if "nume" in cols_piese else None)
        if not col_den:
            return 0

        col_cant = (
            "cantitate"
            if "cantitate" in cols_piese
            else ("stoc" if "stoc" in cols_piese else ("cantitate_stoc" if "cantitate_stoc" in cols_piese else None))
        )
        are_masina_montaj = "masina_montaj" in cols_piese

        for item in componente_lista:
            if not isinstance(item, dict):
                continue
            den_raw = str(item.get("Componenta / Cod / Parametri") or "").strip()
            den = " ".join(den_raw.split())
            if not den:
                continue

            cheie_lot = (masina_curata.lower(), den.lower())
            if cheie_lot in vazute_in_lot:
                continue
            vazute_in_lot.add(cheie_lot)

            try:
                cant_val = float(item.get("Cantitate") if item.get("Cantitate") is not None else 1.0)
                if cant_val <= 0:
                    cant_val = 1.0
            except (TypeError, ValueError):
                cant_val = 1.0

            if are_masina_montaj:
                c.execute(
                    f"""
                    SELECT id{', ' + col_cant if col_cant else ''}
                    FROM piese
                    WHERE LOWER(TRIM({col_den})) = LOWER(TRIM(%s))
                      AND LOWER(TRIM(COALESCE(masina_montaj, 'General'))) = LOWER(TRIM(%s))
                    LIMIT 1
                    """,
                    (den, masina_curata),
                )
            else:
                c.execute(
                    f"SELECT id{', ' + col_cant if col_cant else ''} FROM piese WHERE LOWER(TRIM({col_den})) = LOWER(TRIM(%s)) LIMIT 1",
                    (den,),
                )

            existent = c.fetchone()

            if existent:
                procesate += 1
            else:
                campuri = [col_den]
                valori = [den]

                if are_masina_montaj:
                    campuri.append("masina_montaj")
                    valori.append(masina_curata)

                if col_cant:
                    campuri.append(col_cant)
                    valori.append(cant_val)

                if "stare" in cols_piese:
                    campuri.append("stare")
                    valori.append(str(item.get("Stare") or "Necesara"))

                if "observatii" in cols_piese and sursa_info:
                    campuri.append("observatii")
                    valori.append(sursa_info)
                elif "descriere" in cols_piese and sursa_info:
                    campuri.append("descriere")
                    valori.append(sursa_info)

                placeholders = ", ".join(["%s"] * len(campuri))
                c.execute(
                    f"INSERT INTO piese ({', '.join(campuri)}) VALUES ({placeholders})",
                    tuple(valori),
                )
                procesate += 1

    return procesate