# ------------------------------------------------
# --- pages/piese.py ----------------------------
# ------------------------------------------------

import json
import pandas as pd
import streamlit as st

from repositories.masini_repository import MasiniRepository
from repositories.necesar_piese_repository import NecesarPieseRepository
from repositories.piese_repository import (
    OPTIUNI_STARE_COMANDA,
    VALUTE_PERMISE,
    PieseRepository,
    _normalizeaza_pret,
    _normalizeaza_stare_comanda,
    _normalizeaza_stoc,
    _normalizeaza_valuta,
    normalizeaza_cheie_piesa,
    normalizeaza_text_compact,
)
from repositories.reparatii_electronice_repository import ReparatiiElectroniceRepository
from repositories.reparatii_repository import ReparatiiRepository

COLOANE_MAPATE = {
    "denumire": "Denumire",
    "cod_producator": "Cod Producător",
    "cod_comercial": "Cod Comercial",
    "masina_montaj": "Mașină Montaj",
    "subansamblu": "Subansamblu",
    "parametri": "Proprietăți",
    "stoc_curent": "Stoc Curent",
    "stoc_minim": "Stoc Minim",
    "pret_achizitie": "Preț Achiziție",
    "valuta_achizitie": "Valută",
    "termen_livrare": "Termen Livrare (zile)",
    "stare_comandata": "Stare Comandată",
    "furnizor": "Furnizor",
    "locatie_stoc": "Locație Stoc",
    "cod_bare": "Cod de Bare",
    "link_furnizor": "Link Furnizor",
}

COLOANE_PRETINSE_FARA_ACCES = {
    "pret_achizitie",
    "Preț Achiziție",
    "valuta_achizitie",
    "Valută",
    "furnizor",
    "Furnizor",
    "link_furnizor",
    "Link Furnizor",
}


def _are_acces_preturi_si_furnizori() -> bool:
    rol = str(st.session_state.get("user_role") or st.session_state.get("rol") or "").strip().lower()
    if rol in ("tehnician", "operator", "vizitator", "guest"):
        return False
    return True


def _curata_cache_piese():
    for repo in (PieseRepository, NecesarPieseRepository, ReparatiiRepository, ReparatiiElectroniceRepository):
        try:
            repo.get_all.clear()
        except Exception:
            pass


def _extrage_lista_dict_din_camp(val_raw) -> list[dict]:
    if not val_raw:
        return []
    if isinstance(val_raw, str):
        txt = val_raw.strip()
        if not txt:
            return []
        try:
            parsed = json.loads(txt)
        except Exception:
            return []
    else:
        parsed = val_raw

    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    return []


