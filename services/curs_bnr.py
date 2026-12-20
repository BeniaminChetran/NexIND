#---------------------------------------------------------
#-------------------services/curs_bnr.py -----------------
#---------------------------------------------------------

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import streamlit as st

from services.oferte_constants import CURS_CACHE_TTL_SEC

KEY_CURS_BNR = "curs_bnr_eur_ron"
KEY_CURSURI_RON = "cursuri_valutare_ron"
KEY_PROMPT_AFISAT_SESIUNE = "curs_bnr_prompt_afisat_sesiune"
KEY_CURS_INPUT_TEXT = "curs_bnr_input_text"
KEY_CURS_SURSA = "curs_bnr_sursa"

MESAJ_EROARE_CURS = "Nu s-a putut obtine curs valutar. Introdu valoarea cursului valutar."


def _to_decimal_pozitiv(valoare: float | int | str | Decimal | None) -> Decimal | None:
    if valoare is None:
        return None
    if isinstance(valoare, str):
        curat = valoare.strip().replace(" ", "").replace(",", ".")
        if not curat:
            return None
    else:
        curat = valoare

    try:
        dec = Decimal(str(curat))
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not dec.is_finite() or dec <= 0:
        return None
    return dec


def rotunjeste_curs_in_sus(valoare: float | int | str | Decimal | None) -> float | None:
    """Rotunjește cursul la 2 zecimale: >= 5 la a 3-a zecimală în sus, < 5 în jos."""
    dec = _to_decimal_pozitiv(valoare)
    if dec is None:
        return None
    rotunjit = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(rotunjit)


def _fetch_curs_bnr_live_safe() -> float | None:
    try:
        from services.oferte_calculator import fetch_curs_bnr_live
        return fetch_curs_bnr_live()
    except Exception:
        return None


@st.cache_data(ttl=CURS_CACHE_TTL_SEC)
def _fetch_cursuri_ron_cached() -> dict[str, float]:
    cursuri: dict[str, float] = {"RON": 1.0}
    eur_raw = _fetch_curs_bnr_live_safe()
    eur_rot = rotunjeste_curs_in_sus(eur_raw)
    if eur_rot is not None:
        cursuri["EUR"] = eur_rot
    return cursuri


def _obtine_cursuri_sesiune() -> dict[str, float]:
    cursuri: dict[str, float] = {"RON": 1.0}

    saved_map = st.session_state.get(KEY_CURSURI_RON)
    if isinstance(saved_map, dict):
        for k, v in saved_map.items():
            mon = str(k or "").strip().upper()
            if mon == "RON":
                cursuri["RON"] = 1.0
                continue
            dec = _to_decimal_pozitiv(v)
            if dec is not None:
                cursuri[mon] = float(dec)

    eur_sesiune = rotunjeste_curs_in_sus(st.session_state.get(KEY_CURS_BNR))
    if eur_sesiune is not None:
        cursuri["EUR"] = eur_sesiune

    return cursuri


def _salveaza_cursuri_sesiune(cursuri: dict[str, float], sursa: str | None = None) -> None:
    curat: dict[str, float] = {"RON": 1.0}
    for k, v in cursuri.items():
        mon = str(k or "").strip().upper()
        if mon == "RON":
            continue
        dec = _to_decimal_pozitiv(v)
        if dec is not None:
            curat[mon] = float(dec)

    st.session_state[KEY_CURSURI_RON] = curat
    if "EUR" in curat:
        st.session_state[KEY_CURS_BNR] = curat["EUR"]
    if sursa:
        st.session_state[KEY_CURS_SURSA] = sursa


def este_sesiune_autentificata() -> bool:
    """Verifică dacă utilizatorul a trecut de autentificare (după introducerea parolei)."""
    for cheie in (
        "sesiune_logata",
        "autentificat",
        "is_authenticated",
        "logged_in",
        "utilizator_autentificat",
        "sesiune_autentificata",
    ):
        val = st.session_state.get(cheie)
        if isinstance(val, bool) and val:
            return True
        if isinstance(val, dict) and val:
            return True
    return False


def seteaza_curs_valutar_manual(moneda: str, valoare_text: str) -> tuple[bool, str]:
    """Validează și salvează un curs față de RON (ex.: EUR sau USD) în sesiune."""
    mon = str(moneda or "").strip().upper()
    if not mon or mon == "RON":
        return False, "Moneda trebuie să fie diferită de RON (ex.: EUR, USD)."

    curs = rotunjeste_curs_in_sus(valoare_text)
    if curs is None:
        return False, f"Introdu un curs numeric pozitiv pentru {mon}/RON (ex.: 4.98)."

    cursuri = _obtine_cursuri_sesiune()
    cursuri[mon] = curs
    _salveaza_cursuri_sesiune(cursuri, sursa="manual")
    st.session_state[KEY_PROMPT_AFISAT_SESIUNE] = True
    return True, f"Curs actualizat: 1 {mon} = {curs:.2f} RON"


def seteaza_curs_bnr_manual(valoare_text: str) -> tuple[bool, str]:
    """Wrapper păstrat pentru compatibilitate (EUR/RON)."""
    return seteaza_curs_valutar_manual("EUR", valoare_text)


