# --------------------------------
# -----masini_repository.py-------
# --------------------------------

from datetime import date, timedelta
import json
import logging
from typing import Any, Optional
import streamlit as st
from config import db_cursor
from repositories.base_repository import BaseRepository

logger = logging.getLogger("NexIndCMMS.MasiniRepository")

ALL_SISTEME_DEFAULT = "Electric,Mecanic,Hidraulic,Pneumatic,Vacuum,Auxiliare"

TIPURI_CONTROL_CNC = (
    "Fanuc",
    "Mitsubishi",
    "Siemens",
    "Heidenhain",
    "Fagor",
    "Mazatrol",
    "Beckhoff / TwinCAT",
    "Altele",
)

CATEGORII_DOCUMENTE_MASINA = (
    "Schemă electrică",
    "Desen mecanic",
    "Manual / PDF",
    "Poză",
    "Altele",
)

EXTENSII_PERMISE_MASINA = (
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "dxf",
    "dwg",
    "step",
    "stp",
    "xlsx",
    "xls",
    "doc",
    "docx",
    "txt",
)


def _parse_km_dus_intors(val: Any) -> float:
    if val is None or str(val).strip() == "":
        return 0.0
    try:
        parsed = float(val)
        return parsed if parsed >= 0.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


@st.cache_resource
def _asigura_schema_si_indexuri_masini_once() -> bool:
    ddl_si_indexuri = f"""
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS sisteme_active TEXT DEFAULT '{ALL_SISTEME_DEFAULT}';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS verificari_custom_json JSONB DEFAULT '{{}}'::jsonb;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS componenta_sisteme_json JSONB DEFAULT '[]'::jsonb;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS este_masina_noua BOOLEAN DEFAULT FALSE;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS prag_interventii INTEGER DEFAULT 20;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS offset_interventii INTEGER DEFAULT 0;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS grila_tarifare VARCHAR(20) DEFAULT 'AUTO';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS fara_intretinere BOOLEAN DEFAULT FALSE;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS interval_intretinere_zile INTEGER DEFAULT 0;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS ultima_intretinere DATE;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS tip_control_cnc VARCHAR(120) DEFAULT '';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS componente_electrice_json JSONB DEFAULT '[]'::jsonb;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS gdrive_folder_url TEXT DEFAULT '';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS gdrive_folder_id VARCHAR(255) DEFAULT '';

        ALTER TABLE masini ADD COLUMN IF NOT EXISTS parametri_tehnici_json JSONB DEFAULT '{{}}'::jsonb;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS alimentare_electrica VARCHAR(120) DEFAULT '';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS presiune_lucru VARCHAR(120) DEFAULT '';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS locatie_utilaj VARCHAR(255) DEFAULT '';
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS km_dus_intors DOUBLE PRECISION DEFAULT 0.0;
        ALTER TABLE masini ADD COLUMN IF NOT EXISTS observatii_tehnice TEXT DEFAULT '';

        CREATE TABLE IF NOT EXISTS masini_documente (
            id SERIAL PRIMARY KEY,
            masina_id INTEGER NOT NULL REFERENCES masini(id) ON DELETE CASCADE,
            firma_id INTEGER NULL,
            categorie_fisier VARCHAR(60) NOT NULL DEFAULT 'Manual / PDF',
            titlu VARCHAR(255) NOT NULL,
            nume_fisier VARCHAR(255) NOT NULL,
            mime_type VARCHAR(120) DEFAULT 'application/octet-stream',
            marime_bytes BIGINT NOT NULL DEFAULT 0,
            storage_backend VARCHAR(40) NOT NULL DEFAULT 'db_bytea',
            cale_fisier TEXT DEFAULT '',
            url_extern TEXT DEFAULT '',
            continut_binar BYTEA NULL,
            observatii TEXT DEFAULT '',
            creat_la TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_masini_firma_id ON masini (firma_id);
        CREATE INDEX IF NOT EXISTS idx_masini_denumire ON masini (denumire);
        CREATE INDEX IF NOT EXISTS idx_masini_data_intretinere ON masini (data_intretinere);
        CREATE INDEX IF NOT EXISTS idx_masini_doc_masina_id ON masini_documente (masina_id);
        CREATE INDEX IF NOT EXISTS idx_masini_doc_firma_id ON masini_documente (firma_id);
        CREATE INDEX IF NOT EXISTS idx_masini_doc_categorie ON masini_documente (categorie_fisier);
    """
    with db_cursor() as c:
        c.execute(ddl_si_indexuri)

    for idx_sql in (
        "CREATE INDEX IF NOT EXISTS idx_mp_masina_id ON mentenanta_preventiva (masina_id)",
        "CREATE INDEX IF NOT EXISTS idx_re_masina_id ON reparatii_electronice (masina_id)",
        "CREATE INDEX IF NOT EXISTS idx_rep_masina_firma ON reparatii (masina, firma)",
    ):
        try:
            with db_cursor() as c:
                c.execute(idx_sql)
        except Exception:
            pass

    return True


def _goleste_cache_masini() -> None:
    if hasattr(MasiniRepository.get_all, "clear"):
        MasiniRepository.get_all.clear()
    if hasattr(MasiniRepository.get_by_firma, "clear"):
        MasiniRepository.get_by_firma.clear()