def _sincronizeaza_din_toate_sectiunile() -> dict[str, int]:
    """Importă și deduplică piesele din Rapoarte Service, Reparații Electronice și Necesar Teren prin batch upsert."""
    piese_existente = PieseRepository.get_all() or []
    chei_existente = {
        normalizeaza_cheie_piesa(
            p.get("denumire"),
            p.get("cod_producator") or p.get("cod_comercial") or "",
            p.get("masina_montaj") or "General",
        )
        for p in piese_existente
        if normalizeaza_text_compact(p.get("denumire"))
    }

    batch_service: list[dict] = []
    batch_el: list[dict] = []
    batch_teren: list[dict] = []

    def _colecteaza(
        bucket: list[dict],
        den,
        cod="",
        masina="General",
        subansamblu="",
        parametri="",
        pret=0.0,
        valuta="RON",
        furnizor="",
        locatie="",
        stare_raw=None,
    ):
        den_clean = normalizeaza_text_compact(den)
        if not den_clean:
            return
        cod_clean = normalizeaza_text_compact(cod)
        mas_clean = normalizeaza_text_compact(masina) or "General"
        cheie = normalizeaza_cheie_piesa(den_clean, cod_clean, mas_clean)
        if cheie in chei_existente:
            return

        chei_existente.add(cheie)
        bucket.append({
            "denumire": den_clean,
            "cod_producator": cod_clean,
            "cod_comercial": cod_clean,
            "masina_montaj": mas_clean,
            "subansamblu": normalizeaza_text_compact(subansamblu),
            "parametri": normalizeaza_text_compact(parametri),
            "stoc_curent": 0.0,
            "stoc_minim": 0.0,
            "pret_achizitie": _normalizeaza_pret(pret, 0.0),
            "valuta_achizitie": _normalizeaza_valuta(valuta, "RON"),
            "furnizor": normalizeaza_text_compact(furnizor),
            "locatie_stoc": normalizeaza_text_compact(locatie),
            "cod_bare": "",
            "termen_livrare": "1",
            "stare_comandata": _normalizeaza_stare_comanda(stare_raw or "De căutat"),
        })

    # 1. Rapoarte Service
    campuri_lista_service = (
        "piese_json",
        "piese_schimbate_json",
        "piese_necesare_json",
        "componente_json",
        "piese",
        "piese_schimbate",
        "piese_necesare",
    )
    for rep in (ReparatiiRepository.get_all() or []):
        if not isinstance(rep, dict):
            continue
        masina_srv = normalizeaza_text_compact(
            rep.get("masina_nume") or rep.get("masina") or rep.get("utilaj") or rep.get("echipament")
        ) or "General"
        subansamblu_srv = normalizeaza_text_compact(rep.get("subansamblu") or rep.get("piesa_subansamblu"))

        gasit_in_lista = False
        for camp in campuri_lista_service:
            lista_items = _extrage_lista_dict_din_camp(rep.get(camp))
            if not lista_items:
                continue
            gasit_in_lista = True
            for item in lista_items:
                _colecteaza(
                    batch_service,
                    den=(
                        item.get("denumire")
                        or item.get("denumire_piesa")
                        or item.get("Denumire")
                        or item.get("piesa")
                        or item.get("Piesa")
                        or item.get("Componenta / Cod / Parametri")
                        or item.get("Componenta")
                        or ""
                    ),
                    cod=item.get("cod_producator") or item.get("cod") or item.get("Cod") or item.get("cod_comercial") or "",
                    masina=masina_srv,
                    subansamblu=subansamblu_srv,
                    parametri=item.get("parametri") or item.get("Parametri") or item.get("Proprietati") or item.get("observatii") or "",
                    pret=item.get("pret_achizitie") or item.get("pret") or 0.0,
                    valuta=item.get("valuta_achizitie") or item.get("valuta") or "RON",
                    furnizor=item.get("furnizor") or "",
                    locatie=item.get("locatie_stoc") or item.get("locatie") or "",
                    stare_raw=item.get("stare_comandata") or item.get("status_comanda") or item.get("Stare"),
                )

        if not gasit_in_lista:
            for camp_txt in ("piese_schimbate", "piese_necesare", "denumire_piesa"):
                val_txt = rep.get(camp_txt)
                if isinstance(val_txt, str) and val_txt.strip() and not val_txt.strip().startswith(("[", "{")):
                    cod_rep = normalizeaza_text_compact(rep.get("cod_producator") or rep.get("cod_piesa"))
                    parti = [x.strip() for x in val_txt.replace(";", "\n").splitlines() if x.strip()]
                    for p_txt in parti:
                        _colecteaza(
                            batch_service,
                            den=p_txt,
                            cod=(cod_rep if len(parti) == 1 else ""),
                            masina=masina_srv,
                            subansamblu=subansamblu_srv,
                        )

    # 2. Reparații Electronice
    for f in (ReparatiiElectroniceRepository.get_all() or []):
        if not isinstance(f, dict):
            continue
        subansamblu_el = normalizeaza_text_compact(f.get("piesa_subansamblu"))
        masina_el = normalizeaza_text_compact(f.get("masina_nume")) or "General"
        for comp in _extrage_lista_dict_din_camp(f.get("componente_json")):
            _colecteaza(
                batch_el,
                den=comp.get("Componenta / Cod / Parametri") or comp.get("Componenta") or comp.get("denumire") or "",
                cod=comp.get("Cod") or comp.get("cod_producator") or "",
                masina=masina_el,
                subansamblu=subansamblu_el,
                parametri=comp.get("Parametri") or comp.get("Proprietati") or comp.get("Observatii") or "",
                stare_raw=comp.get("Stare") or comp.get("stare_comandata"),
            )

    # 3. Necesar Teren
    for nr in (NecesarPieseRepository.get_all(include_ofertate=True) or []):
        if not isinstance(nr, dict):
            continue
        client = normalizeaza_text_compact(nr.get("firma_client"))
        prio = normalizeaza_text_compact(nr.get("prioritate_piesa"))
        obs = normalizeaza_text_compact(nr.get("observatii"))
        meta_txt = " | ".join(
            x for x in (f"Client: {client}" if client else "", f"Prioritate: {prio}" if prio else "", obs) if x
        )
        _colecteaza(
            batch_teren,
            den=nr.get("denumire_piesa") or nr.get("denumire") or "",
            cod=nr.get("cod_producator") or "",
            masina=nr.get("masina") or "General",
            parametri=meta_txt,
            pret=nr.get("pret_estimat") or 0.0,
            valuta=nr.get("valuta") or "RON",
            furnizor=nr.get("furnizor_piesa") or "",
            locatie=nr.get("locatie_piesa") or "",
            stare_raw=nr.get("status_comanda") or nr.get("stare_comandata"),
        )

    adaugate_service = PieseRepository.upsert_batch(batch_service)
    adaugate_el = PieseRepository.upsert_batch(batch_el)
    adaugate_teren = PieseRepository.upsert_batch(batch_teren)

    if adaugate_service or adaugate_el or adaugate_teren:
        _curata_cache_piese()

    return {
        "service": adaugate_service,
        "electronica": adaugate_el,
        "teren": adaugate_teren,
    }


