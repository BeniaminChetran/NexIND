# -----------------------------------------
# ---- repositories/operatori_repository.py
# -----------------------------------------

from datetime import datetime
import importlib
import json
import logging
import os
import sys
import streamlit as st

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MOD_OP_ROOT = os.path.abspath(os.path.join(BASE_DIR, ".."))
APP_ROOT = os.path.abspath(os.path.join(MOD_OP_ROOT, ".."))

for path in (APP_ROOT, MOD_OP_ROOT):
    if os.path.isdir(path) and path not in sys.path:
        sys.path.insert(0, path)

from config import db_cursor
from repositories.base_repository import BaseRepository

logger = logging.getLogger("NexIndCMMS.OperatoriRepository")

OPTIUNI_STARE_MASINA_OP = (
    "Funcțională cu observații",
    "Oprită / Defectă",
    "Necesită verificare urgentă",
)

OPTIUNI_URGENTA_OP = (
    "Scăzut",
    "Mediu",
    "Ridicat / Critic",
)

OPTIUNI_STATUS_RAPID_DASHBOARD = (
    "Preluat",
    "În așteptare",
    "Rezolvat",
)

OPTIUNI_STATUS_SESIZARE = (
    "Nouă",
    "Preluat",
    "În așteptare",
    "Rezolvat",
    "Răspuns trimis",
    "Preluată în intervenție",
    "Închisă",
)


@st.cache_resource
def asigura_schema_operatori_once() -> bool:
    ddl = """
        CREATE TABLE IF NOT EXISTS operatori (
            id SERIAL PRIMARY KEY,
            nume VARCHAR(150) NOT NULL,
            telefon VARCHAR(50) DEFAULT '',
            cod_acces VARCHAR(64) DEFAULT '',
            firma_id INTEGER NOT NULL,
            masini_alocate_json JSONB DEFAULT '[]'::jsonb,
            activ BOOLEAN DEFAULT TRUE,
            data_creare TIMESTAMP DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_operatori_firma_id ON operatori (firma_id);
        CREATE INDEX IF NOT EXISTS idx_operatori_activ ON operatori (activ);
        CREATE INDEX IF NOT EXISTS idx_operatori_cod_acces ON operatori (cod_acces);

        CREATE TABLE IF NOT EXISTS sesizari_operatori (
            id SERIAL PRIMARY KEY,
            data_creare TIMESTAMP DEFAULT NOW(),
            operator_id INTEGER,
            operator_nume VARCHAR(150) NOT NULL,
            firma_id INTEGER NOT NULL,
            firma_nume VARCHAR(200) DEFAULT '',
            masina_id INTEGER NOT NULL,
            masina_nume VARCHAR(200) NOT NULL,
            cod_eroare VARCHAR(120) DEFAULT '',
            manifestare TEXT NOT NULL,
            stare_masina VARCHAR(80) DEFAULT 'Funcțională cu observații',
            grad_urgenta VARCHAR(50) DEFAULT 'Mediu',
            cerere_explicatii TEXT DEFAULT '',
            raspuns_birou TEXT DEFAULT '',
            status_sesizare VARCHAR(60) DEFAULT 'Nouă'
        );

        CREATE INDEX IF NOT EXISTS idx_sesizari_op_firma_id ON sesizari_operatori (firma_id);
        CREATE INDEX IF NOT EXISTS idx_sesizari_op_operator_id ON sesizari_operatori (operator_id);
        CREATE INDEX IF NOT EXISTS idx_sesizari_op_masina_id ON sesizari_operatori (masina_id);
        CREATE INDEX IF NOT EXISTS idx_sesizari_op_status ON sesizari_operatori (status_sesizare, data_creare DESC);
    """
    with db_cursor() as cur:
        cur.execute(ddl)
    return True