class MasiniRepository(BaseRepository):
    @staticmethod
    def _ensure_sisteme_col():
        _asigura_schema_si_indexuri_masini_once()

    @staticmethod
    def _parse_json(val, default):
        if val is None:
            return default
        if isinstance(val, (dict, list)):
            return val
        try:
            return json.loads(val)
        except Exception:
            return default

    @classmethod
    @st.cache_data(ttl=180)
    def get_all(cls_or_self=None):
        cls = cls_or_self if isinstance(cls_or_self, type) else MasiniRepository
        cls._ensure_sisteme_col()
        query = """
            WITH cnt_rep AS (
                SELECT COALESCE(firma, '') AS firma_txt, COALESCE(masina, '') AS masina_txt, COUNT(*) AS cnt
                FROM reparatii
                GROUP BY COALESCE(firma, ''), COALESCE(masina, '')
            ),
            cnt_mp AS (
                SELECT masina_id, COUNT(*) AS cnt
                FROM mentenanta_preventiva
                WHERE masina_id IS NOT NULL
                GROUP BY masina_id
            ),
            cnt_re AS (
                SELECT masina_id, COUNT(*) AS cnt
                FROM reparatii_electronice
                WHERE masina_id IS NOT NULL
                GROUP BY masina_id
            )
            SELECT m.id, m.firma_id, m.denumire, m.tip_masina, m.serie, m.an_fabricatie,
                   m.subansambluri, m.erori, m.defecte, m.remediu, m.piese_necesare,
                   m.piese_inlocuite, m.tipuri_fluide, m.data_intretinere, m.tip_intretinere,
                   COALESCE(m.fara_intretinere, FALSE) AS fara_intretinere,
                   COALESCE(m.interval_intretinere_zile, 0) AS interval_intretinere_zile,
                   m.ultima_intretinere,
                   COALESCE(m.tip_control_cnc, '') AS tip_control_cnc,
                   COALESCE(m.componente_electrice_json, '[]'::jsonb) AS componente_electrice_json,
                   COALESCE(m.gdrive_folder_url, '') AS gdrive_folder_url,
                   COALESCE(m.gdrive_folder_id, '') AS gdrive_folder_id,
                   COALESCE(m.parametri_tehnici_json, '{}'::jsonb) AS parametri_tehnici_json,
                   COALESCE(m.alimentare_electrica, '') AS alimentare_electrica,
                   COALESCE(m.presiune_lucru, '') AS presiune_lucru,
                   COALESCE(m.locatie_utilaj, '') AS locatie_utilaj,
                   COALESCE(m.km_dus_intors, 0.0) AS km_dus_intors,
                   COALESCE(m.observatii_tehnice, '') AS observatii_tehnice,
                   COALESCE(NULLIF(TRIM(m.sisteme_active), ''), %s) AS sisteme_active,
                   COALESCE(m.verificari_custom_json, '{}'::jsonb) AS verificari_custom_json,
                   COALESCE(m.componenta_sisteme_json, '[]'::jsonb) AS componenta_sisteme_json,
                   COALESCE(m.este_masina_noua, FALSE) AS este_masina_noua,
                   COALESCE(m.prag_interventii, 20) AS prag_interventii,
                   COALESCE(m.offset_interventii, 0) AS offset_interventii,
                   COALESCE(NULLIF(TRIM(m.grila_tarifare), ''), 'AUTO') AS grila_tarifare,
                   (
                       COALESCE(cr.cnt, 0) +
                       COALESCE(cmp.cnt, 0) +
                       COALESCE(cre.cnt, 0) +
                       COALESCE(m.offset_interventii, 0)
                   ) AS total_interventii
            FROM masini m
            LEFT JOIN firme f ON m.firma_id = f.id
            LEFT JOIN cnt_rep cr ON cr.masina_txt = m.denumire AND (f.nume_firma IS NULL OR cr.firma_txt = f.nume_firma)
            LEFT JOIN cnt_mp cmp ON cmp.masina_id = m.id
            LEFT JOIN cnt_re cre ON cre.masina_id = m.id
            ORDER BY m.denumire
        """
        rows = cls().fetch_all(query, (ALL_SISTEME_DEFAULT,)) or []
        for r in rows:
            r["verificari_custom_json"] = cls._parse_json(r.get("verificari_custom_json"), {})
            r["componenta_sisteme_json"] = cls._parse_json(r.get("componenta_sisteme_json"), [])
            r["componente_electrice_json"] = cls._parse_json(r.get("componente_electrice_json"), [])
            r["parametri_tehnici_json"] = cls._parse_json(r.get("parametri_tehnici_json"), {})
            r["km_dus_intors"] = _parse_km_dus_intors(r.get("km_dus_intors"))
            r["total_interventii"] = max(0, int(r.get("total_interventii") or 0))
            r["prag_interventii"] = int(r.get("prag_interventii") or 20)
        return rows

    @classmethod
    @st.cache_data(ttl=180)
    def get_by_firma(cls_or_self, firma_id: int):
        cls = cls_or_self if isinstance(cls_or_self, type) else MasiniRepository
        cls._ensure_sisteme_col()
        query = """
            WITH cnt_rep AS (
                SELECT COALESCE(firma, '') AS firma_txt, COALESCE(masina, '') AS masina_txt, COUNT(*) AS cnt
                FROM reparatii
                GROUP BY COALESCE(firma, ''), COALESCE(masina, '')
            ),
            cnt_mp AS (
                SELECT masina_id, COUNT(*) AS cnt
                FROM mentenanta_preventiva
                WHERE masina_id IS NOT NULL
                GROUP BY masina_id
            ),
            cnt_re AS (
                SELECT masina_id, COUNT(*) AS cnt
                FROM reparatii_electronice
                WHERE masina_id IS NOT NULL
                GROUP BY masina_id
            )
            SELECT m.id, m.denumire, m.subansambluri, m.erori, m.tip_masina, m.serie, m.an_fabricatie,
                   m.data_intretinere, m.tip_intretinere, m.tipuri_fluide,
                   COALESCE(m.fara_intretinere, FALSE) AS fara_intretinere,
                   COALESCE(m.interval_intretinere_zile, 0) AS interval_intretinere_zile,
                   m.ultima_intretinere,
                   COALESCE(m.tip_control_cnc, '') AS tip_control_cnc,
                   COALESCE(m.componente_electrice_json, '[]'::jsonb) AS componente_electrice_json,
                   COALESCE(m.gdrive_folder_url, '') AS gdrive_folder_url,
                   COALESCE(m.gdrive_folder_id, '') AS gdrive_folder_id,
                   COALESCE(m.parametri_tehnici_json, '{}'::jsonb) AS parametri_tehnici_json,
                   COALESCE(m.alimentare_electrica, '') AS alimentare_electrica,
                   COALESCE(m.presiune_lucru, '') AS presiune_lucru,
                   COALESCE(m.locatie_utilaj, '') AS locatie_utilaj,
                   COALESCE(m.km_dus_intors, 0.0) AS km_dus_intors,
                   COALESCE(m.observatii_tehnice, '') AS observatii_tehnice,
                   COALESCE(NULLIF(TRIM(m.sisteme_active), ''), %s) AS sisteme_active,
                   COALESCE(m.verificari_custom_json, '{}'::jsonb) AS verificari_custom_json,
                   COALESCE(m.componenta_sisteme_json, '[]'::jsonb) AS componenta_sisteme_json,
                   COALESCE(m.este_masina_noua, FALSE) AS este_masina_noua,
                   COALESCE(m.prag_interventii, 20) AS prag_interventii,
                   COALESCE(m.offset_interventii, 0) AS offset_interventii,
                   COALESCE(NULLIF(TRIM(m.grila_tarifare), ''), 'AUTO') AS grila_tarifare,
                   (
                       COALESCE(cr.cnt, 0) +
                       COALESCE(cmp.cnt, 0) +
                       COALESCE(cre.cnt, 0) +
                       COALESCE(m.offset_interventii, 0)
                   ) AS total_interventii
            FROM masini m
            JOIN firme f ON m.firma_id = f.id
            LEFT JOIN cnt_rep cr ON cr.masina_txt = m.denumire AND cr.firma_txt = f.nume_firma
            LEFT JOIN cnt_mp cmp ON cmp.masina_id = m.id
            LEFT JOIN cnt_re cre ON cre.masina_id = m.id
            WHERE f.id = %s
            ORDER BY m.denumire
        """
        rows = cls().fetch_all(query, (ALL_SISTEME_DEFAULT, int(firma_id))) or []
        for r in rows:
            r["verificari_custom_json"] = cls._parse_json(r.get("verificari_custom_json"), {})
            r["componenta_sisteme_json"] = cls._parse_json(r.get("componenta_sisteme_json"), [])
            r["componente_electrice_json"] = cls._parse_json(r.get("componente_electrice_json"), [])
            r["parametri_tehnici_json"] = cls._parse_json(r.get("parametri_tehnici_json"), {})
            r["km_dus_intors"] = _parse_km_dus_intors(r.get("km_dus_intors"))
            r["total_interventii"] = max(0, int(r.get("total_interventii") or 0))
            r["prag_interventii"] = int(r.get("prag_interventii") or 20)
        return rows

    @classmethod
    def update_grila_tarifare(cls, masina_id: int, grila_noua: str):
        cls._ensure_sisteme_col()
        cls().execute(
            "UPDATE masini SET grila_tarifare = %s WHERE id = %s",
            (grila_noua, int(masina_id)),
        )
        _goleste_cache_masini()
        logger.info(f"Grila tarifară pentru mașina #{masina_id} a fost schimbată în {grila_noua}")

    @staticmethod
    def determina_grila_efectiva(masina_obj: dict) -> str:
        mod = str(masina_obj.get("grila_tarifare") or "AUTO").strip()
        if mod in ("Nivel A", "Nivel B"):
            return mod
        total_int = int(masina_obj.get("total_interventii", 0))
        prag_int = int(masina_obj.get("prag_interventii", 20))
        return "Nivel B" if total_int >= prag_int else "Nivel A"

    @classmethod
    def update_verificari_custom(cls, masina_id: int, verificari_dict: dict):
        cls._ensure_sisteme_col()
        cls().execute(
            "UPDATE masini SET verificari_custom_json = %s::jsonb WHERE id = %s",
            (json.dumps(verificari_dict, ensure_ascii=False), int(masina_id)),
        )
        _goleste_cache_masini()
        logger.info(f"Verificările tehnice personalizate au fost actualizate pentru mașina #{masina_id}")

    @classmethod
    def update_componenta_sisteme(cls, masina_id: int, componenta_list: list):
        cls._ensure_sisteme_col()
        cls().execute(
            "UPDATE masini SET componenta_sisteme_json = %s::jsonb WHERE id = %s",
            (json.dumps(componenta_list, ensure_ascii=False), int(masina_id)),
        )
        _goleste_cache_masini()
        logger.info(f"Componența sistemelor a fost actualizată pentru mașina #{masina_id}")

    @classmethod
    def update_parametri_echipament(
        cls,
        masina_id: int,
        *,
        alimentare_electrica: str = "",
        presiune_lucru: str = "",
        locatie_utilaj: str = "",
        km_dus_intors: float = 0.0,
        tipuri_fluide: str = "",
        observatii_tehnice: str = "",
        parametri_tehnici: Optional[dict[str, Any]] = None,
    ):
        cls._ensure_sisteme_col()
        param_clean: dict[str, str] = {}
        if isinstance(parametri_tehnici, dict):
            for k, v in parametri_tehnici.items():
                k_s = str(k or "").strip()
                v_s = str(v or "").strip()
                if k_s:
                    param_clean[k_s] = v_s

        cls().execute(
            """
            UPDATE masini
            SET alimentare_electrica = %s,
                presiune_lucru = %s,
                locatie_utilaj = %s,
                km_dus_intors = %s,
                tipuri_fluide = %s,
                observatii_tehnice = %s,
                parametri_tehnici_json = %s::jsonb
            WHERE id = %s
            """,
            (
                str(alimentare_electrica or "").strip(),
                str(presiune_lucru or "").strip(),
                str(locatie_utilaj or "").strip(),
                _parse_km_dus_intors(km_dus_intors),
                str(tipuri_fluide or "").strip(),
                str(observatii_tehnice or "").strip(),
                json.dumps(param_clean, ensure_ascii=False),
                int(masina_id),
            ),
        )
        _goleste_cache_masini()
        logger.info(f"Parametrii echipamentului #{masina_id} au fost actualizați.")

    @classmethod
    def insert(cls, data: dict):
        cls._ensure_sisteme_col()
        query = """
            INSERT INTO masini (
                firma_id, denumire, tip_masina, serie, an_fabricatie, subansambluri, erori,
                defecte, remediu, piese_necesare, piese_inlocuite, tipuri_fluide,
                data_intretinere, tip_intretinere, fara_intretinere,
                interval_intretinere_zile, ultima_intretinere, sisteme_active,
                verificari_custom_json, componenta_sisteme_json,
                este_masina_noua, prag_interventii, offset_interventii, grila_tarifare,
                alimentare_electrica, presiune_lucru, locatie_utilaj, km_dus_intors,
                observatii_tehnice, parametri_tehnici_json
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb
            )
            RETURNING id
        """
        params = (
            data["firma_id"],
            data["denumire"],
            data.get("tip_masina"),
            data.get("serie") or data.get("nr_serie"),
            data.get("an_fabricatie"),
            data.get("subansambluri"),
            data.get("erori"),
            data.get("defecte"),
            data.get("remediu") or data.get("reparatii"),
            data.get("piese_necesare"),
            data.get("piese_inlocuite"),
            data.get("tipuri_fluide"),
            data.get("data_intretinere"),
            data.get("tip_intretinere"),
            bool(data.get("fara_intretinere", False)),
            max(0, int(data.get("interval_intretinere_zile", 0) or 0)),
            data.get("ultima_intretinere"),
            data.get("sisteme_active") or ALL_SISTEME_DEFAULT,
            json.dumps(data.get("verificari_custom_json") or {}, ensure_ascii=False),
            json.dumps(data.get("componenta_sisteme_json") or [], ensure_ascii=False),
            bool(data.get("este_masina_noua", False)),
            int(data.get("prag_interventii", 20) or 20),
            int(data.get("offset_interventii", 0) or 0),
            data.get("grila_tarifare") or "AUTO",
            str(data.get("alimentare_electrica") or "").strip(),
            str(data.get("presiune_lucru") or "").strip(),
            str(data.get("locatie_utilaj") or "").strip(),
            _parse_km_dus_intors(data.get("km_dus_intors")),
            str(data.get("observatii_tehnice") or "").strip(),
            json.dumps(data.get("parametri_tehnici_json") or {}, ensure_ascii=False),
        )
        res = cls().execute_returning(query, params)
        _goleste_cache_masini()
        logger.info(f"Mașină adăugată: {data['denumire']}")
        return res.get("id") if isinstance(res, dict) else None

    @classmethod
    def update(cls, masina_id: int, data: dict):
        cls._ensure_sisteme_col()
        este_fara = bool(data.get("fara_intretinere", False))
        interval_val = 0 if este_fara else max(0, int(data.get("interval_intretinere_zile", 0) or 0))
        data_urm = None if este_fara else data.get("data_intretinere")

        query = """
            UPDATE masini
            SET denumire = %s,
                tip_masina = %s,
                serie = %s,
                locatie_utilaj = %s,
                km_dus_intors = %s,
                tip_intretinere = %s,
                fara_intretinere = %s,
                interval_intretinere_zile = %s,
                ultima_intretinere = %s,
                data_intretinere = %s
            WHERE id = %s
        """
        params = (
            str(data["denumire"]).strip(),
            (data.get("tip_masina") or "").strip(),
            (data.get("serie") or data.get("nr_serie") or "").strip(),
            str(data.get("locatie_utilaj") or "").strip(),
            _parse_km_dus_intors(data.get("km_dus_intors")),
            data.get("tip_intretinere"),
            este_fara,
            interval_val,
            data.get("ultima_intretinere"),
            data_urm,
            int(masina_id),
        )
        cls().execute(query, params)
        _goleste_cache_masini()
        logger.info(f"Mașina #{masina_id} a fost actualizată.")

    @classmethod
    def delete(cls, masina_id: int):
        query = "DELETE FROM masini WHERE id=%s"
        cls().execute(query, (int(masina_id),))
        _goleste_cache_masini()
        logger.info(f"Mașina #{masina_id} a fost ștearsă")

    # ---------------------------------------------------------
    # DOCUMENTE, SCHEME, DESENE & POZE ASOCIATE UTILAJULUI
    # ---------------------------------------------------------

    @classmethod
    def get_documente(cls, masina_id: int) -> list[dict[str, Any]]:
        cls._ensure_sisteme_col()
        rows = cls().fetch_all(
            """
            SELECT id, masina_id, firma_id, categorie_fisier, titlu, nume_fisier,
                   mime_type, marime_bytes, storage_backend, cale_fisier, url_extern,
                   observatii, creat_la
            FROM masini_documente
            WHERE masina_id = %s
            ORDER BY creat_la DESC, id DESC
            """,
            (int(masina_id),),
        ) or []
        return [dict(r) for r in rows]

    @classmethod
    def get_document_cu_continut(cls, doc_id: int) -> Optional[dict[str, Any]]:
        cls._ensure_sisteme_col()
        row = cls().fetch_one(
            """
            SELECT id, masina_id, firma_id, categorie_fisier, titlu, nume_fisier,
                   mime_type, marime_bytes, storage_backend, cale_fisier, url_extern,
                   continut_binar, observatii, creat_la
            FROM masini_documente
            WHERE id = %s
            """,
            (int(doc_id),),
        )
        return dict(row) if row else None

    @classmethod
    def adauga_document(
        cls,
        *,
        masina_id: int,
        firma_id: Optional[int],
        categorie_fisier: str,
        titlu: str,
        nume_fisier: str,
        mime_type: str,
        continut_bytes: bytes,
        observatii: str = "",
        url_extern: str = "",
    ) -> Optional[int]:
        cls._ensure_sisteme_col()
        if not continut_bytes:
            raise ValueError("Fișierul încărcat este gol.")

        cat_curata = str(categorie_fisier or "Manual / PDF").strip()
        if cat_curata not in CATEGORII_DOCUMENTE_MASINA:
            cat_curata = "Altele"

        nume_curat = str(nume_fisier or "fisier").strip()
        titlu_curat = str(titlu or nume_curat).strip()
        marime = len(continut_bytes)

        with db_cursor() as c:
            c.execute(
                """
                INSERT INTO masini_documente (
                    masina_id, firma_id, categorie_fisier, titlu, nume_fisier,
                    mime_type, marime_bytes, storage_backend, url_extern,
                    continut_binar, observatii
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'db_bytea', %s, %s, %s)
                RETURNING id
                """,
                (
                    int(masina_id),
                    int(firma_id) if firma_id is not None else None,
                    cat_curata,
                    titlu_curat,
                    nume_curat,
                    str(mime_type or "application/octet-stream").strip(),
                    marime,
                    str(url_extern or "").strip(),
                    continut_bytes,
                    str(observatii or "").strip(),
                ),
            )
            inserted = c.fetchone()

        _goleste_cache_masini()
        doc_id = inserted["id"] if isinstance(inserted, dict) and "id" in inserted else None
        logger.info(f"Document atașat mașinii #{masina_id}: {nume_curat} ({cat_curata}, {marime} B)")
        return int(doc_id) if doc_id is not None else None

    @classmethod
    def sterge_document(cls, doc_id: int) -> None:
        cls._ensure_sisteme_col()
        cls().execute("DELETE FROM masini_documente WHERE id = %s", (int(doc_id),))
        _goleste_cache_masini()
        logger.info(f"Documentul #{doc_id} atașat utilajului a fost șters.")