def _construieste_df_catalog(piese_filtrate: list[dict]) -> tuple[pd.DataFrame, dict[str, str]]:
    toate_coloane_db: list[str] = []
    for row in piese_filtrate:
        for k in row.keys():
            if k not in toate_coloane_db:
                toate_coloane_db.append(k)

    ordonate_db: list[str] = []
    if "id" in toate_coloane_db:
        ordonate_db.append("id")
    for k in COLOANE_MAPATE.keys():
        if k in toate_coloane_db and k not in ordonate_db:
            ordonate_db.append(k)
    for k in toate_coloane_db:
        if k not in ordonate_db:
            ordonate_db.append(k)

    ui_to_db: dict[str, str] = {}
    col_ui_list: list[str] = []
    for col_db in ordonate_db:
        col_ui = "id" if col_db == "id" else COLOANE_MAPATE.get(col_db, col_db)
        if col_ui in ui_to_db:
            col_ui = f"{col_ui} ({col_db})"
        ui_to_db[col_ui] = col_db
        col_ui_list.append(col_ui)

    randuri_ui: list[dict] = []
    for r in piese_filtrate:
        item: dict = {}
        for col_ui, col_db in ui_to_db.items():
            val = r.get(col_db)
            if col_db == "id" and val is not None:
                try:
                    item[col_ui] = int(val)
                except (TypeError, ValueError):
                    item[col_ui] = val
            elif col_db in ("stoc_curent", "stoc_minim"):
                item[col_ui] = _normalizeaza_stoc(val, 0.0)
            elif col_db == "pret_achizitie":
                item[col_ui] = _normalizeaza_pret(val, 0.0)
            elif col_db == "valuta_achizitie":
                item[col_ui] = _normalizeaza_valuta(val, "RON")
            elif col_db == "masina_montaj":
                item[col_ui] = normalizeaza_text_compact(val) or "General"
            elif col_db == "termen_livrare":
                item[col_ui] = normalizeaza_text_compact(val) or "1"
            elif col_db == "stare_comandata":
                item[col_ui] = _normalizeaza_stare_comanda(val)
            else:
                item[col_ui] = normalizeaza_text_compact(val)
        item["Șterge"] = False
        randuri_ui.append(item)

    df_init = pd.DataFrame(randuri_ui, columns=col_ui_list + ["Șterge"])
    return df_init, ui_to_db