def _asigura_coloane_stare_masini() -> None:
    try:
        with db_cursor() as cur:
            cur.execute(
                """
                ALTER TABLE masini
                ADD COLUMN IF NOT EXISTS stare_operare VARCHAR(80) DEFAULT 'Funcțională',
                ADD COLUMN IF NOT EXISTS ultim_defect_raportat TEXT DEFAULT '',
                ADD COLUMN IF NOT EXISTS raportat_de VARCHAR(150) DEFAULT '',
                ADD COLUMN IF NOT EXISTS data_raportare_defect TIMESTAMP
                """
            )
    except Exception as exc:
        logger.warning("Nu s-au putut asigura coloanele de stare pe tabela masini: %s", exc)


def _parse_int_list(val) -> list[int]:
    if not val:
        return []
    if isinstance(val, str):
        try:
            val = json.loads(val)
        except Exception:
            return []
    if not isinstance(val, (list, tuple)):
        return []
    rezultat: list[int] = []
    for item in val:
        try:
            rezultat.append(int(item))
        except (ValueError, TypeError):
            continue
    return list(dict.fromkeys(rezultat))


def _obtine_reparatii_repo():
    try:
        mod = importlib.import_module("repositories.reparatii_repository")
        return getattr(mod, "ReparatiiRepository", None)
    except Exception:
        return None


def invalideaza_cache_operatori() -> None:
    for fn in (
        OperatoriRepository.get_operatori_activi,
        OperatoriRepository.get_masini_permise_operator,
        SesizariOperatoriRepository.get_sesizari_recente,
    ):
        clear_fn = getattr(fn, "clear", None)
        if callable(clear_fn):
            try:
                clear_fn()
            except Exception:
                pass

    rep_repo = _obtine_reparatii_repo()
    if rep_repo is not None:
        for attr in ("get_all", "get_recente_pentru_piese"):
            fn_r = getattr(rep_repo, attr, None)
            clear_r = getattr(fn_r, "clear", None)
            if callable(clear_r):
                try:
                    clear_r()
                except Exception:
                    pass