def asigura_coloane_mentenanta_masini():
    _asigura_schema_si_indexuri_masini_once()


def calculeaza_urmatoarea_data_intretinere(
    data_efectuare: date,
    interval_zile: int | None,
    fallback_zile: int = 90,
) -> date:
    zile = int(interval_zile or 0)
    if zile <= 0:
        zile = int(fallback_zile or 90)
    return data_efectuare + timedelta(days=zile)


def scoate_masina_din_intretinere(masina_id: int):
    asigura_coloane_mentenanta_masini()
    with db_cursor() as c:
        c.execute(
            """
            UPDATE masini
            SET fara_intretinere = TRUE,
                data_intretinere = NULL
            WHERE id = %s
            """,
            (int(masina_id),),
        )
    _goleste_cache_masini()


def activeaza_si_programeaza_intretinere(
    masina_id: int,
    data_programata: date,
    interval_zile: int = 0,
    ultima_intretinere: date | None = None,
):
    asigura_coloane_mentenanta_masini()
    with db_cursor() as c:
        c.execute(
            """
            UPDATE masini
            SET fara_intretinere = FALSE,
                data_intretinere = %s,
                interval_intretinere_zile = %s,
                ultima_intretinere = COALESCE(%s, ultima_intretinere)
            WHERE id = %s
            """,
            (
                data_programata,
                max(0, int(interval_zile or 0)),
                ultima_intretinere,
                int(masina_id),
            ),
        )
    _goleste_cache_masini()


