# ------------------------------------------
# ------- utils/context_selectie.py --------
# ------------------------------------------

from __future__ import annotations

import streamlit as st

_PLACEHOLDERS_FIRMA = frozenset({
    "",
    "-- Alege firma --",
    "Toate firmele",
    "Fără firmă",
})

_PLACEHOLDERS_MASINA = frozenset({
    "",
    "Nicio mașină",
    "General / Fără mașină",
    "Toate mașinile / General",
    "Toate utilajele",
    "-- Alege mașina --",
    "-- Fără utilaj / Introducere manuală --",
})


def init_context_selectie() -> None:
    st.session_state.setdefault("ctx_firma", None)
    st.session_state.setdefault("ctx_firma_id", None)
    st.session_state.setdefault("ctx_masina", None)
    st.session_state.setdefault("ctx_masina_id", None)
    st.session_state.setdefault("ctx_version", 0)


def seteaza_context_selectie(
    firma: str | None = None,
    masina: str | None = None,
    *,
    firma_id: int | None = None,
    masina_id: int | None = None,
    incrementeaza_versiune: bool = True,
) -> None:
    init_context_selectie()
    schimbat = False

    if firma is not None:
        f_clean = str(firma).strip()
        nou_f = None if f_clean in _PLACEHOLDERS_FIRMA else f_clean
        if st.session_state.get("ctx_firma") != nou_f:
            st.session_state["ctx_firma"] = nou_f
            schimbat = True
        if nou_f is None:
            st.session_state["ctx_firma_id"] = None
            st.session_state["ctx_masina"] = None
            st.session_state["ctx_masina_id"] = None
        elif firma_id is not None:
            st.session_state["ctx_firma_id"] = int(firma_id)

    if masina is not None:
        m_clean = str(masina).strip()
        nou_m = None if m_clean in _PLACEHOLDERS_MASINA else m_clean
        if st.session_state.get("ctx_masina") != nou_m:
            st.session_state["ctx_masina"] = nou_m
            schimbat = True
        if nou_m is None:
            st.session_state["ctx_masina_id"] = None
        elif masina_id is not None:
            st.session_state["ctx_masina_id"] = int(masina_id)

    if incrementeaza_versiune and schimbat:
        st.session_state["ctx_version"] = int(st.session_state.get("ctx_version", 0)) + 1


def reseteaza_context_selectie(*, doar_masina: bool = False) -> None:
    init_context_selectie()
    if doar_masina:
        st.session_state["ctx_masina"] = None
        st.session_state["ctx_masina_id"] = None
    else:
        st.session_state["ctx_firma"] = None
        st.session_state["ctx_firma_id"] = None
        st.session_state["ctx_masina"] = None
        st.session_state["ctx_masina_id"] = None
    st.session_state["ctx_version"] = int(st.session_state.get("ctx_version", 0)) + 1


def get_context_activ() -> tuple[str | None, int | None, str | None, int | None, dict]:
    """
    Returnează contextul global activ sub forma:
      (firma_nume, firma_id, masina_nume, masina_id, extra_dict)
    """
    init_context_selectie()

    firma = st.session_state.get("ctx_firma")
    masina = st.session_state.get("ctx_masina")

    firma_clean = firma.strip() if isinstance(firma, str) and firma.strip() else None
    masina_clean = masina.strip() if isinstance(masina, str) and masina.strip() else None

    def _to_int_or_none(val):
        if val is None or val == "":
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    firma_id = _to_int_or_none(st.session_state.get("ctx_firma_id"))
    masina_id = _to_int_or_none(st.session_state.get("ctx_masina_id"))

    extra = {
        "firma": firma_clean,
        "firma_id": firma_id,
        "masina": masina_clean,
        "masina_id": masina_id,
    }
    return firma_clean, firma_id, masina_clean, masina_id, extra


def get_context_activ_names() -> tuple[str | None, str | None]:
    firma_clean, _, masina_clean, _, _ = get_context_activ()
    return firma_clean, masina_clean


def aplica_context_la_tab(
    tab_prefix: str,
    optiuni_firme: list[str],
    default_firma: str,
    key_firma: str,
    optiuni_masini: list[str] | None = None,
    default_masina: str | None = None,
    key_masina: str | None = None,
    draft: dict | None = None,
    campo_firma: str = "sel_firma",
    campo_masina: str = "sel_masina",
    sincronizeaza_la_schimbare: bool = True,
) -> None:
    init_context_selectie()
    ver_curenta = int(st.session_state.get("ctx_version", 0))
    ver_key = f"_{tab_prefix}_ctx_version"
    init_flag = f"_{tab_prefix}_ctx_aplicat"

    deja_aplicat = bool(st.session_state.get(init_flag))
    ver_anterioara = st.session_state.get(ver_key, -1)

    if deja_aplicat and (not sincronizeaza_la_schimbare or ver_anterioara == ver_curenta):
        return

    ctx_f = st.session_state.get("ctx_firma")
    ctx_m = st.session_state.get("ctx_masina")

    if key_firma:
        aleasa_f = ctx_f if (ctx_f and ctx_f in optiuni_firme) else default_firma
        if aleasa_f in optiuni_firme:
            st.session_state[key_firma] = aleasa_f
            if isinstance(draft, dict) and campo_firma:
                draft[campo_firma] = aleasa_f

    if key_masina and optiuni_masini:
        aleasa_m = ctx_m if (ctx_m and ctx_m in optiuni_masini) else default_masina
        if aleasa_m in optiuni_masini:
            st.session_state[key_masina] = aleasa_m
            if isinstance(draft, dict) and campo_masina:
                draft[campo_masina] = aleasa_m

    st.session_state[init_flag] = True
    st.session_state[ver_key] = ver_curenta


def sorteaza_firme_alfabetic(firme: list[dict] | None) -> list[dict]:
    if not firme:
        return []
    return sorted(
        firme,
        key=lambda f: str((f or {}).get("nume_firma") or "").strip().lower(),
    )


def sorteaza_masini_alfabetic(masini: list[dict] | None) -> list[dict]:
    if not masini:
        return []
    return sorted(
        masini,
        key=lambda m: str((m or {}).get("denumire") or "").strip().lower(),
    )


def sorteaza_piese_alfabetic(piese: list[dict] | None) -> list[dict]:
    if not piese:
        return []
    return sorted(
        piese,
        key=lambda p: str((p or {}).get("denumire") or "").strip().lower(),
    )