def _configurare_coloane_editor(col_ui_list: list[str], ui_to_db: dict[str, str]) -> dict:
    cfg: dict = {
        "id": st.column_config.NumberColumn("ID", disabled=True, width="small"),
        "Șterge": st.column_config.CheckboxColumn("🗑️ Șterge", default=False, width="small"),
    }
    for col_ui in col_ui_list:
        if col_ui == "id":
            continue
        col_db = ui_to_db[col_ui]
        if col_db == "denumire":
            cfg[col_ui] = st.column_config.TextColumn("Denumire *", width="large", required=True)
        elif col_db == "parametri":
            cfg[col_ui] = st.column_config.TextColumn("Proprietăți / Parametri", width="large")
        elif col_db == "stoc_curent":
            cfg[col_ui] = st.column_config.NumberColumn("Stoc Curent", format="%.2f", width="small")
        elif col_db == "stoc_minim":
            cfg[col_ui] = st.column_config.NumberColumn("Stoc Minim", format="%.2f", width="small")
        elif col_db == "pret_achizitie":
            cfg[col_ui] = st.column_config.NumberColumn("Preț Achiziție", min_value=0.0, format="%.2f", width="small")
        elif col_db == "valuta_achizitie":
            cfg[col_ui] = st.column_config.SelectboxColumn("Valută", options=list(VALUTE_PERMISE), width="small")
        elif col_db == "stare_comandata":
            cfg[col_ui] = st.column_config.SelectboxColumn("Stare Comandată", options=OPTIUNI_STARE_COMANDA, width="medium")
        elif col_db == "termen_livrare":
            cfg[col_ui] = st.column_config.TextColumn("Termen (zile)", width="small")
        else:
            cfg[col_ui] = st.column_config.TextColumn(col_ui, width="medium")
    return cfg