class OperatoriRepository(BaseRepository):
    @classmethod
    @st.cache_data(ttl=120, show_spinner=False)
    def get_operatori_activi(cls_or_self=None) -> list[dict]:
        asigura_schema_operatori_once()
        query = """
            SELECT
                o.id,
                o.nume,
                COALESCE(o.telefon, '') AS telefon,
                COALESCE(o.cod_acces, '') AS cod_acces,
                o.firma_id,
                COALESCE(f.nume_firma, '') AS firma_nume,
                COALESCE(o.masini_alocate_json, '[]'::jsonb) AS masini_alocate_json,
                COALESCE(o.activ, TRUE) AS activ
            FROM operatori o
            LEFT JOIN firme f ON f.id = o.firma_id
            WHERE COALESCE(o.activ, TRUE) = TRUE
            ORDER BY f.nume_firma ASC, o.nume ASC
        """
        rows = BaseRepository().fetch_all(query) or []
        for r in rows:
            r["masini_alocate_ids"] = _parse_int_list(r.get("masini_alocate_json"))
        return rows

    @classmethod
    @st.cache_data(ttl=120, show_spinner=False)
    def get_masini_permise_operator(cls_or_self, operator_id: int) -> list[dict]:
        asigura_schema_operatori_once()
        _asigura_coloane_stare_masini()
        op = BaseRepository().fetch_one(
            """
            SELECT id, firma_id, COALESCE(masini_alocate_json, '[]'::jsonb) AS masini_alocate_json
            FROM operatori
            WHERE id = %s AND COALESCE(activ, TRUE) = TRUE
            """,
            (int(operator_id),),
        )
        if not op:
            return []

        firma_id = int(op["firma_id"])
        alocate_ids = _parse_int_list(op.get("masini_alocate_json"))

        if alocate_ids:
            query = """
                SELECT id, firma_id, denumire, COALESCE(tip_masina, '') AS tip_masina,
                       COALESCE(serie, '') AS serie, COALESCE(erori, '') AS erori,
                       COALESCE(subansambluri, '') AS subansambluri,
                       COALESCE(stare_operare, 'Funcțională') AS stare_operare
                FROM masini
                WHERE firma_id = %s AND id = ANY(%s)
                ORDER BY denumire ASC
            """
            return BaseRepository().fetch_all(query, (firma_id, alocate_ids)) or []

        query = """
            SELECT id, firma_id, denumire, COALESCE(tip_masina, '') AS tip_masina,
                   COALESCE(serie, '') AS serie, COALESCE(erori, '') AS erori,
                   COALESCE(subansambluri, '') AS subansambluri,
                   COALESCE(stare_operare, 'Funcțională') AS stare_operare
            FROM masini
            WHERE firma_id = %s
            ORDER BY denumire ASC
        """
        return BaseRepository().fetch_all(query, (firma_id,)) or []

    @classmethod
    def upsert_operator(cls, data: dict) -> int | None:
        """Apelat din aplicația principală (birou) pentru a defini/actualiza operatorii."""
        asigura_schema_operatori_once()
        masini_ids = _parse_int_list(data.get("masini_alocate_ids") or data.get("masini_alocate_json"))
        op_id = data.get("id")

        if op_id:
            cls().execute(
                """
                UPDATE operatori
                SET nume = %s,
                    telefon = %s,
                    cod_acces = %s,
                    firma_id = %s,
                    masini_alocate_json = %s::jsonb,
                    activ = %s
                WHERE id = %s
                """,
                (
                    str(data["nume"]).strip(),
                    str(data.get("telefon") or "").strip(),
                    str(data.get("cod_acces") or "").strip(),
                    int(data["firma_id"]),
                    json.dumps(masini_ids),
                    bool(data.get("activ", True)),
                    int(op_id),
                ),
            )
            invalideaza_cache_operatori()
            return int(op_id)

        res = cls().execute_returning(
            """
            INSERT INTO operatori (nume, telefon, cod_acces, firma_id, masini_alocate_json, activ)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            RETURNING id
            """,
            (
                str(data["nume"]).strip(),
                str(data.get("telefon") or "").strip(),
                str(data.get("cod_acces") or "").strip(),
                int(data["firma_id"]),
                json.dumps(masini_ids),
                bool(data.get("activ", True)),
            ),
        )
        invalideaza_cache_operatori()
        return int(res["id"]) if res else None


