# -------------------------------------------------
# ---- pages/istoric_oferte_comenzi.py
# -------------------------------------------------

from datetime import date, timedelta
import json
from typing import Any

import pandas as pd
import streamlit as st

from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.oferte_repository import OferteRepository, normalizeaza_text_cautare
from services.oferte_constants import (
    COLS_OFERTA,
    MONEDA_IMPLICITA,
    MONEDE_DISPONIBILE,
    OPT_FARA_MASINA,
    STATUS_CIORNA,
    STATUS_SALVATA,
    STATUS_TRIMISA,
)
from utils.context_selectie import aplica_context_la_tab

STATUS_DEFAULT = "-- Alege status--"
STATUS_ISTORIC_OPTIUNI = [
    STATUS_CIORNA,
    STATUS_SALVATA,
    STATUS_TRIMISA,
    "Acceptată",
    "Respinsă",
]

_MSG_KEY = "ist_of_com_msg"
_EXP_OPEN_KEY = "ist_of_exp_open"
_SEL_OID_KEY = "ist_of_sel_id"


def _set_msg(level: str, text: str) -> None:
    st.session_state[_MSG_KEY] = (level, text)


def _render_msg() -> None:
    payload = st.session_state.pop(_MSG_KEY, None)
    if not payload:
        return
    level, text = payload
    getattr(st, level, st.info)(text)


@st.cache_data(ttl=180, show_spinner=False)
def _get_firme_si_masini() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    firme_rows = FirmeRepository.get_all() or []
    firme_map = {
        str(f.get("nume_firma") or "").strip(): f
        for f in firme_rows
        if str(f.get("nume_firma") or "").strip()
    }
    masini_rows = MasiniRepository.get_all() or []
    return firme_map, masini_rows


def _parse_linii_json(raw_json: Any) -> list[dict[str, Any]]:
    if not raw_json:
        return []
    if isinstance(raw_json, list):
        return [x for x in raw_json if isinstance(x, dict)]
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
            return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


@st.cache_data(ttl=120, show_spinner=False)
def _construieste_df_istoric_oferte(
    rows_sig: tuple[tuple[Any, ...], ...],
) -> pd.DataFrame:
    records = [
        {
            "ID": r[0],
            "Data": r[1],
            "Firmă": r[2],
            "Mașină": r[3],
            "Status": r[4],
            "Trimisă": r[5],
            "Data Trimitere": r[6],
            "Subtotal": r[7],
            "Total": r[8],
            "Monedă": r[9],
            "Nr. Linii": r[10],
        }
        for r in rows_sig
    ]
    return pd.DataFrame(records)


def _cb_refresh_istoric_oferte() -> None:
    OferteRepository.clear_cache()
    _get_firme_si_masini.clear()
    _construieste_df_istoric_oferte.clear()
    st.toast("✅ Istoricul ofertelor a fost actualizat.")


def _cb_reset_filtre_oferte() -> None:
    st.session_state["ist_of_status"] = STATUS_DEFAULT
    st.session_state["ist_of_cautare"] = ""
    st.session_state["ist_of_use_dates"] = False
    st.session_state["ist_of_data_start"] = date.today() - timedelta(days=90)
    st.session_state["ist_of_data_end"] = date.today()
    st.session_state["ist_of_limit"] = 150
    st.toast("🧹 Filtrele locale au fost resetate.")


def _cb_schimba_status_oferta(oferta_id: int, select_key: str) -> None:
    status_nou = str(st.session_state.get(select_key) or STATUS_SALVATA).strip()
    st.session_state[_EXP_OPEN_KEY] = True
    st.session_state[_SEL_OID_KEY] = int(oferta_id)
    try:
        updated = OferteRepository.update_status(oferta_id, status_nou)
        _construieste_df_istoric_oferte.clear()
        if updated == 0:
            _set_msg("warning", f"⚠️ Oferta #{oferta_id} nu a fost găsită în DB (0 rânduri actualizate).")
            return

        filtru_act = st.session_state.get("ist_of_status", STATUS_DEFAULT)
        if filtru_act not in (STATUS_DEFAULT, "Toate", status_nou) and status_nou in STATUS_ISTORIC_OPTIUNI:
            st.session_state["ist_of_status"] = status_nou

        st.toast(f"✅ Oferta #{oferta_id} -> «{status_nou}»")
    except Exception as exc:
        _set_msg("error", f"⚠️ Nu s-a putut actualiza statusul ofertei #{oferta_id}: {exc}")