@st.fragment
def render_catalog_general_piese(acces_permis: bool):
    st.subheader("📦 Catalog General Piese (Adăugare, Editare & Ștergere)")
    st.caption(
        "Poți **edita** sau **goli** orice celulă, **adăuga** rânduri noi la finalul tabelului sau **șterge** repere "
        "(prin bifa `🗑️ Șterge`), apoi apeși **Salvează Modificările**."
    )

    st.session_state.setdefault("piese_editor_rev", 0)

    c_sync, c_rem = st.columns([1.8, 3.2], vertical_alignment="center")
    with c_sync:
        if st.button("🔄 Actualizează / Importă Piese", key="btn_sync_toate_sectiunile", use_container_width=True):
            rez = _sincronizeaza_din_toate_sectiunile()
            total_imp = rez["service"] + rez["electronica"] + rez["teren"]
            if total_imp == 0:
                st.info("ℹ️ Nu au fost găsite repere noi.")
            else:
                st.success(
                    f"✅ Importate **{total_imp}** repere noi: "
                    f"**{rez['service']}** service, **{rez['electronica']}** electronică, **{rez['teren']}** teren."
                )
            st.session_state["piese_editor_rev"] += 1
            st.rerun()

    with c_rem:
        if st.session_state.get("piese_auto_sync_done", False):
            st.info(
                "💡 Sincronizarea automată a rulat la prima deschidere din sesiune. "
                "Apasă **«🔄 Actualizează / Importă Piese»** pentru actualizări noi."
            )

    piese_all = PieseRepository.get_all() or []
    if not piese_all:
        st.info("Nu există piese în catalog.")
        return

    df_raw = pd.DataFrame(piese_all)

    f1, f2, f3 = st.columns([2.2, 1.5, 1.5])
    with f1:
        q_cautare = st.text_input(
            "Caută în toate coloanele",
            placeholder="ex: releu, 24V, encoder, locație...",
            key="piese_cat_search",
        ).strip().lower()
    with f2:
        opt_mas = ["Toate mașinile"] + sorted({
            normalizeaza_text_compact(p.get("masina_montaj")) or "General"
            for p in piese_all
        })
        sel_mas = st.selectbox("Mașină montaj", options=opt_mas, key="piese_cat_masina")
    with f3:
        opt_stari = ["Toate stările"] + OPTIUNI_STARE_COMANDA
        sel_stare = st.selectbox("Stare comandă", options=opt_stari, key="piese_cat_stare")

    df_f = df_raw.copy()
    if sel_mas != "Toate mașinile" and "masina_montaj" in df_f.columns:
        df_f = df_f[df_f["masina_montaj"].apply(lambda x: normalizeaza_text_compact(x) or "General") == sel_mas]
    if sel_stare != "Toate stările" and "stare_comandata" in df_f.columns:
        df_f = df_f[df_f["stare_comandata"].apply(_normalizeaza_stare_comanda) == sel_stare]
    if q_cautare:
        mask = pd.Series(False, index=df_f.index)
        for col in df_f.columns:
            mask = mask | df_f[col].apply(normalizeaza_text_compact).str.lower().str.contains(q_cautare, na=False)
        df_f = df_f[mask]

    piese_filtrate = df_f.to_dict(orient="records")
    if not piese_filtrate:
        st.info("Nicio piesă nu corespunde filtrelor.")
        return

    df_init, ui_to_db = _construieste_df_catalog(piese_filtrate)
    col_ui_list = [c for c in df_init.columns if c != "Șterge"]

    disabled_cols = ["id"]
    if not acces_permis:
        for col_ui in col_ui_list:
            if col_ui in COLOANE_PRETINSE_FARA_ACCES or ui_to_db.get(col_ui) in COLOANE_PRETINSE_FARA_ACCES:
                disabled_cols.append(col_ui)

    rev = st.session_state.get("piese_editor_rev", 0)
    editor_key = f"editor_piese_general_{sel_mas}_{sel_stare}_{rev}"

    st.data_editor(
        df_init,
        key=editor_key,
        hide_index=True,
        num_rows="dynamic",
        use_container_width=True,
        disabled=disabled_cols,
        column_config=_configurare_coloane_editor(col_ui_list, ui_to_db),
    )

    if st.button("💾 Salvează Modificările în Catalogul de Piese", type="primary", key="btn_save_piese_general"):
        state_ed = st.session_state.get(editor_key) if isinstance(st.session_state.get(editor_key), dict) else {}

        df_lucru = df_init.copy()
        for idx_str, changes in (state_ed.get("edited_rows") or {}).items():
            try:
                idx = int(idx_str)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(df_lucru) and isinstance(changes, dict):
                for col_name, new_val in changes.items():
                    if col_name in df_lucru.columns:
                        df_lucru.at[idx, col_name] = "" if new_val is None else new_val

        deleted_indices = {
            int(i) for i in (state_ed.get("deleted_rows") or []) if str(i).isdigit()
        }

        nr_mod = 0
        nr_del = 0
        nr_add = 0
        erori_validare = 0

        for idx, orig_row in df_init.iterrows():
            pid = int(orig_row["id"])
            row_curent = df_lucru.loc[idx]

            if idx in deleted_indices or bool(row_curent.get("Șterge", False)):
                PieseRepository.delete(pid)
                nr_del += 1
                continue

            payload_upd: dict = {}
            schimbat = False

            for col_ui in col_ui_list:
                col_db = ui_to_db[col_ui]
                if col_db == "id":
                    continue
                if not acces_permis and col_db in COLOANE_PRETINSE_FARA_ACCES:
                    payload_upd[col_db] = (
                        _normalizeaza_pret(orig_row.get(col_ui), 0.0)
                        if col_db == "pret_achizitie"
                        else normalizeaza_text_compact(orig_row.get(col_ui))
                    )
                    continue

                if col_db in ("stoc_curent", "stoc_minim"):
                    val_noua = _normalizeaza_stoc(row_curent.get(col_ui), 0.0)
                    val_veche = _normalizeaza_stoc(orig_row.get(col_ui), 0.0)
                    payload_upd[col_db] = val_noua
                    if abs(val_noua - val_veche) > 1e-6:
                        schimbat = True
                elif col_db == "pret_achizitie":
                    val_noua = _normalizeaza_pret(row_curent.get(col_ui), 0.0)
                    val_veche = _normalizeaza_pret(orig_row.get(col_ui), 0.0)
                    payload_upd[col_db] = val_noua
                    if abs(val_noua - val_veche) > 1e-6:
                        schimbat = True
                elif col_db == "valuta_achizitie":
                    val_noua = _normalizeaza_valuta(row_curent.get(col_ui), "RON")
                    val_veche = _normalizeaza_valuta(orig_row.get(col_ui), "RON")
                    payload_upd[col_db] = val_noua
                    if val_noua != val_veche:
                        schimbat = True
                elif col_db == "stare_comandata":
                    val_noua = _normalizeaza_stare_comanda(row_curent.get(col_ui))
                    val_veche = _normalizeaza_stare_comanda(orig_row.get(col_ui))
                    payload_upd[col_db] = val_noua
                    if val_noua != val_veche:
                        schimbat = True
                else:
                    val_noua = normalizeaza_text_compact(row_curent.get(col_ui))
                    val_veche = normalizeaza_text_compact(orig_row.get(col_ui))
                    if col_db in ("masina_montaj", "termen_livrare") and not val_noua:
                        val_noua = "General" if col_db == "masina_montaj" else "1"
                    payload_upd[col_db] = val_noua
                    if val_noua != val_veche:
                        schimbat = True

            if not payload_upd.get("denumire"):
                erori_validare += 1
                st.warning(f"⚠️ Reperul ID {pid} nu poate avea «Denumire» goală.")
                continue

            if schimbat:
                PieseRepository.update(pid, payload_upd)
                nr_mod += 1

        for new_row in (state_ed.get("added_rows") or []):
            if not isinstance(new_row, dict) or bool(new_row.get("Șterge", False)):
                continue
            payload_nou: dict = {}
            for col_ui in col_ui_list:
                col_db = ui_to_db[col_ui]
                if col_db == "id":
                    continue
                if col_db in ("stoc_curent", "stoc_minim"):
                    payload_nou[col_db] = _normalizeaza_stoc(new_row.get(col_ui), 0.0)
                elif col_db == "pret_achizitie":
                    payload_nou[col_db] = _normalizeaza_pret(new_row.get(col_ui), 0.0) if acces_permis else 0.0
                elif col_db == "valuta_achizitie":
                    payload_nou[col_db] = _normalizeaza_valuta(new_row.get(col_ui), "RON") if acces_permis else "RON"
                elif col_db == "stare_comandata":
                    payload_nou[col_db] = _normalizeaza_stare_comanda(new_row.get(col_ui))
                else:
                    txt_n = normalizeaza_text_compact(new_row.get(col_ui))
                    if col_db == "masina_montaj" and not txt_n:
                        txt_n = "General"
                    elif col_db == "termen_livrare" and not txt_n:
                        txt_n = "1"
                    payload_nou[col_db] = txt_n

            if not payload_nou.get("denumire"):
                if any(v not in ("", 0.0, "General", "RON", "1", "De căutat") for v in payload_nou.values()):
                    erori_validare += 1
                    st.warning("⚠️ Un rând nou adăugat nu are «Denumire» și nu a fost salvat.")
                continue

            PieseRepository.insert(payload_nou)
            nr_add += 1

        _curata_cache_piese()
        st.session_state["piese_editor_rev"] = rev + 1

        if nr_mod == 0 and nr_del == 0 and nr_add == 0:
            if erori_validare == 0:
                st.info("ℹ️ Nu există modificări nesalvate.")
        else:
            st.success(f"✅ Salvat: **{nr_add}** adăugate, **{nr_mod}** actualizate, **{nr_del}** șterse.")
            st.rerun()


