# ------------------------------
# ---- config.py (Optimizat) ---
# ------------------------------

from __future__ import annotations
import logging
import os
from contextlib import contextmanager

from dotenv import load_dotenv
import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("NexIndCMMS")

MAX_DOC_SIZE_MB: int = int(os.getenv("MAX_DOC_SIZE_MB", "25"))
OPT_CATEGORII_DOCUMENTE_MASINA: tuple[str, ...] = (
    "Schemă electrică",
    "Desen mecanic",
    "Manual / PDF",
    "Poză",
    "Altele",
)
EXTENSII_PERMISE_MASINA: tuple[str, ...] = (
    "pdf", "png", "jpg", "jpeg", "webp", "dxf", "dwg", "step", "stp", "xlsx", "xls", "doc", "docx", "txt"
)

try:
    import streamlit as st
    _IN_STREAMLIT = True
except Exception:
    st = None
    _IN_STREAMLIT = False


def _obtine_database_url() -> str | None:
    if _IN_STREAMLIT and st is not None:
        try:
            url = st.secrets.get("DATABASE_URL")
            if url:
                return str(url).strip()
        except Exception:
            pass
    url = os.getenv("DATABASE_URL")
    return str(url).strip() if url else None


def _creeaza_pool() -> ThreadedConnectionPool:
    db_url = _obtine_database_url()
    if not db_url:
        raise ValueError("DATABASE_URL nu este setat în st.secrets sau variabilele de mediu.")
    pool = ThreadedConnectionPool(1, 20, db_url)
    logger.info("Connection Pool inițializat cu succes.")
    return pool


if _IN_STREAMLIT and st is not None:
    @st.cache_resource
    def init_connection_pool():
        try:
            return _creeaza_pool()
        except Exception as e:
            logger.error(f"Eroare critică la inițializarea Connection Pool: {e}")
            try:
                st.error(f"Eroare critică la inițializarea Connection Pool Supabase: {e}")
                st.stop()
            except Exception:
                raise
else:
    def init_connection_pool():
        return _creeaza_pool()


db_pool = init_connection_pool()


def _preia_conexiune_valida():
    conn = db_pool.getconn()
    if conn is None or conn.closed:
        if conn is not None:
            try:
                db_pool.putconn(conn, close=True)
            except Exception:
                pass
        conn = db_pool.getconn()
    return conn


@contextmanager
def get_connection():
    """Gestionează conexiunea din pool cu commit/rollback automat."""
    conn = _preia_conexiune_valida()
    try:
        yield conn
        if conn and not conn.closed:
            conn.commit()
    except psycopg2.OperationalError as e:
        try:
            if conn and not conn.closed:
                conn.rollback()
        except Exception:
            pass
        logger.warning(f"Conexiune DB întreruptă, va fi închisă la eliberare: {e}")
        if conn is not None:
            try:
                db_pool.putconn(conn, close=True)
                conn = None
            except Exception:
                pass
        raise
    except Exception as e:
        try:
            if conn and not conn.closed:
                conn.rollback()
        except Exception:
            pass
        logger.error(f"Eroare în transacția DB, rollback efectuat: {e}")
        raise
    finally:
        if conn is not None:
            try:
                db_pool.putconn(conn, close=bool(conn.closed))
            except Exception:
                pass


@contextmanager
def db_cursor(cursor_factory=psycopg2.extras.RealDictCursor):
    """Furnizează un cursor deschis pe o conexiune gestionată automat."""
    with get_connection() as conn:
        cur = conn.cursor(cursor_factory=cursor_factory)
        try:
            yield cur
        finally:
            cur.close()