def _cb_deschide_in_oferte(oferta_id: int) -> None:
    rec = OferteRepository.get_by_id(int(oferta_id))
    if not rec:
        _set_msg("error", f"⚠️ Oferta #{oferta_id} nu a fost găsită.")
        return

    linii_rec = _parse_linii_json(rec.get("linii_json"))
    linii_norm: list[dict[str, Any]] = []
    for idx, r in enumerate(linii_rec):
        item = {col: (0.0 if col == "Discount (%)" else "") for col in COLS_OFERTA}
        item.update(r)
        item["Ordine"] = int(item.get("Ordine") or (idx + 1))
        linii_norm.append(item)

    nume_firma = str(rec.get("nume_firma") or "").strip()
    if nume_firma:
        st.session_state["oferta_2_firma"] = nume_firma

    mas_rec = str(rec.get("masina") or "").strip()
    if mas_rec and mas_rec != OPT_FARA_MASINA:
        st.session_state["oferta_2_masina"] = mas_rec

    st.session_state["oferta_curenta_id"] = int(rec["id"])
    st.session_state["oferta_status"] = str(rec.get("status_oferta") or STATUS_SALVATA)
    st.session_state["oferta_linii_lista"] = linii_norm

    if rec.get("moneda_oferta") in MONEDE_DISPONIBILE:
        st.session_state["oferta_2_moneda_oferta"] = rec["moneda_oferta"]
    if rec.get("curs_valutar") and float(rec["curs_valutar"]) > 0:
        st.session_state["oferta_2_curs_valutar"] = float(rec["curs_valutar"])

    st.session_state["oferta_2_disc_pct"] = float(rec.get("discount_pct") or 0.0)
    st.session_state["oferta_2_disc_val"] = float(rec.get("discount_val") or 0.0)
    if rec.get("cota_tva_pct") is not None:
        st.session_state["oferta_2_tva_pct"] = float(rec["cota_tva_pct"])

    st.session_state["oferta_pdf_bytes"] = None
    st.session_state["oferta_pdf_deschis"] = False
    st.session_state["oferta_2_editor_counter"] = st.session_state.get("oferta_2_editor_counter", 0) + 1

    st.session_state["nav_categorie_principala"] = "💼 3. Oferte & Comercial"
    st.session_state["nav_submeniu_activ"] = "💼 Oferte de preț"


@st.dialog("📄 Linii ofertă")
def _dialog_linii_oferta(oferta_id: int, rec_sel: dict[str, Any], linii_sel: list[dict[str, Any]]) -> None:
    mon_sel = str(rec_sel.get("moneda_oferta") or MONEDA_IMPLICITA)
    tot_sel = float(rec_sel.get("total_general") or 0.0)
    st.caption(
        f"**Oferta #{oferta_id}** — {rec_sel.get('nume_firma') or '-'} | "
        f"**Total:** {tot_sel:.2f} {mon_sel} | "
        f"**TVA:** {float(rec_sel.get('cota_tva_pct') or 0.0):g}% | "
        f"**Curs:** {float(rec_sel.get('curs_valutar') or 0.0):.4f}"
    )
    if linii_sel:
        st.dataframe(pd.DataFrame(linii_sel), hide_index=True, width="stretch")
    else:
        st.info("Oferta nu are linii salvate în `linii_json`.")