def obtine_cursuri_ron(*, forta_refresh: bool = False) -> dict[str, float]:
    """Returnează dicționarul de cursuri față de RON (din sesiune sau cache/live)."""
    if forta_refresh:
        _fetch_cursuri_ron_cached.clear()

    cursuri_sesiune = _obtine_cursuri_sesiune()
    if not forta_refresh and "EUR" in cursuri_sesiune:
        return cursuri_sesiune

    cursuri_live = _fetch_cursuri_ron_cached()
    merged = dict(cursuri_live)
    for k, v in cursuri_sesiune.items():
        if k != "RON":
            merged[k] = v

    if "EUR" in merged:
        _salveaza_cursuri_sesiune(merged, sursa="bnr" if "EUR" in cursuri_live else None)
    return merged


def actualizeaza_curs_bnr(forta_refresh: bool = True) -> float | None:
    """Reîncearcă preluarea cursului BNR și actualizează sesiunea."""
    if forta_refresh:
        _fetch_cursuri_ron_cached.clear()

    cursuri_live = _fetch_cursuri_ron_cached()
    if "EUR" in cursuri_live:
        cursuri = _obtine_cursuri_sesiune()
        cursuri.update(cursuri_live)
        _salveaza_cursuri_sesiune(cursuri, sursa="bnr")
        return cursuri_live["EUR"]

    return rotunjeste_curs_in_sus(st.session_state.get(KEY_CURS_BNR))


def obtine_curs_bnr() -> float | None:
    """Returnează cursul EUR/RON (2 zecimale, ROUND_HALF_UP) din sesiune sau BNR."""
    cursuri = obtine_cursuri_ron(forta_refresh=False)
    return cursuri.get("EUR")


def converteste_valuta(
    suma: float | int | Decimal | None,
    moneda_sursa: str,
    moneda_tinta: str,
    curs_eur_ron: float | None = None,
    cursuri_ron: dict[str, float] | None = None,
) -> tuple[bool, float]:
    """
    Convertește o sumă între RON, EUR și alte valute cotate în RON (ex.: USD -> EUR via RON).
    Returnează (ok, valoare_rotunjita_2_zecimale).
    """
    src = str(moneda_sursa or "").strip().upper()
    dst = str(moneda_tinta or "").strip().upper()
    dec_suma = _to_decimal_pozitiv(suma)
    if dec_suma is None:
        raw_dec = _to_decimal_pozitiv(0)
        val_zero = Decimal("0.00") if raw_dec is None else Decimal("0.00")
        try:
            s_dec = Decimal(str(suma if suma is not None else 0))
            if not s_dec.is_finite():
                return False, 0.0
            if src == dst:
                return True, float(s_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if s_dec == 0:
                return True, 0.0
        except Exception:
            return False, 0.0
        return False, 0.0

    if src == dst:
        return True, float(dec_suma.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    cursuri: dict[str, Decimal] = {"RON": Decimal("1")}

    cursuri_ses = _obtine_cursuri_sesiune()
    for k, v in cursuri_ses.items():
        d = _to_decimal_pozitiv(v)
        if d is not None:
            cursuri[str(k).strip().upper()] = d

    if cursuri_ron:
        for k, v in cursuri_ron.items():
            d = _to_decimal_pozitiv(v)
            if d is not None:
                cursuri[str(k).strip().upper()] = d

    if curs_eur_ron is not None:
        d_eur = _to_decimal_pozitiv(curs_eur_ron)
        if d_eur is not None:
            cursuri["EUR"] = d_eur

    if src not in cursuri or dst not in cursuri:
        return False, float(dec_suma.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    suma_ron = dec_suma * cursuri[src]
    rezultat = suma_ron / cursuri[dst]
    return True, float(rezultat.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@st.dialog("Curs valutar BNR")
def _dialog_curs_bnr_lipsa() -> None:
    st.error(MESAJ_EROARE_CURS)

    valoare_text = st.text_input(
        "Curs valutar EUR / RON",
        key=KEY_CURS_INPUT_TEXT,
        placeholder="ex.: 4.98",
    )

    if st.button("Actualizează curs", type="primary", use_container_width=True, key="btn_actualizeaza_curs_bnr_popup"):
        ok, mesaj = seteaza_curs_bnr_manual(valoare_text)
        if ok:
            st.success(mesaj)
            st.rerun()
        else:
            st.warning(mesaj)


def verifica_si_cere_curs_bnr_post_login(*, fortat: bool = False) -> float | None:
    """
    Rulează o singură dată pe sesiune după autentificare dacă nu se poate obține cursul BNR.
    Nu modifică pages/oferte.py.
    """
    if not este_sesiune_autentificata():
        return rotunjeste_curs_in_sus(st.session_state.get(KEY_CURS_BNR))

    curs = obtine_curs_bnr()
    if curs is not None:
        return curs

    deja_afisat = bool(st.session_state.get(KEY_PROMPT_AFISAT_SESIUNE, False))
    if fortat or not deja_afisat:
        st.session_state[KEY_PROMPT_AFISAT_SESIUNE] = True
        _dialog_curs_bnr_lipsa()

    return None
    