def finalizeaza_si_replanifica_intretinere(
    masina_id: int,
    data_finalizare: date,
    urmatoarea_data: date,
    interval_zile: int = 0,
):
    asigura_coloane_mentenanta_masini()
    with db_cursor() as c:
        c.execute(
            """
            UPDATE masini
            SET fara_intretinere = FALSE,
                ultima_intretinere = %s,
                data_intretinere = %s,
                interval_intretinere_zile = CASE
                    WHEN %s > 0 THEN %s
                    ELSE COALESCE(interval_intretinere_zile, 0)
                END
            WHERE id = %s
            """,
            (
                data_finalizare,
                urmatoarea_data,
                int(interval_zile or 0),
                int(interval_zile or 0),
                int(masina_id),
            ),
        )
    _goleste_cache_masini()


class MasiniRepositoryExt(BaseRepository):
    @classmethod
    def ensure_electric_cnc_cols(cls):
        _asigura_schema_si_indexuri_masini_once()

    @classmethod
    def update_control_si_componente_electrice(
        cls,
        masina_id: int,
        tip_control_cnc: str,
        componente_electrice: list[dict],
        gdrive_folder_url: str = "",
        gdrive_folder_id: str = "",
    ):
        cls.ensure_electric_cnc_cols()
        clean_comp = [
            {
                "rol": str(row.get("Rol / Tip") or "").strip(),
                "producator_model": str(row.get("Producător / Model") or "").strip(),
                "axa_zona": str(row.get("Axă / Zonă / Detalii") or "").strip(),
                "observatii": str(row.get("Observații") or "").strip(),
            }
            for row in (componente_electrice or [])
            if any(
                str(row.get(k) or "").strip()
                for k in ("Rol / Tip", "Producător / Model", "Axă / Zonă / Detalii", "Observații")
            )
        ]
        cls().execute(
            """
            UPDATE masini
            SET tip_control_cnc = %s,
                componente_electrice_json = %s::jsonb,
                gdrive_folder_url = %s,
                gdrive_folder_id = %s
            WHERE id = %s
            """,
            (
                str(tip_control_cnc or "").strip(),
                json.dumps(clean_comp, ensure_ascii=False),
                str(gdrive_folder_url or "").strip(),
                str(gdrive_folder_id or "").strip(),
                int(masina_id),
            ),
        )
        _goleste_cache_masini()
        logger.info(f"Actualizat control CNC ({tip_control_cnc}) și componente electrice pentru mașina #{masina_id}.")
```[cite: 14]

---

### 2. `pages/masini.py`

```python
# ----------------------------------
# -------pages/masini.py------------
# ----------------------------------

from datetime import date, timedelta
import streamlit as st

import config
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import (
    ALL_SISTEME_DEFAULT,
    CATEGORII_DOCUMENTE_MASINA,
    EXTENSII_PERMISE_MASINA,
    MasiniRepository,
)
from utils.sectiune_masina_cmms import render_sectiune_cmms_masina

