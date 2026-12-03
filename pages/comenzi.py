# ----------------------------------
# -------pages/comenzi.py-----------
# ----------------------------------

import json
from typing import Any
import pandas as pd
import streamlit as st

from config import db_cursor
from repositories.necesar_piese_repository import NecesarPieseRepository
from repositories.piese_repository import (
    OPTIUNI_STARE_COMANDA,
    PieseRepository,
    _normalizeaza_pret,
    _normalizeaza_stare_comanda,
    _normalizeaza_valuta,
    normalizeaza_text_compact,
)
from repositories.reparatii_repository import ReparatiiRepository

EDITOR_KEY = "comenzi_editor_clienti_stabil"

STARI_VALIDE_LOW = frozenset({
    "de comandat", "necesara", "necesare",
    "de căutat", "de cautat",
    "de ofertat",
    "comandată", "comandata",
    "ofertată", "ofertata",
    "în așteptare", "in asteptare",
    "anulată", "anulata",
})

STARI_DE_COMANDAT_RAW = frozenset({"de comandat", "necesara", "necesare"})

CHEI_FURNIZOR = (
    "furnizor",
    "furnizor_piesa",
    "nume_furnizor",
    "furnizor_principal",
    "supplier",
    "link_furnizor",
)

CHEI_DENUMIRE_COMP = (
    "Componenta / Cod / Parametri",
    "Componenta",
    "Piesa",
    "piesa",
    "denumire",
)