class SesizariOperatoriRepository(BaseRepository):
    @classmethod
    def insert_sesizare(cls, data: dict) -> int | None:
        asigura_schema_operatori_once()
        _asigura_coloane_stare_masini()
        stare = str(data.get("stare_masina") or OPTIUNI_STARE_MASINA_OP[0]).strip()
        if stare not in OPTIUNI_STARE_MASINA_OP:
            stare = OPTIUNI_STARE_MASINA_OP[0]

        urgenta = str(data.get("grad_urgenta") or "Mediu").strip()
        if urgenta not in OPTIUNI_URGENTA_OP:
            urgenta = "Mediu"

        res = cls().execute_returning(
            """
            INSERT INTO sesizari_operatori (
                operator_id, operator_nume, firma_id, firma_nume,
                masina_id, masina_nume, cod_eroare, manifestare,
                stare_masina, grad_urgenta, cerere_explicatii, status_sesizare
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Nouă')
            RETURNING id
            """,
            (
                int(data["operator_id"]) if data.get("operator_id") is not None else None,
                str(data["operator_nume"]).strip(),
                int(data["firma_id"]),
                str(data.get("firma_nume") or "").strip(),
                int(data["masina_id"]),
                str(data["masina_nume"]).strip(),
                str(data.get("cod_eroare") or "").strip(),
                str(data["manifestare"]).strip(),
                stare,
                urgenta,
                str(data.get("cerere_explicatii") or "").strip(),
            ),
        )

        try:
            with db_cursor() as cur:
                cur.execute(
                    """
                    UPDATE masini
                    SET stare_operare = %s,
                        ultim_defect_raportat = %s,
                        raportat_de = %s,
                        data_raportare_defect = %s
                    WHERE id = %s
                    """,
                    (
                        stare,
                        str(data["manifestare"]).strip(),
                        str(data["operator_nume"]).strip(),
                        datetime.now(),
                        int(data["masina_id"]),
                    ),
                )
        except Exception as exc:
            logger.warning("Nu s-a putut actualiza starea operării pe mașina #%s: %s", data.get("masina_id"), exc)

        invalideaza_cache_operatori()
        return int(res["id"]) if res else None

    @classmethod
    def activeaza_masina(cls, masina_id: int, operator_nume: str = "") -> None:
        asigura_schema_operatori_once()
        _asigura_coloane_stare_masini()
        with db_cursor() as cur:
            cur.execute(
                """
                UPDATE masini
                SET stare_operare = 'Funcțională',
                    ultim_defect_raportat = '',
                    raportat_de = %s,
                    data_raportare_defect = %s
                WHERE id = %s
                """,
                (
                    str(operator_nume or "").strip(),
                    datetime.now(),
                    int(masina_id),
                ),
            )
        invalideaza_cache_operatori()

    @classmethod
    @st.cache_data(ttl=30, show_spinner=False)
    def get_sesizari_recente(
        cls_or_self=None,
        *,
        operator_id: int | None = None,
        firma_id: int | None = None,
        limit: int = 25,
    ) -> list[dict]:
        asigura_schema_operatori_once()
        conds = ["1=1"]
        params: list = []

        if operator_id is not None:
            conds.append("operator_id = %s")
            params.append(int(operator_id))
        if firma_id is not None:
            conds.append("firma_id = %s")
            params.append(int(firma_id))

        params.append(max(1, int(limit)))
        query = f"""
            SELECT id, data_creare, operator_id, operator_nume,
                   firma_id, firma_nume, masina_id, masina_nume,
                   cod_eroare, manifestare, stare_masina, grad_urgenta,
                   cerere_explicatii, raspuns_birou, status_sesizare
            FROM sesizari_operatori
            WHERE {" AND ".join(conds)}
            ORDER BY data_creare DESC, id DESC
            LIMIT %s
        """
        return BaseRepository().fetch_all(query, tuple(params)) or []

    @classmethod
    def actualizeaza_status_sesizare(
        cls,
        sesizare_id: int,
        status_nou: str,
        raspuns_birou: str | None = None,
    ) -> None:
        asigura_schema_operatori_once()
        status_curat = str(status_nou or "Preluat").strip()
        if raspuns_birou is not None:
            cls().execute(
                """
                UPDATE sesizari_operatori
                SET status_sesizare = %s,
                    raspuns_birou = %s
                WHERE id = %s
                """,
                (status_curat, str(raspuns_birou).strip(), int(sesizare_id)),
            )
        else:
            cls().execute(
                """
                UPDATE sesizari_operatori
                SET status_sesizare = %s
                WHERE id = %s
                """,
                (status_curat, int(sesizare_id)),
            )
        invalideaza_cache_operatori()

    @classmethod
    def raspunde_la_sesizare(cls, sesizare_id: int, raspuns_birou: str, status_nou: str = "Răspuns trimis") -> None:
        """Apelat din aplicația principală (birou) pentru a răspunde operatorului."""
        asigura_schema_operatori_once()
        cls().execute(
            """
            UPDATE sesizari_operatori
            SET raspuns_birou = %s,
                status_sesizare = %s
            WHERE id = %s
            """,
            (str(raspuns_birou or "").strip(), str(status_nou or "Răspuns trimis").strip(), int(sesizare_id)),
        )
        invalideaza_cache_operatori()

    @classmethod
    def sterge_sesizare(cls, sesizare_id: int) -> None:
        """Șterge definitiv o sesizare din tabela sesizari_operatori."""
        asigura_schema_operatori_once()
        cls().execute(
            "DELETE FROM sesizari_operatori WHERE id = %s",
            (int(sesizare_id),),
        )
        invalideaza_cache_operatori()

    @classmethod
    def rezolva_si_salveaza_in_activitati(
        cls,
        sesizare_id: int,
        raspuns_birou: str = "",
        utilizator_birou: str = "",
        reactiveaza_masina: bool = True,
    ) -> int | None:
        """Marchează sesizarea ca Rezolvat, o înregistrează în `reparatii` (Istoric) și readuce mașina în stare Funcțională."""
        asigura_schema_operatori_once()
        _asigura_coloane_stare_masini()

        sesizare = BaseRepository().fetch_one(
            """
            SELECT id, data_creare, operator_id, operator_nume,
                   firma_id, firma_nume, masina_id, masina_nume,
                   cod_eroare, manifestare, stare_masina, grad_urgenta,
                   cerere_explicatii, raspuns_birou, status_sesizare
            FROM sesizari_operatori
            WHERE id = %s
            """,
            (int(sesizare_id),),
        )
        if not sesizare:
            return None

        nota_finala = str(raspuns_birou or sesizare.get("raspuns_birou") or "").strip()
        op_nume = str(sesizare.get("operator_nume") or "").strip()
        utilizator = str(utilizator_birou or "Birou").strip()
        manifestare = str(sesizare.get("manifestare") or "").strip()
        cerere_exp = str(sesizare.get("cerere_explicatii") or "").strip()
        stare_rap = str(sesizare.get("stare_masina") or "").strip()
        cod_err = str(sesizare.get("cod_eroare") or "").strip() or "Niciunul"

        simptom_complet = manifestare
        if cerere_exp:
            simptom_complet = f"{manifestare}\nCerere explicații operator: {cerere_exp}".strip()

        solutie_finala = nota_finala or "Sesizare rezolvată și confirmată de birou."
        opt_parti = [f"Sesizare #{sesizare['id']}"]
        if op_nume:
            opt_parti.append(f"Operator: {op_nume}")
        if stare_rap:
            opt_parti.append(f"Stare raportată: {stare_rap}")

        with db_cursor() as cur:
            cur.execute(
                """
                UPDATE sesizari_operatori
                SET status_sesizare = 'Rezolvat',
                    raspuns_birou = %s
                WHERE id = %s
                """,
                (nota_finala, int(sesizare_id)),
            )

            if reactiveaza_masina and sesizare.get("masina_id") is not None:
                cur.execute(
                    """
                    UPDATE masini
                    SET stare_operare = 'Funcțională',
                        ultim_defect_raportat = '',
                        raportat_de = %s,
                        data_raportare_defect = %s
                    WHERE id = %s
                    """,
                    (
                        utilizator,
                        datetime.now(),
                        int(sesizare["masina_id"]),
                    ),
                )

        rep_id_nou = None
        rep_repo = _obtine_reparatii_repo()
        if rep_repo is not None:
            rep_id_nou = rep_repo.insert(
                {
                    "firma": str(sesizare.get("firma_nume") or "").strip(),
                    "masina": str(sesizare.get("masina_nume") or "").strip(),
                    "subansamblu": "General",
                    "defect": manifestare,
                    "cod_eroare": cod_err,
                    "piese_valide": [],
                    "titlu_lucrare": f"Sesizare #{sesizare['id']} — {sesizare.get('masina_nume') or 'Intervenție'}",
                    "simptom": simptom_complet,
                    "solutie": solutie_finala,
                    "stare_fin": "Funcțională" if reactiveaza_masina else (stare_rap or "Funcțională"),
                    "durata_min": 0,
                    "optimizari": " | ".join(opt_parti),
                    "tehnician_nume": utilizator,
                    "verificator_nume": op_nume or "Client",
                    "tip_interventie": "diagnostic",
                }
            )

        invalideaza_cache_operatori()
        return int(rep_id_nou) if rep_id_nou is not None else None