OPT_FRECVENTE = tuple(
    getattr(config, "OPT_FRECVENTE_INTRETINERE", ("Lunară", "Trimestrială", "Semestrială", "Anuală"))
)
FRECVENTA_IMPLICITA = getattr(
    config,
    "FRECVENTA_IMPLICITA",
    OPT_FRECVENTE[1] if len(OPT_FRECVENTE) > 1 else OPT_FRECVENTE[0],
)
INTERVAL_IMPLICIT_ZILE = int(getattr(config, "INTERVAL_IMPLICIT_ZILE", 90))
PAS_INTERVAL_ZILE = int(getattr(config, "PAS_INTERVAL_ZILE", 15))
PLACEHOLDER_FIRMA = getattr(config, "PLACEHOLDER_FIRMA", "-- Alege firma --")
MAX_DOC_SIZE_MB = int(getattr(config, "MAX_DOC_SIZE_MB", 25))
CATEGORII_DOCUMENTE = tuple(
    getattr(config, "OPT_CATEGORII_DOCUMENTE_MASINA", CATEGORII_DOCUMENTE_MASINA)
)
EXTENSII_PERMISE = tuple(
    getattr(config, "EXTENSII_PERMISE_MASINA", EXTENSII_PERMISE_MASINA)
)


def _parse_date_sigur(val, fallback: date) -> date:
    if isinstance(val, date):
        return val
    if val:
        try:
            return date.fromisoformat(str(val)[:10])
        except ValueError:
            pass
    return fallback


def _parse_float_sigur(val, fallback: float = 0.0) -> float:
    if val is None or str(val).strip() == "":
        return fallback
    try:
        parsed = float(val)
        return parsed if parsed >= 0.0 else fallback
    except (TypeError, ValueError):
        return fallback


def _are_valoare_data(val) -> bool:
    if val is None:
        return False
    if isinstance(val, date):
        return True
    return str(val).strip() != ""


def _formateaza_marime(marime_bytes: int | None) -> str:
    val = float(marime_bytes or 0)
    if val < 1024:
        return f"{int(val)} B"
    if val < 1024 * 1024:
        return f"{val / 1024:.1f} KB"
    return f"{val / (1024 * 1024):.2f} MB"


def _invalideaza_cache_masini(firma_id: int | None = None):
    if hasattr(MasiniRepository, "get_all") and hasattr(MasiniRepository.get_all, "clear"):
        MasiniRepository.get_all.clear()

    if hasattr(MasiniRepository, "get_by_firma") and hasattr(MasiniRepository.get_by_firma, "clear"):
        if firma_id is not None:
            try:
                MasiniRepository.get_by_firma.clear(int(firma_id))
                return
            except TypeError:
                pass
        MasiniRepository.get_by_firma.clear()


def _construieste_payload_masina(
    *,
    firma_id: int,
    denumire: str,
    tip_masina: str,
    serie: str,
    locatie_utilaj: str,
    km_dus_intors: float,
    tip_intretinere: str,
    fara_intretinere: bool,
    interval_zile: int,
    data_intretinere: date | None,
    ultima_intretinere: date | None = None,
    include_sisteme: bool = False,
) -> dict:
    este_fara = bool(fara_intretinere)
    interval_curat = 0 if este_fara else max(0, int(interval_zile or 0))
    data_urmatoare = None if este_fara else data_intretinere

    payload = {
        "firma_id": int(firma_id),
        "denumire": denumire.strip(),
        "tip_masina": (tip_masina or "").strip(),
        "serie": (serie or "").strip(),
        "locatie_utilaj": (locatie_utilaj or "").strip(),
        "km_dus_intors": _parse_float_sigur(km_dus_intors, 0.0),
        "tip_intretinere": tip_intretinere,
        "data_intretinere": data_urmatoare,
        "fara_intretinere": este_fara,
        "interval_intretinere_zile": interval_curat,
        "ultima_intretinere": ultima_intretinere,
    }
    if include_sisteme:
        payload["sisteme_active"] = ALL_SISTEME_DEFAULT
    return payload


def _salveaza_masina_noua_cb(firma_id: int):
    denumire = (st.session_state.get("nou_den") or "").strip()
    if not denumire:
        st.session_state["masini_feedback"] = ("error", "⚠️ Completează denumirea mașinii.")
        return

    este_fara = bool(st.session_state.get("masini_chk_fara_intretinere_nou", False))
    tip_int = st.session_state.get("nou_tip_int", FRECVENTA_IMPLICITA)
    interval_zile = int(st.session_state.get("nou_interval_zile", INTERVAL_IMPLICIT_ZILE) or 0)
    data_urm = st.session_state.get("nou_data_int")

    payload = _construieste_payload_masina(
        firma_id=firma_id,
        denumire=denumire,
        tip_masina=st.session_state.get("nou_tip_masina", ""),
        serie=st.session_state.get("nou_serie", ""),
        locatie_utilaj=st.session_state.get("nou_locatie_utilaj", ""),
        km_dus_intors=_parse_float_sigur(st.session_state.get("nou_km_dus_intors"), 0.0),
        tip_intretinere=tip_int,
        fara_intretinere=este_fara,
        interval_zile=interval_zile,
        data_intretinere=data_urm,
        include_sisteme=True,
    )

    try:
        MasiniRepository.insert(payload)
        _invalideaza_cache_masini(firma_id)
        st.session_state["masini_feedback"] = ("success", f"✅ Mașina **{denumire}** a fost adăugată.")
        st.session_state["nou_den"] = ""
        st.session_state["nou_tip_masina"] = ""
        st.session_state["nou_serie"] = ""
        st.session_state["nou_locatie_utilaj"] = ""
        st.session_state["nou_km_dus_intors"] = 0.0
        st.session_state["nou_tip_int"] = FRECVENTA_IMPLICITA
        st.session_state["nou_interval_zile"] = INTERVAL_IMPLICIT_ZILE
        st.session_state["nou_data_int"] = date.today() + timedelta(days=INTERVAL_IMPLICIT_ZILE)
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la adăugare: {exc}")


def _actualizeaza_masina_cb(masina_id: int, firma_id: int, ultima_are_valoare: bool):
    key_prefix = f"m_{firma_id}_{masina_id}"
    denumire = (st.session_state.get(f"{key_prefix}_den") or "").strip()
    if not denumire:
        st.session_state["masini_feedback"] = ("error", "⚠️ Denumirea mașinii nu poate fi goală.")
        return

    este_fara = bool(st.session_state.get(f"chk_fara_int_edit_{firma_id}_{masina_id}", False))
    interval_val = int(st.session_state.get(f"{key_prefix}_interval", INTERVAL_IMPLICIT_ZILE) or 0)
    ultima_val = st.session_state.get(f"{key_prefix}_ultima")
    data_urm_val = st.session_state.get(f"{key_prefix}_data_urm")

    payload_update = _construieste_payload_masina(
        firma_id=firma_id,
        denumire=denumire,
        tip_masina=st.session_state.get(f"{key_prefix}_tip", ""),
        serie=st.session_state.get(f"{key_prefix}_serie", ""),
        locatie_utilaj=st.session_state.get(f"{key_prefix}_loc", ""),
        km_dus_intors=_parse_float_sigur(st.session_state.get(f"{key_prefix}_km"), 0.0),
        tip_intretinere=st.session_state.get(f"{key_prefix}_frec", FRECVENTA_IMPLICITA),
        fara_intretinere=este_fara,
        interval_zile=interval_val,
        data_intretinere=data_urm_val,
        ultima_intretinere=ultima_val if ultima_are_valoare else None,
        include_sisteme=False,
    )

    try:
        if not hasattr(MasiniRepository, "update"):
            raise RuntimeError("MasiniRepository.update nu este implementată.")
        MasiniRepository.update(int(masina_id), payload_update)
        _invalideaza_cache_masini(firma_id)
        st.session_state["masini_feedback"] = ("success", f"✅ Modificările pentru **{denumire}** au fost salvate.")
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la actualizare: {exc}")