@st.dialog("🔎 Filtre avansate — Istoric Oferte")
def _dialog_filtre_avansate() -> None:
    use_dates = st.checkbox(
        "Filtrează după dată",
        value=bool(st.session_state.get("ist_of_use_dates", False)),
        key="dlg_ist_use_dates",
    )
    d_start = st.date_input(
        "De la",
        value=st.session_state.get("ist_of_data_start", date.today() - timedelta(days=90)),
        disabled=not use_dates,
        key="dlg_ist_data_start",
    )
    d_end = st.date_input(
        "Până la",
        value=st.session_state.get("ist_of_data_end", date.today()),
        disabled=not use_dates,
        key="dlg_ist_data_end",
    )
    limita_opt = [50, 150, 300, 500]
    lim_act = int(st.session_state.get("ist_of_limit", 150))
    limita = st.selectbox(
        "Max. înregistrări",
        options=limita_opt,
        index=limita_opt.index(lim_act) if lim_act in limita_opt else 1,
        key="dlg_ist_limit",
    )
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ Aplică", type="primary", use_container_width=True, key="dlg_ist_apply"):
            st.session_state["ist_of_use_dates"] = bool(use_dates)
            st.session_state["ist_of_data_start"] = d_start
            st.session_state["ist_of_data_end"] = d_end
            st.session_state["ist_of_limit"] = int(limita)
            st.rerun()
    with c2:
        if st.button("🧹 Resetează", use_container_width=True, key="dlg_ist_reset"):
            _cb_reset_filtre_oferte()
            st.rerun()