@st.fragment
def render_adaugare_piesa_noua(masini_all: list[dict], acces_permis: bool):
    st.subheader("➕ Adaugă Piesă Nouă în Catalog")
    opt_masini = ["General"] + sorted({
        normalizeaza_text_compact(m.get("denumire"))
        for m in (masini_all or [])
        if normalizeaza_text_compact(m.get("denumire"))
    })

    with st.form("form_adauga_piesa_catalog_unic", clear_on_submit=True):
        c1, c2, c3 = st.columns([2.0, 1.3, 1.3])
        with c1:
            den = st.text_input("Denumire piesă *")
        with c2:
            cod_p = st.text_input("Cod producător")
        with c3:
            cod_c = st.text_input("Cod comercial")

        c4, c5, c6 = st.columns([1.5, 1.5, 2.0])
        with c4:
            mas = st.selectbox("Mașină montaj", options=opt_masini)
        with c5:
            sub = st.text_input("Subansamblu")
        with c6:
            prop = st.text_input("Proprietăți / parametri")

        s_col1, s_col2, s_col3, s_col4 = st.columns([1.1, 1.1, 1.4, 1.4])
        with s_col1:
            stoc_init = st.number_input("Stoc inițial", value=0.0, step=1.0, format="%.2f")
        with s_col2:
            stoc_min = st.number_input("Stoc minim (prag alertă)", min_value=0.0, value=0.0, step=1.0, format="%.2f")
        with s_col3:
            locatie_txt = st.text_input("Locație stoc / raft / depozit")
        with s_col4:
            cod_bare_txt = st.text_input("Cod de bare")

        c7, c8, c9, c10 = st.columns([1.1, 0.9, 1.1, 1.5])
        with c7:
            pret = st.number_input("Preț achiziție", min_value=0.0, value=0.0, step=1.0, format="%.2f", disabled=not acces_permis)
        with c8:
            valuta = st.selectbox("Valută", options=list(VALUTE_PERMISE), disabled=not acces_permis)
        with c9:
            termen = st.text_input("Termen livrare (zile)", value="1")
        with c10:
            stare_cmd = st.selectbox("Stare comandă", options=OPTIUNI_STARE_COMANDA, index=0)

        f_col1, f_col2 = st.columns(2)
        with f_col1:
            furnizor_txt = st.text_input("Furnizor", disabled=not acces_permis)
        with f_col2:
            link_furn = st.text_input(
                "Link furnizor (URL produs)",
                disabled=not acces_permis,
            )
        salveaza = st.form_submit_button("💾 Salvează în Catalog", type="primary")

    if salveaza:
        den_clean = normalizeaza_text_compact(den)
        if not den_clean:
            st.error("⚠️ Denumirea piesei este obligatorie.")
            return
        try:
            PieseRepository.insert({
                "denumire": den_clean,
                "cod_producator": normalizeaza_text_compact(cod_p),
                "cod_comercial": normalizeaza_text_compact(cod_c),
                "masina_montaj": mas,
                "subansamblu": normalizeaza_text_compact(sub),
                "parametri": normalizeaza_text_compact(prop),
                "stoc_curent": _normalizeaza_stoc(stoc_init, 0.0),
                "stoc_minim": _normalizeaza_stoc(stoc_min, 0.0),
                "pret_achizitie": _normalizeaza_pret(pret, 0.0) if acces_permis else 0.0,
                "valuta_achizitie": _normalizeaza_valuta(valuta, "RON") if acces_permis else "RON",
                "furnizor": normalizeaza_text_compact(furnizor_txt) if acces_permis else "",
                "locatie_stoc": normalizeaza_text_compact(locatie_txt),
                "cod_bare": normalizeaza_text_compact(cod_bare_txt),
                "link_furnizor": normalizeaza_text_compact(link_furn) if acces_permis else "",
                "termen_livrare": normalizeaza_text_compact(termen) or "1",
                "stare_comandata": stare_cmd,
            })
            _curata_cache_piese()
            st.session_state["piese_editor_rev"] = st.session_state.get("piese_editor_rev", 0) + 1
            st.success(f"✅ Piesă adăugată în catalog: **{den_clean}**.")
        except Exception as exc:
            st.error(f"⚠️ Eroare la salvare: {exc}")


def render_piese():
    st.title("🔩 Gestiune Piese")

    if not st.session_state.get("piese_auto_sync_done", False):
        try:
            rez = _sincronizeaza_din_toate_sectiunile()
            st.session_state["piese_auto_sync_done"] = True
            total_imp = rez["service"] + rez["electronica"] + rez["teren"]
            if total_imp > 0:
                st.toast(
                    f"Sincronizate automat {total_imp} repere noi "
                    f"({rez['service']} service, {rez['electronica']} electronică, {rez['teren']} teren)."
                )
        except Exception as exc:
            st.session_state["piese_auto_sync_done"] = True
            st.warning(f"⚠️ Sincronizarea automată a pieselor a întâmpinat o problemă: {exc}")

    acces_permis = _are_acces_preturi_si_furnizori()
    masini_all = MasiniRepository.get_all() or []

    tab_catalog, tab_nou = st.tabs([
        "📦 Catalog General Piese",
        "➕ Adaugă Piesă Nouă",
    ])

    with tab_catalog:
        render_catalog_general_piese(acces_permis)

    with tab_nou:
        render_adaugare_piesa_noua(masini_all, acces_permis)