def _sterge_masina_cb(masina_id: int, firma_id: int, denumire_afisata: str):
    try:
        if not hasattr(MasiniRepository, "delete"):
            raise RuntimeError("MasiniRepository.delete nu este implementată.")
        MasiniRepository.delete(int(masina_id))
        _invalideaza_cache_masini(firma_id)

        if st.session_state.get(f"masina_activa_{firma_id}") == int(masina_id):
            st.session_state[f"masina_activa_{firma_id}"] = None

        st.session_state["masini_feedback"] = ("warning", f"🗑️ Mașina **{denumire_afisata}** a fost ștearsă.")
        st.session_state["masini_needs_rerun"] = True
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la ștergere: {exc}")


def _afiseaza_feedback():
    feedback = st.session_state.pop("masini_feedback", None)
    if not feedback:
        return
    nivel, mesaj = feedback
    if nivel == "success":
        st.success(mesaj)
    elif nivel == "warning":
        st.warning(mesaj)
    else:
        st.error(mesaj)


def _randare_formular_adaugare(firma_id: int):
    st.markdown("#### ➕ Adaugă Mașină Nouă")

    st.session_state.setdefault("nou_den", "")
    st.session_state.setdefault("nou_tip_masina", "")
    st.session_state.setdefault("nou_serie", "")
    st.session_state.setdefault("nou_locatie_utilaj", "")
    st.session_state.setdefault("nou_km_dus_intors", 0.0)
    st.session_state.setdefault("nou_tip_int", FRECVENTA_IMPLICITA)
    st.session_state.setdefault("nou_interval_zile", INTERVAL_IMPLICIT_ZILE)
    st.session_state.setdefault("nou_data_int", date.today() + timedelta(days=INTERVAL_IMPLICIT_ZILE))

    fara_intretinere_nou = st.checkbox(
        "🚫 Fără întreținere (utilajul nu necesită mentenanță periodică)",
        value=False,
        key="masini_chk_fara_intretinere_nou",
    )

    with st.form("form_adauga_masina_noua"):
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("Denumire Mașină / Utilaj *", key="nou_den")
            st.text_input("Producător / Model", key="nou_tip_masina")
            st.text_input("Serie Fabricație", key="nou_serie")
            st.text_input("Locație mașină / Hală / Punct lucru", placeholder="ex: Hală 2, Linie CNC, Cluj", key="nou_locatie_utilaj")
        with c2:
            st.number_input(
                "Nr. km până la mașină (dus-întors)",
                min_value=0.0,
                max_value=20000.0,
                step=1.0,
                format="%.1f",
                key="nou_km_dus_intors",
            )
            st.selectbox(
                "Frecvență / Tip Întreținere",
                options=list(OPT_FRECVENTE),
                key="nou_tip_int",
            )
            if not fara_intretinere_nou:
                st.number_input(
                    "Durata până la următoarea întreținere (zile)",
                    min_value=0,
                    step=PAS_INTERVAL_ZILE,
                    key="nou_interval_zile",
                )
                st.date_input(
                    "Data următoarei întrețineri",
                    key="nou_data_int",
                )
            else:
                st.caption("ℹ️ Opțiunea **Fără întreținere** este activă — nu se setează dată de întreținere.")

        st.form_submit_button(
            "💾 Salvează Mașina",
            type="primary",
            on_click=_salveaza_masina_noua_cb,
            args=(firma_id,),
        )