def _render_tab_istoric_oferte() -> None:
    firme_map, masini_rows = _get_firme_si_masini()

    st.session_state.setdefault("ist_of_firma", "Toate firmele")
    st.session_state.setdefault("ist_of_masina", "Toate utilajele")
    st.session_state.setdefault("ist_of_status", STATUS_DEFAULT)
    st.session_state.setdefault("ist_of_cautare", "")
    st.session_state.setdefault("ist_of_use_dates", False)
    st.session_state.setdefault("ist_of_data_start", date.today() - timedelta(days=90))
    st.session_state.setdefault("ist_of_data_end", date.today())
    st.session_state.setdefault("ist_of_limit", 150)
    st.session_state.setdefault(_EXP_OPEN_KEY, False)

    opt_firme = ["Toate firmele"] + sorted(firme_map.keys())
    opt_masini_all = ["Toate utilajele"] + sorted({
        str(m.get("denumire") or "").strip()
        for m in masini_rows
        if str(m.get("denumire") or "").strip()
    })

    aplica_context_la_tab(
        tab_prefix="ist_of",
        optiuni_firme=opt_firme,
        default_firma="Toate firmele",
        key_firma="ist_of_firma",
        optiuni_masini=opt_masini_all,
        default_masina="Toate utilajele",
        key_masina="ist_of_masina",
        sincronizeaza_la_schimbare=True,
    )

    sel_firma = st.session_state.get("ist_of_firma", "Toate firmele")
    sel_masina = st.session_state.get("ist_of_masina", "Toate utilajele")
    firma_obj = firme_map.get(sel_firma)
    fid = firma_obj.get("id") if firma_obj else None

    c_top1, c_top2, c_top3, c_top4 = st.columns([2.2, 1.5, 1.0, 1.0], vertical_alignment="bottom")
    with c_top1:
        cautare_txt = st.text_input(
            "Caută (ID, firmă, piesă)",
            placeholder="ex: #12, rulment, ABB...",
            key="ist_of_cautare",
        )
    with c_top2:
        opt_status = [STATUS_DEFAULT, "Toate"] + STATUS_ISTORIC_OPTIUNI
        if st.session_state["ist_of_status"] not in opt_status:
            st.session_state["ist_of_status"] = STATUS_DEFAULT
        sel_status = st.selectbox("Status", options=opt_status, key="ist_of_status")
    with c_top3:
        if st.button("🔎 Filtre", key="btn_ist_of_filtre_dlg", use_container_width=True):
            _dialog_filtre_avansate()
    with c_top4:
        st.button(
            "🔄 Actualizează",
            key="btn_ist_of_refresh",
            use_container_width=True,
            on_click=_cb_refresh_istoric_oferte,
        )

    if sel_status == STATUS_DEFAULT:
        st.info("Alege un **Status** (sau **Toate**) pentru a afișa lista și totalurile ofertelor.")
        return

    use_dates = bool(st.session_state.get("ist_of_use_dates", False))
    d_start = st.session_state.get("ist_of_data_start", date.today() - timedelta(days=90))
    d_end = st.session_state.get("ist_of_data_end", date.today())
    limita = int(st.session_state.get("ist_of_limit", 150))

    oferte_raw = OferteRepository.list_istoric(
        firma_id=fid,
        nume_firma=None if sel_firma == "Toate firmele" else sel_firma,
        masina=None if sel_masina == "Toate utilajele" else sel_masina,
        status_oferta=sel_status,
        data_start=d_start.isoformat() if use_dates and d_start else None,
        data_end=d_end.isoformat() if use_dates and d_end else None,
        limit=limita,
    )

    q_norm = normalizeaza_text_cautare(cautare_txt)
    oferte_filtrate: list[dict[str, Any]] = []
    linii_cache_map: dict[int, list[dict[str, Any]]] = {}

    for o in oferte_raw:
        oid = int(o["id"])
        linii = _parse_linii_json(o.get("linii_json"))
        linii_cache_map[oid] = linii

        if q_norm:
            desc_linii = " ".join(
                str(l.get("Descriere") or l.get("denumire") or "")
                for l in linii
            )
            haystack = normalizeaza_text_cautare(
                f"#{oid} {oid} {o.get('nume_firma') or ''} {o.get('masina') or ''} "
                f"{o.get('status_oferta') or ''} {desc_linii}"
            )
            if q_norm not in haystack:
                continue
        oferte_filtrate.append(o)

    if not oferte_filtrate:
        st.info("Nu există oferte în istoric pentru contextul și filtrele curente.")
        return

    total_eur = round(
        sum(
            float(o.get("total_general") or 0.0)
            for o in oferte_filtrate
            if str(o.get("moneda_oferta") or MONEDA_IMPLICITA).upper() == "EUR"
        ),
        2,
    )
    total_ron = round(
        sum(
            float(o.get("total_general") or 0.0)
            for o in oferte_filtrate
            if str(o.get("moneda_oferta") or MONEDA_IMPLICITA).upper() == "RON"
        ),
        2,
    )
    nr_trimise = sum(1 for o in oferte_filtrate if bool(o.get("trimisa_la_client")))

    st.caption(f"Sumar pe lista filtrată ({len(oferte_filtrate)} oferte afișate, nu pe o ofertă selectată).")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Oferte filtrate", len(oferte_filtrate))
    k2.metric("Trimise la client", nr_trimise)
    k3.metric("Total EUR (filtrate)", f"{total_eur:.2f} EUR")
    k4.metric("Total RON (filtrate)", f"{total_ron:.2f} RON")

    rows_sig = tuple(
        (
            int(o["id"]),
            str(o.get("data_oferta") or ""),
            str(o.get("nume_firma") or ""),
            str(o.get("masina") or OPT_FARA_MASINA),
            str(o.get("status_oferta") or STATUS_SALVATA),
            "Da" if bool(o.get("trimisa_la_client")) else "Nu",
            str(o.get("data_trimitere") or "-"),
            round(float(o.get("subtotal") or 0.0), 2),
            round(float(o.get("total_general") or 0.0), 2),
            str(o.get("moneda_oferta") or MONEDA_IMPLICITA),
            len(linii_cache_map.get(int(o["id"]), [])),
        )
        for o in oferte_filtrate
    )

    df_ist = _construieste_df_istoric_oferte(rows_sig)
    st.dataframe(
        df_ist,
        hide_index=True,
        width="stretch",
        column_config={
            "ID": st.column_config.NumberColumn("Nr.", format="#%d", width="small"),
            "Data": st.column_config.TextColumn("Data", width="small"),
            "Firmă": st.column_config.TextColumn("Firmă", width="medium"),
            "Mașină": st.column_config.TextColumn("Mașină", width="medium"),
            "Status": st.column_config.TextColumn("Status", width="medium"),
            "Trimisă": st.column_config.TextColumn("Trimisă", width="small"),
            "Data Trimitere": st.column_config.TextColumn("Data Trimitere", width="medium"),
            "Subtotal": st.column_config.NumberColumn("Subtotal", format="%.2f", width="small"),
            "Total": st.column_config.NumberColumn("Total", format="%.2f", width="small"),
            "Monedă": st.column_config.TextColumn("Monedă", width="small"),
            "Nr. Linii": st.column_config.NumberColumn("Linii", format="%d", width="small"),
        },
    )

    with st.expander(
        "⚡ Acțiuni ofertă: status, linii & deschidere în editor",
        expanded=bool(st.session_state.get(_EXP_OPEN_KEY, False)),
    ):
        mapa_oferte = {
            f"#{int(o['id'])} | {o.get('data_oferta')} | {o.get('nume_firma')} | "
            f"{float(o.get('total_general') or 0.0):.2f} {o.get('moneda_oferta') or MONEDA_IMPLICITA} "
            f"({o.get('status_oferta') or STATUS_SALVATA})": int(o["id"])
            for o in oferte_filtrate
        }
        labels = list(mapa_oferte.keys())
        oids = list(mapa_oferte.values())

        saved_oid = st.session_state.get(_SEL_OID_KEY)
        default_idx = oids.index(int(saved_oid)) if saved_oid in oids else 0

        sel_lbl = st.selectbox(
            "Selectează o ofertă din lista filtrată",
            options=labels,
            index=default_idx,
            key="ist_of_sel_detaliu",
        )
        oid_sel = mapa_oferte[sel_lbl]
        st.session_state[_SEL_OID_KEY] = int(oid_sel)
        rec_sel = next((x for x in oferte_filtrate if int(x["id"]) == oid_sel), None)

        if rec_sel is not None:
            linii_sel = linii_cache_map.get(oid_sel, [])
            mon_sel = str(rec_sel.get("moneda_oferta") or MONEDA_IMPLICITA)
            tot_sel = float(rec_sel.get("total_general") or 0.0)
            st.caption(
                f"**Total ofertă:** {tot_sel:.2f} {mon_sel} | "
                f"**TVA:** {float(rec_sel.get('cota_tva_pct') or 0.0):g}% | "
                f"**Curs:** {float(rec_sel.get('curs_valutar') or 0.0):.4f} | "
                f"**Linii:** {len(linii_sel)}"
            )

            status_act = str(rec_sel.get("status_oferta") or STATUS_SALVATA).strip()
            opts_st_act = list(dict.fromkeys([status_act] + STATUS_ISTORIC_OPTIUNI))
            st_key = f"ist_of_status_act_{oid_sel}"
            st.session_state.setdefault(st_key, status_act if status_act in opts_st_act else STATUS_SALVATA)

            a1, a2, a3, a4 = st.columns([1.4, 1.2, 1.2, 1.6], vertical_alignment="bottom")
            with a1:
                st.selectbox("Status nou ofertă", options=opts_st_act, key=st_key)
            with a2:
                st.button(
                    "💾 Salvează status",
                    key=f"btn_ist_of_save_st_{oid_sel}",
                    use_container_width=True,
                    on_click=_cb_schimba_status_oferta,
                    args=(oid_sel, st_key),
                )
            with a3:
                if st.button(
                    "📄 Vezi liniile",
                    key=f"btn_ist_of_lines_{oid_sel}",
                    use_container_width=True,
                ):
                    st.session_state[_EXP_OPEN_KEY] = True
                    _dialog_linii_oferta(oid_sel, rec_sel, linii_sel)
            with a4:
                st.button(
                    "✏️ Deschide în Oferte",
                    type="primary",
                    key=f"btn_ist_of_open_editor_{oid_sel}",
                    use_container_width=True,
                    on_click=_cb_deschide_in_oferte,
                    args=(oid_sel,),
                )


def _render_tab_istoric_comenzi() -> None:
    st.markdown("#### 📦 Istoric Comenzi (Furnizori & Clienți)")
    st.info(
        "Secțiunea **Istoric Comenzi** este pregătită în structura paginii. "
        "O conectăm imediat la tabela / repository-ul tău de comenzi la pasul următor."
    )


def render_istoric_oferte_comenzi() -> None:
    st.title("📜 Istoric Oferte & Comenzi")
    _render_msg()

    tab_oferte, tab_comenzi = st.tabs([
        "📜 Istoric Oferte",
        "📦 Istoric Comenzi",
    ])

    with tab_oferte:
        _render_tab_istoric_oferte()

    with tab_comenzi:
        _render_tab_istoric_comenzi()