def _to_float(val: Any, default: float = 1.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(str(val).strip().replace(",", "."))
        return num if pd.notna(num) and num > 0 else default
    except (TypeError, ValueError):
        return default


def _to_int_or_none(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        if pd.isna(val):
            return None
        s = str(val).strip()
        return int(float(s)) if s else None
    except (TypeError, ValueError):
        return None


def _parse_json_list(raw_val: Any) -> list[dict[str, Any]]:
    items = raw_val
    if isinstance(raw_val, str):
        s = raw_val.strip()
        if not s:
            return []
        try:
            items = json.loads(s)
        except Exception:
            return []
    return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []


def _normalizeaza_stare_comanda_sigur(stare_raw: Any, fallback: str = "De comandat") -> str:
    txt = normalizeaza_text_compact(stare_raw)
    if not txt:
        return _normalizeaza_stare_comanda(fallback)
    if txt.lower() in STARI_DE_COMANDAT_RAW:
        return "De comandat"
    return _normalizeaza_stare_comanda(txt)


def _extrage_furnizor_piesa(piesa_row: dict[str, Any]) -> str:
    for k in CHEI_FURNIZOR:
        val = normalizeaza_text_compact(piesa_row.get(k))
        if val:
            return val
    return "Fără furnizor setat"


def _extrage_denumire_comp(item: dict[str, Any]) -> str:
    for k in CHEI_DENUMIRE_COMP:
        val = normalizeaza_text_compact(item.get(k))
        if val:
            return val
    return ""


def _actualizeaza_stare_in_raport_json(
    tabela: str,
    record_id: int,
    den_piesa: str,
    stare_noua: str,
) -> bool:
    if tabela not in ("reparatii", "reparatii_electronice"):
        return False
    camp_json = "piese_json" if tabela == "reparatii" else "componente_json"
    den_target = normalizeaza_text_compact(den_piesa).lower()
    if not den_target:
        return False

    with db_cursor() as c:
        c.execute(f"SELECT {camp_json} FROM {tabela} WHERE id = %s", (int(record_id),))
        fetched = c.fetchone()
        if not fetched:
            return False
        row = fetched if isinstance(fetched, dict) else dict(fetched)
        items = _parse_json_list(row.get(camp_json))
        if not items:
            return False

        modificat = False
        for item in items:
            den_item_norm = _extrage_denumire_comp(item).lower()
            if not den_item_norm:
                continue
            if den_item_norm == den_target or (den_target in den_item_norm or den_item_norm in den_target):
                if tabela == "reparatii_electronice":
                    item["Stare"] = stare_noua
                elif tabela == "reparatii":
                    item["Tip"] = stare_noua
                item["stare_comandata"] = stare_noua
                modificat = True

        if modificat:
            c.execute(
                f"UPDATE {tabela} SET {camp_json} = %s WHERE id = %s",
                (json.dumps(items, ensure_ascii=False), int(record_id)),
            )
    return modificat


@st.cache_data(ttl=120)
def _incarca_catalog_piese() -> tuple[
    dict[str, str],
    dict[str, int | None],
    dict[str, str],
    dict[str, str],
    dict[str, tuple[float, str]],
]:
    piese_db = PieseRepository.get_all() or []
    furnizor_map: dict[str, str] = {}
    piesa_id_by_name: dict[str, int | None] = {}
    stare_catalog_by_name: dict[str, str] = {}
    locatie_by_name: dict[str, str] = {}
    pret_valuta_by_name: dict[str, tuple[float, str]] = {}

    for p in piese_db:
        if not isinstance(p, dict):
            continue
        den = normalizeaza_text_compact(p.get("denumire") or p.get("nume"))
        if not den:
            continue
        cheie = den.lower()
        furnizor_map[cheie] = _extrage_furnizor_piesa(p)
        piesa_id_by_name[cheie] = _to_int_or_none(p.get("id"))
        stare_catalog_by_name[cheie] = _normalizeaza_stare_comanda_sigur(
            p.get("stare_comandata"), fallback="De comandat"
        )
        locatie_by_name[cheie] = normalizeaza_text_compact(p.get("locatie_stoc"))
        pret_valuta_by_name[cheie] = (
            _normalizeaza_pret(p.get("pret_achizitie"), 0.0),
            _normalizeaza_valuta(p.get("valuta_achizitie"), "RON"),
        )

    return furnizor_map, piesa_id_by_name, stare_catalog_by_name, locatie_by_name, pret_valuta_by_name


@st.cache_data(ttl=120)
def _incarca_date_comenzi_unificate() -> list[dict[str, Any]]:
    furnizor_map, piesa_id_by_name, stare_catalog_by_name, locatie_by_name, pret_valuta_by_name = (
        _incarca_catalog_piese()
    )
    randuri: list[dict[str, Any]] = []

    # 1. Necesar piese teren
    for np_row in (NecesarPieseRepository.get_all() or []):
        if not isinstance(np_row, dict):
            continue
        den_np = normalizeaza_text_compact(np_row.get("denumire_piesa"))
        if not den_np:
            continue
        cheie = den_np.lower()
        rec_id = _to_int_or_none(np_row.get("id"))
        furnizor_np = normalizeaza_text_compact(np_row.get("furnizor_piesa")) or furnizor_map.get(
            cheie, "Fără furnizor setat"
        )
        loc_np = normalizeaza_text_compact(np_row.get("locatie_piesa")) or locatie_by_name.get(cheie, "-") or "-"
        pret_cat, val_cat = pret_valuta_by_name.get(cheie, (0.0, "RON"))
        pret_np = _normalizeaza_pret(np_row.get("pret_estimat"), pret_cat)
        val_np = _normalizeaza_valuta(np_row.get("valuta"), val_cat)

        randuri.append({
            "_uid": f"necesar_piese:{rec_id}:{cheie}:{len(randuri)}",
            "_necesar_id": rec_id,
            "_piesa_id": _to_int_or_none(np_row.get("piesa_id")) or piesa_id_by_name.get(cheie),
            "_sursa_tbl": "necesar_piese",
            "_sursa_rec_id": rec_id,
            "Furnizor": furnizor_np,
            "Piesă": den_np,
            "Cantitate": _to_float(np_row.get("cantitate"), default=1.0),
            "Preț Estimat": pret_np,
            "Valută": val_np,
            "Locație": loc_np,
            "Status Comandă": _normalizeaza_stare_comanda_sigur(
                np_row.get("status_comanda"), fallback="De comandat"
            ),
            "Sursă": "Teren / Necesar",
            "Firmă": normalizeaza_text_compact(np_row.get("firma_client")) or "-",
            "Mașină": normalizeaza_text_compact(np_row.get("masina")) or "-",
            "Raport": f"NP #{rec_id}" if rec_id is not None else "NP #-",
        })

    # 2. Reparații utilaje
    for r in (ReparatiiRepository.get_all() or []):
        if not isinstance(r, dict):
            continue
        rec_id = _to_int_or_none(r.get("id"))
        items = _parse_json_list(r.get("piese_valide") or r.get("piese_json"))
        firma_txt = normalizeaza_text_compact(r.get("firma")) or "-"
        masina_txt = normalizeaza_text_compact(r.get("masina")) or "-"
        raport_txt = f"#{rec_id}" if rec_id is not None else "#-"

        for item in items:
            den_piesa = _extrage_denumire_comp(item)
            if not den_piesa:
                continue
            tip_piesa = normalizeaza_text_compact(item.get("Tip") or item.get("tip"))
            stare_item = normalizeaza_text_compact(
                item.get("stare_comandata") or item.get("Stare") or tip_piesa
            )
            if stare_item.lower() not in STARI_VALIDE_LOW and tip_piesa.lower() not in STARI_VALIDE_LOW:
                continue

            cheie = den_piesa.lower()
            stare_curenta = (
                _normalizeaza_stare_comanda_sigur(stare_item, fallback="De comandat")
                if stare_item
                else stare_catalog_by_name.get(cheie, "De comandat")
            )
            pret_cat, val_cat = pret_valuta_by_name.get(cheie, (0.0, "RON"))

            randuri.append({
                "_uid": f"reparatii:{rec_id}:{cheie}:{len(randuri)}",
                "_necesar_id": None,
                "_piesa_id": piesa_id_by_name.get(cheie),
                "_sursa_tbl": "reparatii",
                "_sursa_rec_id": rec_id,
                "Furnizor": furnizor_map.get(cheie, "Fără furnizor setat"),
                "Piesă": den_piesa,
                "Cantitate": _to_float(item.get("Cantitate") or item.get("cantitate"), default=1.0),
                "Preț Estimat": _normalizeaza_pret(item.get("Pret") or item.get("pret_achizitie"), pret_cat),
                "Valută": _normalizeaza_valuta(item.get("Moneda") or item.get("valuta_achizitie"), val_cat),
                "Locație": locatie_by_name.get(cheie, "-") or "-",
                "Status Comandă": stare_curenta,
                "Sursă": "Mașini",
                "Firmă": firma_txt,
                "Mașină": masina_txt,
                "Raport": raport_txt,
            })

    # 3. Reparații electronice
    try:
        with db_cursor() as c:
            c.execute(
                """
                SELECT id, firma_nume, masina_nume, piesa_subansamblu, componente_json
                FROM reparatii_electronice
                ORDER BY id DESC
                """
            )
            fetched = c.fetchall() or []
            fise_el = [row if isinstance(row, dict) else dict(row) for row in fetched]
    except Exception:
        fise_el = []

    for f_el in fise_el:
        rec_id = _to_int_or_none(f_el.get("id"))
        firma_txt = normalizeaza_text_compact(f_el.get("firma_nume")) or "-"
        masina_txt = normalizeaza_text_compact(f_el.get("masina_nume") or f_el.get("piesa_subansamblu")) or "-"
        raport_txt = f"EL #{rec_id}" if rec_id is not None else "EL #-"

        for comp in _parse_json_list(f_el.get("componente_json")):
            den_comp = _extrage_denumire_comp(comp)
            if not den_comp:
                continue
            stare_comp = normalizeaza_text_compact(comp.get("stare_comandata") or comp.get("Stare"))
            if stare_comp.lower() not in STARI_VALIDE_LOW:
                continue

            cheie = den_comp.lower()
            pret_cat, val_cat = pret_valuta_by_name.get(cheie, (0.0, "RON"))

            randuri.append({
                "_uid": f"reparatii_electronice:{rec_id}:{cheie}:{len(randuri)}",
                "_necesar_id": None,
                "_piesa_id": piesa_id_by_name.get(cheie),
                "_sursa_tbl": "reparatii_electronice",
                "_sursa_rec_id": rec_id,
                "Furnizor": furnizor_map.get(cheie, "Fără furnizor setat"),
                "Piesă": den_comp,
                "Cantitate": _to_float(comp.get("Cantitate") or comp.get("cantitate"), default=1.0),
                "Preț Estimat": pret_cat,
                "Valută": val_cat,
                "Locație": locatie_by_name.get(cheie, "-") or "-",
                "Status Comandă": _normalizeaza_stare_comanda_sigur(stare_comp, fallback="De comandat"),
                "Sursă": "Electronică",
                "Firmă": firma_txt,
                "Mașină": masina_txt,
                "Raport": raport_txt,
            })

    # 4. Trigger automat stoc pe minus sau sub stocul minim setat pe piesă
    for p_row in (PieseRepository.get_all() or []):
        if not isinstance(p_row, dict):
            continue
        stoc_val = float(p_row.get("stoc_curent") or 0.0)
        stoc_min_val = float(p_row.get("stoc_minim") or 0.0)
        sub_prag = (stoc_val < 0) or (stoc_min_val > 0 and stoc_val <= stoc_min_val)
        if not sub_prag:
            continue
        den_p = normalizeaza_text_compact(p_row.get("denumire"))
        if not den_p:
            continue
        cheie = den_p.lower()
        rec_id = _to_int_or_none(p_row.get("id"))
        cant_cmd = round(
            max(1.0, (abs(stoc_val) if stoc_val < 0 else 0.0) + max(0.0, stoc_min_val - max(0.0, stoc_val))),
            2,
        )
        motiv_stoc = (
            f"Stoc Pe Minus ({stoc_val:g})"
            if stoc_val < 0
            else f"Sub Stoc Minim ({stoc_val:g}/{stoc_min_val:g})"
        )
        randuri.append({
            "_uid": f"piese_trigger:{rec_id}:{cheie}:{len(randuri)}",
            "_necesar_id": None,
            "_piesa_id": rec_id,
            "_sursa_tbl": "reparatii",
            "_sursa_rec_id": None,
            "Furnizor": _extrage_furnizor_piesa(p_row),
            "Piesă": den_p,
            "Cantitate": cant_cmd,
            "Preț Estimat": _normalizeaza_pret(p_row.get("pret_achizitie"), 0.0),
            "Valută": _normalizeaza_valuta(p_row.get("valuta_achizitie"), "RON"),
            "Locație": normalizeaza_text_compact(p_row.get("locatie_stoc")) or "-",
            "Status Comandă": _normalizeaza_stare_comanda_sigur(
                p_row.get("stare_comandata"), fallback="De comandat"
            ),
            "Sursă": motiv_stoc,
            "Firmă": "-",
            "Mașină": normalizeaza_text_compact(p_row.get("masina_montaj")) or "General",
            "Raport": f"STOC #{rec_id}" if rec_id is not None else "STOC #-",
        })

    for idx, r in enumerate(randuri, start=1):
        r["_row_id"] = idx
    return randuri


def _goleste_cache_comenzi() -> None:
    _incarca_date_comenzi_unificate.clear()
    _incarca_catalog_piese.clear()
    for repo_cls in (PieseRepository, NecesarPieseRepository, ReparatiiRepository):
        get_all_fn = getattr(repo_cls, "get_all", None)
        clear_fn = getattr(get_all_fn, "clear", None)
        if callable(clear_fn):
            try:
                clear_fn()
            except Exception:
                pass


def _salveaza_stari_modificate(
    df_editor_init: pd.DataFrame,
    edited_df: pd.DataFrame,
    meta_map: dict[str, dict[str, Any]],
) -> tuple[int, list[str]]:
    df_final = edited_df.copy()
    if "Status Comandă" in df_final.columns:
        df_final["Status Comandă"] = df_final["Status Comandă"].astype(object)

    state_ed = st.session_state.get(EDITOR_KEY)
    if isinstance(state_ed, dict):
        for idx_key, changes in (state_ed.get("edited_rows") or {}).items():
            try:
                idx = int(idx_key)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(df_final) and isinstance(changes, dict):
                for col_name, new_val in changes.items():
                    if col_name in df_final.columns:
                        df_final.at[idx, col_name] = (
                            _normalizeaza_stare_comanda_sigur(new_val)
                            if col_name == "Status Comandă"
                            else new_val
                        )

    orig_map = {
        normalizeaza_text_compact(r.get("_uid")): _normalizeaza_stare_comanda_sigur(r.get("Status Comandă"))
        for _, r in df_editor_init.iterrows()
    }

    nr_mod = 0
    erori: list[str] = []

    for _, row in df_final.iterrows():
        uid = normalizeaza_text_compact(row.get("_uid"))
        if not uid:
            continue
        stare_noua = _normalizeaza_stare_comanda_sigur(row.get("Status Comandă"))
        stare_veche = _normalizeaza_stare_comanda_sigur(orig_map.get(uid))
        if stare_veche == stare_noua:
            continue

        meta = meta_map.get(uid) or {}
        sursa_tbl = normalizeaza_text_compact(meta.get("_sursa_tbl"))
        necesar_id = _to_int_or_none(meta.get("_necesar_id"))
        piesa_id = _to_int_or_none(meta.get("_piesa_id"))
        sursa_rec_id = _to_int_or_none(meta.get("_sursa_rec_id"))
        den_piesa = normalizeaza_text_compact(row.get("Piesă"))

        salvat = False
        try:
            if sursa_tbl == "necesar_piese":
                if necesar_id is not None:
                    NecesarPieseRepository.update_status_comanda(necesar_id, stare_noua)
                    salvat = True
                else:
                    erori.append(f"Necesar fără ID valid pentru '{den_piesa}'.")
            elif sursa_tbl in ("reparatii", "reparatii_electronice"):
                if sursa_rec_id is not None and _actualizeaza_stare_in_raport_json(
                    sursa_tbl, sursa_rec_id, den_piesa, stare_noua
                ):
                    salvat = True
                if piesa_id is not None:
                    PieseRepository.update_stare_comandata(piesa_id, stare_noua)
                    salvat = True
                if not salvat:
                    erori.append(f"Nu s-a putut actualiza poziția '{den_piesa}' în {sursa_tbl}.")
            else:
                erori.append(f"Sursă necunoscută '{sursa_tbl}' pentru '{den_piesa}'.")
        except Exception as e:
            erori.append(f"{sursa_tbl or 'înregistrare'} ({den_piesa}): {e}")

        if salvat:
            nr_mod += 1

    return nr_mod, erori


def render_comenzi() -> None:
    col_t, col_r = st.columns([5, 1])
    with col_t:
        st.subheader("📦 Comenzi — Către Furnizori & De la Clienți")
    with col_r:
        if st.button("🔄 Actualizează", use_container_width=True, key="btn_comenzi_refresh"):
            _goleste_cache_comenzi()
            if EDITOR_KEY in st.session_state:
                del st.session_state[EDITOR_KEY]

    randuri = _incarca_date_comenzi_unificate()
    if not randuri:
        st.info("Nu există piese înregistrate pentru comenzi către furnizori sau solicitări de la clienți.")
        return

    df = pd.DataFrame(randuri)

    c1, c2, c3, c4 = st.columns([1.2, 1.4, 1.4, 1.5])
    with c1:
        filtru_sursa = st.selectbox(
            "Sursă",
            options=["Toate", "Teren / Necesar", "Mașini", "Electronică"],
            key="comenzi_filtru_sursa",
        )
    with c2:
        opt_furn = ["Toți furnizorii"] + sorted(df["Furnizor"].dropna().unique().tolist())
        filtru_furn = st.selectbox("Furnizor", options=opt_furn, key="comenzi_filtru_furn")
    with c3:
        filtru_stare = st.selectbox(
            "Status Comandă",
            options=["Toate stările"] + OPTIUNI_STARE_COMANDA,
            key="comenzi_filtru_stare",
        )
    with c4:
        cautare_txt = normalizeaza_text_compact(
            st.text_input(
                "Caută piesă / client / mașină / locație",
                placeholder="ex: rulment, firmă, raft...",
                key="comenzi_cautare_txt",
            )
        ).lower()

    mask = pd.Series(True, index=df.index)
    if filtru_sursa != "Toate":
        mask &= df["Sursă"] == filtru_sursa
    if filtru_furn != "Toți furnizorii":
        mask &= df["Furnizor"] == filtru_furn
    if filtru_stare != "Toate stările":
        mask &= df["Status Comandă"] == filtru_stare
    if cautare_txt:
        mask &= (
            df["Piesă"].str.lower().str.contains(cautare_txt, case=False, regex=False, na=False)
            | df["Firmă"].str.lower().str.contains(cautare_txt, case=False, regex=False, na=False)
            | df["Mașină"].str.lower().str.contains(cautare_txt, case=False, regex=False, na=False)
            | df["Furnizor"].str.lower().str.contains(cautare_txt, case=False, regex=False, na=False)
            | df["Locație"].str.lower().str.contains(cautare_txt, case=False, regex=False, na=False)
        )

    df_f = df[mask]
    if df_f.empty:
        st.info("Nu există înregistrări care să corespundă filtrelor curente.")
        return

    tab_furnizori, tab_clienti = st.tabs([
        "🏭 Către Furnizori (Centralizator Cantități)",
        "🏢 De la Clienți (Cereri & Status Comandă)",
    ])

    with tab_furnizori:
        st.markdown("##### 📊 Centralizator Cantități Către Furnizori")
        df_sum = (
            df_f.groupby(["Status Comandă", "Furnizor", "Piesă", "Valută", "Locație"], as_index=False)["Cantitate"]
            .sum()
            .sort_values(["Status Comandă", "Furnizor", "Piesă"])
        )

        m1, m2, m3 = st.columns(3)
        m1.metric("Repere unice centralizate", len(df_sum))
        m2.metric("Cantitate totală cumulată", f"{df_sum['Cantitate'].sum():.2f}")
        m3.metric("Furnizori vizați", df_sum["Furnizor"].nunique())

        st.dataframe(
            df_sum,
            hide_index=True,
            use_container_width=True,
            column_config={
                "Status Comandă": st.column_config.TextColumn("Status Comandă", width="medium"),
                "Furnizor": st.column_config.TextColumn("Furnizor", width="medium"),
                "Piesă": st.column_config.TextColumn("Piesă", width="large"),
                "Cantitate": st.column_config.NumberColumn("Cantitate Totală", format="%.2f", width="small"),
                "Valută": st.column_config.TextColumn("Valută", width="small"),
                "Locație": st.column_config.TextColumn("Locație", width="medium"),
            },
        )

    with tab_clienti:
        st.markdown("##### 📋 Cereri / Necesar Piese De la Clienți")
        firme_disp = ["Toate firmele"] + sorted(
            [f for f in df_f["Firmă"].dropna().unique().tolist() if f and f != "-"]
        )
        sel_firma_cmd = st.selectbox(
            "Filtrează după client (firmă)",
            options=firme_disp,
            key="comenzi_clienti_sel_firma",
        )

        df_cli = df_f[df_f["Firmă"] == sel_firma_cmd] if sel_firma_cmd != "Toate firmele" else df_f
        if df_cli.empty:
            st.info("Nu există piese pentru clientul selectat.")
            return

        cols_afis = [
            "_uid",
            "Firmă",
            "Mașină",
            "Piesă",
            "Cantitate",
            "Preț Estimat",
            "Valută",
            "Locație",
            "Status Comandă",
            "Furnizor",
            "Sursă",
            "Raport",
        ]
        df_editor_init = df_cli[cols_afis].reset_index(drop=True)

        edited_df = st.data_editor(
            df_editor_init,
            key=EDITOR_KEY,
            hide_index=True,
            num_rows="fixed",
            use_container_width=True,
            disabled=[
                "_uid", "Firmă", "Mașină", "Piesă", "Cantitate",
                "Preț Estimat", "Valută", "Locație", "Furnizor", "Sursă", "Raport",
            ],
            column_config={
                "_uid": None,
                "Firmă": st.column_config.TextColumn("Firmă", width="medium"),
                "Mașină": st.column_config.TextColumn("Mașină", width="medium"),
                "Piesă": st.column_config.TextColumn("Piesă", width="large"),
                "Cantitate": st.column_config.NumberColumn("Cantitate", format="%.2f", width="small"),
                "Preț Estimat": st.column_config.NumberColumn("Preț Estimat", format="%.2f", width="small"),
                "Valută": st.column_config.TextColumn("Valută", width="small"),
                "Locație": st.column_config.TextColumn("Locație", width="medium"),
                "Status Comandă": st.column_config.SelectboxColumn(
                    "Status Comandă",
                    options=OPTIUNI_STARE_COMANDA,
                    required=True,
                    width="medium",
                ),
                "Furnizor": st.column_config.TextColumn("Furnizor", width="medium"),
                "Sursă": st.column_config.TextColumn("Sursă", width="small"),
                "Raport": st.column_config.TextColumn("Raport", width="small"),
            },
        )

        if st.button("💾 Actualizează Stările Comenzilor", type="primary", key="btn_comenzi_save_stari"):
            meta_map: dict[str, dict[str, Any]] = {}
            for _, r in df_cli.iterrows():
                uid = normalizeaza_text_compact(r.get("_uid"))
                if uid and uid not in meta_map:
                    meta_map[uid] = {
                        "_necesar_id": r.get("_necesar_id"),
                        "_piesa_id": r.get("_piesa_id"),
                        "_sursa_tbl": r.get("_sursa_tbl"),
                        "_sursa_rec_id": r.get("_sursa_rec_id"),
                    }

            nr_mod, erori = _salveaza_stari_modificate(df_editor_init, edited_df, meta_map)

            if EDITOR_KEY in st.session_state:
                del st.session_state[EDITOR_KEY]

            if nr_mod > 0:
                _goleste_cache_comenzi()

            if erori:
                st.error("⚠️ Erori la salvare:\n" + "\n".join(erori))
            elif nr_mod == 0:
                st.info("ℹ️ Nu există modificări nesalvate.")
            else:
                st.success(f"✅ Au fost actualizate **{nr_mod}** poziții.")