@st.fragment
def _randare_parametri_echipament(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"param_{firma_id}_{mid}"
    param_dict = m.get("parametri_tehnici_json") if isinstance(m.get("parametri_tehnici_json"), dict) else {}

    st.markdown("##### 📐 Parametri tehnici & de funcționare")

    with st.form(f"form_parametri_masina_{firma_id}_{mid}"):
        p1, p2 = st.columns(2)
        with p1:
            alim = st.text_input(
                "Alimentare electrică (ex: 400V AC / 3-fazat / 50Hz)",
                value=str(m.get("alimentare_electrica") or ""),
                key=f"{key_prefix}_alim",
            )
            pres = st.text_input(
                "Presiune lucru / pneumatică / hidraulică (ex: 6 bar / 160 bar)",
                value=str(m.get("presiune_lucru") or ""),
                key=f"{key_prefix}_pres",
            )
            loc = st.text_input(
                "Locație / Hală / Linie",
                value=str(m.get("locatie_utilaj") or ""),
                key=f"{key_prefix}_loc",
            )
            km_param = st.number_input(
                "Nr. km până la mașină (dus-întors)",
                min_value=0.0,
                max_value=20000.0,
                step=1.0,
                format="%.1f",
                value=_parse_float_sigur(m.get("km_dus_intors"), 0.0),
                key=f"{key_prefix}_km",
            )
        with p2:
            fluide = st.text_input(
                "Tipuri fluide / lubrifianți / uleiuri",
                value=str(m.get("tipuri_fluide") or ""),
                key=f"{key_prefix}_fluide",
            )
            obs_teh = st.text_area(
                "Observații tehnice generale",
                value=str(m.get("observatii_tehnice") or ""),
                height=145,
                key=f"{key_prefix}_obs",
            )

        st.markdown("**Parametri suplimentari (perechi Denumire = Valoare, câte unul pe linie)**")
        linii_init = "\n".join(f"{k} = {v}" for k, v in param_dict.items() if str(k).strip())
        linii_raw = st.text_area(
            "Parametri personalizați",
            value=linii_init,
            placeholder="Ex:\nPutere instalată = 18.5 kW\nTurație maximă ax = 12000 rpm\nCapacitate rezervor = 120 L",
            height=110,
            key=f"{key_prefix}_extra",
        )

        if st.form_submit_button("💾 Salvează Parametrii Echipamentului", type="primary"):
            param_parsed: dict[str, str] = {}
            for line in str(linii_raw or "").splitlines():
                txt = line.strip()
                if not txt or "=" not in txt:
                    continue
                k_part, v_part = txt.split("=", 1)
                k_clean = k_part.strip()
                v_clean = v_part.strip()
                if k_clean:
                    param_parsed[k_clean] = v_clean

            try:
                MasiniRepository.update_parametri_echipament(
                    mid,
                    alimentare_electrica=alim,
                    presiune_lucru=pres,
                    locatie_utilaj=loc,
                    km_dus_intors=_parse_float_sigur(km_param, 0.0),
                    tipuri_fluide=fluide,
                    observatii_tehnice=obs_teh,
                    parametri_tehnici=param_parsed,
                )
                _invalideaza_cache_masini(firma_id)
                st.success("✅ Parametrii echipamentului au fost salvați.")
                st.rerun(scope="fragment")
            except Exception as exc:
                st.error(f"❌ Eroare la salvarea parametrilor: {exc}")


@st.fragment
def _randare_documente_echipament(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"doc_{firma_id}_{mid}"

    st.markdown("##### 📁 Documentație, Scheme Electrice, Desene & Poze")
    st.caption(
        f"Formate acceptate: {', '.join(ext.upper() for ext in EXTENSII_PERMISE)} "
        f"(max. {MAX_DOC_SIZE_MB} MB / fișier)."
    )

    with st.form(f"form_upload_doc_masina_{firma_id}_{mid}", clear_on_submit=True):
        u1, u2 = st.columns([1.4, 2.0])
        with u1:
            categorie = st.selectbox(
                "Categorie fișier",
                options=list(CATEGORII_DOCUMENTE),
                key=f"{key_prefix}_cat",
            )
        with u2:
            titlu_doc = st.text_input(
                "Titlu / Descriere scurtă (opțional — implicit numele fișierului)",
                key=f"{key_prefix}_titlu",
            )

        fisier_incarc = st.file_uploader(
            "Selectează fișier (PDF, schemă electrică, desen mecanic, poză...)",
            type=list(EXTENSII_PERMISE),
            key=f"{key_prefix}_file",
        )
        obs_doc = st.text_input(
            "Observații fișier (ex: versiune schemă, revizie, panou)",
            key=f"{key_prefix}_obs",
        )

        if st.form_submit_button("📤 Încarcă Fișierul", type="primary"):
            if fisier_incarc is None:
                st.error("⚠️ Selectează un fișier înainte de încărcare.")
            else:
                continut = fisier_incarc.getvalue()
                if len(continut) > MAX_DOC_SIZE_MB * 1024 * 1024:
                    st.error(f"⚠️ Fișierul depășește limita de {MAX_DOC_SIZE_MB} MB.")
                else:
                    try:
                        MasiniRepository.adauga_document(
                            masina_id=mid,
                            firma_id=firma_id,
                            categorie_fisier=categorie,
                            titlu=(titlu_doc or "").strip() or fisier_incarc.name,
                            nume_fisier=fisier_incarc.name,
                            mime_type=fisier_incarc.type or "application/octet-stream",
                            continut_bytes=continut,
                            observatii=obs_doc,
                        )
                        _invalideaza_cache_masini(firma_id)
                        st.success(f"✅ Fișierul **{fisier_incarc.name}** a fost încărcat.")
                        st.rerun(scope="fragment")
                    except Exception as exc:
                        st.error(f"❌ Eroare la încărcarea fișierului: {exc}")

    st.markdown("**Fișiere atașate utilajului**")
    documente = MasiniRepository.get_documente(mid)
    if not documente:
        st.info("Nu există fișiere încărcate pentru acest utilaj.")
        return

    for doc in documente:
        doc_id = int(doc["id"])
        cat_txt = doc.get("categorie_fisier") or "Fișier"
        titlu_txt = doc.get("titlu") or doc.get("nume_fisier") or f"Document #{doc_id}"
        nume_f = doc.get("nume_fisier") or f"document_{doc_id}"
        marime_txt = _formateaza_marime(doc.get("marime_bytes"))
        data_txt = str(doc.get("creat_la") or "")[:16]
        mime_low = str(doc.get("mime_type") or "").lower()
        ext_low = nume_f.rsplit(".", 1)[-1].lower() if "." in nume_f else ""
        este_imagine = mime_low.startswith("image/") or ext_low in ("png", "jpg", "jpeg", "webp")

        with st.container(border=True):
            c_info, c_dl, c_del = st.columns([4.0, 1.3, 1.0], vertical_alignment="center")
            with c_info:
                st.markdown(f"**[{cat_txt}] {titlu_txt}**")
                st.caption(f"Fișier: `{nume_f}` | Dimensiune: {marime_txt} | Încărcat: {data_txt}")
                if doc.get("observatii"):
                    st.caption(f"Observații: {doc['observatii']}")

            with c_dl:
                if st.button("⬇️ Pregătește descărcarea", key=f"prep_dl_{key_prefix}_{doc_id}", use_container_width=True):
                    doc_complet = MasiniRepository.get_document_cu_continut(doc_id)
                    raw_bytes = (
                        bytes(doc_complet["continut_binar"])
                        if doc_complet and doc_complet.get("continut_binar")
                        else b""
                    )
                    if raw_bytes:
                        st.session_state[f"doc_bytes_{doc_id}"] = raw_bytes
                    else:
                        st.caption("Indisponibil")

                cached_bytes = st.session_state.get(f"doc_bytes_{doc_id}")
                if cached_bytes:
                    st.download_button(
                        label="📥 Descarcă acum",
                        data=cached_bytes,
                        file_name=nume_f,
                        mime=doc.get("mime_type") or "application/octet-stream",
                        key=f"dl_{key_prefix}_{doc_id}",
                        use_container_width=True,
                    )

            with c_del:
                if st.button("🗑️ Șterge", key=f"del_{key_prefix}_{doc_id}", use_container_width=True):
                    try:
                        MasiniRepository.sterge_document(doc_id)
                        st.session_state.pop(f"doc_bytes_{doc_id}", None)
                        _invalideaza_cache_masini(firma_id)
                        st.success(f"🗑️ Fișierul **{nume_f}** a fost șters.")
                        st.rerun(scope="fragment")
                    except Exception as exc:
                        st.error(f"❌ Eroare la ștergere: {exc}")

            if este_imagine:
                with st.expander("🖼️ Previzualizare imagine", expanded=False):
                    doc_img = MasiniRepository.get_document_cu_continut(doc_id)
                    img_bytes = (
                        bytes(doc_img["continut_binar"]) if doc_img and doc_img.get("continut_binar") else b""
                    )
                    if img_bytes:
                        st.image(img_bytes, caption=titlu_txt, use_container_width=True)
                    else:
                        st.caption("Imagine indisponibilă.")


def _randare_detalii_utilaj(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"m_{firma_id}_{mid}"
    este_fara = bool(m.get("fara_intretinere", False))
    denumire_curenta = str(m.get("denumire") or "")

    fara_int_edit = st.checkbox(
        "🚫 Fără întreținere",
        value=este_fara,
        key=f"chk_fara_int_edit_{firma_id}_{mid}",
    )

    int_curent = int(m.get("interval_intretinere_zile") or 0)
    interval_default = int_curent if int_curent > 0 else INTERVAL_IMPLICIT_ZILE
    ultima_raw = m.get("ultima_intretinere")
    ultima_are_valoare = _are_valoare_data(ultima_raw)

    st.session_state.setdefault(f"{key_prefix}_den", denumire_curenta)
    st.session_state.setdefault(f"{key_prefix}_tip", str(m.get("tip_masina") or ""))
    st.session_state.setdefault(f"{key_prefix}_serie", str(m.get("serie") or ""))
    st.session_state.setdefault(f"{key_prefix}_loc", str(m.get("locatie_utilaj") or ""))
    st.session_state.setdefault(f"{key_prefix}_km", _parse_float_sigur(m.get("km_dus_intors"), 0.0))

    frec_curenta = str(m.get("tip_intretinere") or FRECVENTA_IMPLICITA)
    frec_valida = frec_curenta if frec_curenta in OPT_FRECVENTE else FRECVENTA_IMPLICITA
    st.session_state.setdefault(f"{key_prefix}_frec", frec_valida)
    st.session_state.setdefault(f"{key_prefix}_interval", interval_default)
    st.session_state.setdefault(f"{key_prefix}_ultima", _parse_date_sigur(ultima_raw, date.today()))
    st.session_state.setdefault(
        f"{key_prefix}_data_urm",
        _parse_date_sigur(
            m.get("data_intretinere"),
            date.today() + timedelta(days=interval_default),
        ),
    )

    with st.form(f"form_editeaza_masina_{firma_id}_{mid}"):
        e1, e2 = st.columns(2)
        with e1:
            st.text_input("Denumire Mașină / Utilaj *", key=f"{key_prefix}_den")
            st.text_input("Producător / Model", key=f"{key_prefix}_tip")
            st.text_input("Serie Fabricație", key=f"{key_prefix}_serie")
            st.text_input("Locație mașină / Hală / Punct lucru", key=f"{key_prefix}_loc")

        with e2:
            st.number_input(
                "Nr. km până la mașină (dus-întors)",
                min_value=0.0,
                max_value=20000.0,
                step=1.0,
                format="%.1f",
                key=f"{key_prefix}_km",
            )
            st.selectbox(
                "Frecvență / Tip Întreținere",
                options=list(OPT_FRECVENTE),
                key=f"{key_prefix}_frec",
            )
            st.number_input(
                "Durata până la următoarea întreținere (zile)",
                min_value=0,
                step=PAS_INTERVAL_ZILE,
                key=f"{key_prefix}_interval",
            )
            st.date_input(
                "Ultima întreținere",
                key=f"{key_prefix}_ultima",
            )

            if not fara_int_edit:
                st.date_input(
                    "Data următoarei întrețineri",
                    key=f"{key_prefix}_data_urm",
                )
            else:
                st.caption("ℹ️ Mașina este marcată **Fără întreținere** — data următoarei întrețineri va fi golită.")

        b_save, b_del = st.columns([2, 1])
        b_save.form_submit_button(
            "💾 Salvează Modificările",
            type="primary",
            on_click=_actualizeaza_masina_cb,
            args=(mid, firma_id, ultima_are_valoare),
        )
        b_del.form_submit_button(
            "🗑️ Șterge Mașina",
            on_click=_sterge_masina_cb,
            args=(mid, firma_id, denumire_curenta),
        )

    tab_cmms, tab_param, tab_doc = st.tabs([
        "⚙️ CMMS & Sisteme",
        "📐 Parametri Echipament",
        "📁 Documente, Scheme & Poze",
    ])

    with tab_cmms:
        render_sectiune_cmms_masina(
            firma_id=firma_id,
            masina_obj=m,
        )

    with tab_param:
        _randare_parametri_echipament(m, firma_id)

    with tab_doc:
        _randare_documente_echipament(m, firma_id)


def _randare_lista_utilaje(firma_id: int, sel_firma: str):
    st.markdown(f"#### 📋 Utilaje înregistrate — {sel_firma}")
    masini_firma = MasiniRepository.get_by_firma(firma_id) or []
    if not masini_firma:
        st.info("Nu există utilaje înregistrate pentru această firmă.")
        return

    activ_key = f"masina_activa_{firma_id}"
    masina_activa_id = st.session_state.get(activ_key)

    for m in masini_firma:
        mid = int(m["id"])
        este_fara = bool(m.get("fara_intretinere", False))
        eticheta_int = "🚫 Fără întreținere" if este_fara else f"📅 Următoarea: {m.get('data_intretinere') or '-'}"
        loc_m = str(m.get("locatie_utilaj") or "").strip()
        km_m = _parse_float_sigur(m.get("km_dus_intors"), 0.0)
        extra_info = []
        if loc_m:
            extra_info.append(f"📍 {loc_m}")
        if km_m > 0:
            extra_info.append(f"🛣️ {km_m:g} km dus-întors")
        extra_txt = f" | {' · '.join(extra_info)}" if extra_info else ""
        este_deschis = masina_activa_id == mid

        with st.expander(f"⚙️ {m.get('denumire')} ({eticheta_int}){extra_txt}", expanded=este_deschis):
            if st.button(
                "🔼 Închide detaliile" if este_deschis else "✏️ Editează / Vezi CMMS",
                key=f"btn_toggle_{firma_id}_{mid}",
            ):
                st.session_state[activ_key] = None if este_deschis else mid
                st.rerun()

            if este_deschis:
                _randare_detalii_utilaj(m, firma_id)


def render_masini():
    st.subheader("⚙️ Gestiune Mașini / Utilaje")
    _afiseaza_feedback()

    firme_db = FirmeRepository.get_all() or []
    if not firme_db:
        st.warning("⚠️ Adaugă mai întâi cel puțin o firmă din modulul **Firme**.")
        return

    firme_map = {f["nume_firma"]: f for f in firme_db if f.get("nume_firma")}
    opt_firme = [PLACEHOLDER_FIRMA] + sorted(firme_map.keys(), key=lambda x: x.strip().lower())

    sel_firma = st.selectbox("1. Selectează Firma", options=opt_firme, key="masini_sel_firma")
    if sel_firma == PLACEHOLDER_FIRMA:
        st.info("ℹ️ Alege o firmă pentru a vedea, edita sau adăuga utilaje.")
        return

    firma_id = int(firme_map[sel_firma]["id"])

    st.markdown("---")
    _randare_formular_adaugare(firma_id)

    st.markdown("---")
    _randare_lista_utilaje(firma_id, sel_firma)

    if st.session_state.pop("masini_needs_rerun", False):
        st.rerun()
```[cite: 13]

---

### 3. Actualizarea în `services/pdf_service.py` (la datele echipamentului în `genereaza_pdf`)

În funcția `genereaza_pdf(data)` din `services/pdf_service.py`, la blocul `detalii_data`, adaugă locația mașinii și nr. de km dus-întors[cite: 15]:

```python
    locatie_masina = str(
        data.get("locatie_utilaj")
        or data.get("locatie_masina")
        or data.get("locatie")
        or ""
    ).strip()
    km_raw = data.get("km_dus_intors")
    if km_raw in (None, ""):
        km_raw = data.get("distanta_km")
    try:
        km_val = float(km_raw) if km_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        km_val = 0.0

    parti_loc_km = []
    if locatie_masina:
        parti_loc_km.append(f"Locație: {locatie_masina}")
    if km_val > 0:
        parti_loc_km.append(f"Km dus-întors: {formateaza_numar_ro(km_val)} km")
    linie_loc_km = " | ".join(parti_loc_km) if parti_loc_km else "Locație / Km dus-întors: Nespecificat"

    detalii_data = [
        [Paragraph("<b>DETALII CLIENT</b>", s_bold), Paragraph("<b>DETALII ECHIPAMENT</b>", s_bold)],
        [Paragraph(f"Client: {data.get('client') or 'Nespecificat'}", s_normal),
         Paragraph(f"Echipament: {data.get('masina', '')} ({data.get('subansamblu', '')})", s_normal)],
        [Paragraph(f"Durată: <b>{durata_formatata}</b>", s_normal),
         Paragraph(f"{linie_loc_km}", s_normal)],
        [Paragraph(f"Cod Eroare: {data.get('cod_eroare', 'N/A')}", s_normal),
         Paragraph(f"<b>Stare Finală: {data.get('stare_finala', '')}</b>", s_normal)],
    ]
```[cite: 15]

Dacă la generarea PDF-ului în `pages/activitati.py` mai trebuie transmis în dict-ul `data` către `genereaza_pdf(...)` câmpul `locatie_utilaj` / `km_dus_intors` din obiectul mașinii selectate, trimite-mi `pages/activitati.py` și îl legăm direct și acolo.