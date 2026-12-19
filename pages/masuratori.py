# ----------------------------------
# ------- pages/masuratori.py ------
# ----------------------------------

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
import pandas as pd
import plotly.express as px
import streamlit as st

from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.masuratori_repository import MasuratoriRepository
from repositories.structura_masina_repository import (
    StructuraMasinaRepository,
    TIPURI_PARAMETRU_SUBANSAMBLU,
)
from utils.context_selectie import get_context_activ, seteaza_context_selectie


@dataclass(frozen=True)
class ConfigMasuratori:
    zecimale: int = 3
    grafic_inaltime: int = 420
    grafic_linie_latime: float = 2.5
    grafic_marker_marime: int = 8
    eticheta_parametru_nou: str = "➕ Parametru nou..."
    unitate_alta: str = "Altul"
    unitati_masura: tuple[str, ...] = (
        "°C", "bar", "mm", "mm/s", "RPM", "V", "A", "Hz", "dB", "kW", "Ohm", "%", "km", "ore", "Altul",
    )
    paleta_culori: tuple[str, ...] = (
        "#00E5FF", "#FF5252", "#69F0AE", "#FFD740", "#E040FB", "#FF9100",
        "#448AFF", "#FF80AB", "#B2FF59", "#18FFFF", "#EA80FC", "#FFE57F",
    )
    label_valoare: str = "Valoare măsurată (+/-)"

    @property
    def pas_numeric(self) -> float:
        return 10 ** (-self.zecimale)

    @property
    def format_input(self) -> str:
        return f"%.{self.zecimale}f"

    @property
    def format_cu_semn(self) -> str:
        return f"{{:+.{self.zecimale}f}}"

    @property
    def format_hover(self) -> str:
        return f":+.{self.zecimale}f"


CFG = ConfigMasuratori()

K_MODAL = "_mas_modal_state"
K_OVERLAY_SEL = "_mas_overlay_selected"


def _curata_text(val: Any) -> str:
    return str(val or "").strip()


def _cheie_canonica(val: Any) -> str:
    return _curata_text(val).lower()


@st.cache_data(ttl=30, show_spinner=False)
def _get_firme_cached() -> list[dict[str, Any]]:
    return FirmeRepository.get_all() or []


@st.cache_data(ttl=30, show_spinner=False)
def _get_masini_by_firma_cached(firma_id: Any) -> list[dict[str, Any]]:
    if firma_id is None:
        return []
    return MasiniRepository.get_by_firma(firma_id) or []


def _invalideaza_cache_masuratori() -> None:
    clear_fn = getattr(MasuratoriRepository.get_by_masina, "clear", None)
    if callable(clear_fn):
        clear_fn()
    _get_firme_cached.clear()
    _get_masini_by_firma_cached.clear()


def _rezolva_context(firme_db: list[dict[str, Any]]) -> tuple[int, str, dict[str, Any] | None]:
    firme_dict = {
        _curata_text(f.get("nume_firma")): f
        for f in firme_db
        if isinstance(f, dict) and _curata_text(f.get("nume_firma"))
    }
    ctx_firma, ctx_firma_id, ctx_masina, ctx_masina_id, _ = get_context_activ()

    firma_obj = None
    if ctx_firma_id is not None:
        firma_obj = next((f for f in firme_db if isinstance(f, dict) and f.get("id") == ctx_firma_id), None)
    if firma_obj is None and ctx_firma:
        firma_obj = next((f for f in firme_db if isinstance(f, dict) and _cheie_canonica(f.get("nume_firma")) == _cheie_canonica(ctx_firma)), None)
    if firma_obj is None:
        firma_obj = next(iter(firme_dict.values()))

    firma_id = int(firma_obj["id"])
    sel_firma = _curata_text(firma_obj.get("nume_firma"))
    masini_db = _get_masini_by_firma_cached(firma_id)

    masina_obj = None
    if ctx_masina_id is not None:
        masina_obj = next((m for m in masini_db if isinstance(m, dict) and m.get("id") == ctx_masina_id), None)
    if masina_obj is None and ctx_masina:
        masina_obj = next((m for m in masini_db if isinstance(m, dict) and _cheie_canonica(m.get("denumire")) == _cheie_canonica(ctx_masina)), None)
    if masina_obj is None and masini_db:
        masina_obj = masini_db[0]

    sel_masina = _curata_text((masina_obj or {}).get("denumire")) or None
    seteaza_context_selectie(firma=sel_firma, masina=sel_masina)
    return firma_id, sel_firma, masina_obj


def _aplatizeaza_noduri_structura(structura: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returnează subansamblurile principale, fiecare cu lista de subsubansambluri și parametri."""
    rezultat: list[dict[str, Any]] = []
    for sub in structura or []:
        sub_id = int(sub["id"])
        sub_nume = _curata_text(sub.get("denumire")) or f"Subansamblu #{sub_id}"
        noduri_nivel: list[dict[str, Any]] = [
            {
                "id": sub_id,
                "nume": sub_nume,
                "cale": sub_nume,
                "este_subsub": False,
                "parametri": list(sub.get("parametri") or []),
            }
        ]
        for ss in sub.get("subsubansambluri") or []:
            ss_id = int(ss["id"])
            ss_nume = _curata_text(ss.get("denumire")) or f"Subsubansamblu #{ss_id}"
            noduri_nivel.append(
                {
                    "id": ss_id,
                    "nume": ss_nume,
                    "cale": f"{sub_nume} / {ss_nume}",
                    "este_subsub": True,
                    "parametri": list(ss.get("parametri") or []),
                }
            )
        rezultat.append(
            {
                "id": sub_id,
                "nume": sub_nume,
                "subsubansambluri": list(sub.get("subsubansambluri") or []),
                "parametri_proprii": list(sub.get("parametri") or []),
                "noduri_nivel": noduri_nivel,
            }
        )
    return rezultat


def _filtreaza_citiri_nod(
    masuratori_db: list[dict[str, Any]],
    sub_nume: str,
    nod_nume: str | None = None,
    parametru_nume: str | None = None,
) -> list[dict[str, Any]]:
    sub_k = _cheie_canonica(sub_nume)
    nod_k = _cheie_canonica(nod_nume)
    par_k = _cheie_canonica(parametru_nume)

    out: list[dict[str, Any]] = []
    for r in masuratori_db or []:
        r_sub = _cheie_canonica(r.get("subansamblu"))
        r_par = _cheie_canonica(r.get("parametru"))
        if nod_k and nod_k != sub_k:
            match_nod = (r_sub == nod_k) or (r_sub == f"{sub_k} / {nod_k}") or (r_sub == f"{sub_k} - {nod_k}")
        else:
            match_nod = (r_sub == sub_k) or (sub_k and r_sub.startswith(f"{sub_k} /"))
        if not match_nod:
            continue
        if par_k and r_par != par_k:
            continue
        out.append(r)
    return out


def _construieste_grafic_serie(
    rows: list[dict[str, Any]],
    titlu: str,
    grupeaza_pe_serie: bool = True,
    cfg: ConfigMasuratori = CFG,
) -> tuple[Any, pd.DataFrame | None]:
    if not rows:
        return None, None
    df = pd.DataFrame(rows)
    df["data_masurare"] = pd.to_datetime(df["data_masurare"], errors="coerce")
    df["valoare"] = pd.to_numeric(df["valoare"], errors="coerce")
    df = df.dropna(subset=["data_masurare", "valoare"]).sort_values("data_masurare")
    if df.empty:
        return None, None

    if grupeaza_pe_serie:
        df["serie"] = (
            df["subansamblu"].map(_curata_text)
            + " • "
            + df["parametru"].map(_curata_text)
            + " ("
            + df["unitate_masura"].map(_curata_text)
            + ")"
        )
        toti = list(dict.fromkeys(df["serie"].tolist()))
        color_map = {lbl: cfg.paleta_culori[i % len(cfg.paleta_culori)] for i, lbl in enumerate(toti)}
        fig = px.line(
            df,
            x="data_masurare",
            y="valoare",
            color="serie",
            color_discrete_map=color_map,
            markers=True,
            title=titlu,
            labels={"data_masurare": "Data & Ora", "valoare": "Valoare", "serie": "Serie"},
            hover_data={"valoare": cfg.format_hover, "unitate_masura": True, "subansamblu": True},
        )
    else:
        fig = px.line(
            df,
            x="data_masurare",
            y="valoare",
            markers=True,
            title=titlu,
            labels={"data_masurare": "Data & Ora", "valoare": "Valoare"},
            hover_data={"valoare": cfg.format_hover, "unitate_masura": True},
        )

    fig.update_traces(line=dict(width=cfg.grafic_linie_latime), marker=dict(size=cfg.grafic_marker_marime))
    fig.update_layout(
        xaxis=dict(autorange=True, title="Timp"),
        yaxis=dict(autorange=True, title="Valoare"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        template="plotly_dark",
        height=cfg.grafic_inaltime,
    )

    df_tabel = df[["data_masurare", "subansamblu", "parametru", "valoare", "unitate_masura"]].copy()
    df_tabel.columns = ["Data & Ora", "Subansamblu", "Parametru", "Valoare", "UM"]
    df_tabel["Valoare"] = df_tabel["Valoare"].map(cfg.format_cu_semn.format)
    return fig, df_tabel


def _predefineste_parametru_in_structura(
    firma_id: int,
    masina_id: int,
    nod_id: int,
    denumire_parametru: str,
    unitate_masura: str,
) -> None:
    """Asigură că parametrul există predefinit în structura subansamblului (chiar fără citiri)."""
    nod_struct = StructuraMasinaRepository.get_structura_masina(masina_id)
    target_k = _cheie_canonica(denumire_parametru)

    def _exista_in_nod(nod: dict[str, Any]) -> bool:
        if int(nod["id"]) == int(nod_id):
            for pr in nod.get("parametri") or []:
                if _cheie_canonica(pr.get("denumire_parametru")) == target_k:
                    return True
        for ss in nod.get("subsubansambluri") or []:
            if _exista_in_nod(ss):
                return True
        return False

    if any(_exista_in_nod(s) for s in nod_struct):
        return

    StructuraMasinaRepository.adauga_parametru_subansamblu(
        firma_id=firma_id,
        masina_id=masina_id,
        subansamblu_id=nod_id,
        piesa_asociata_id=None,
        denumire_parametru=denumire_parametru,
        tip_parametru=TIPURI_PARAMETRU_SUBANSAMBLU[1],
        unitate_masura=unitate_masura,
        operator_prag=">= (La atingere / depășire maxim)",
        prag_min=None,
        prag_max=None,
        valoare_referinta_text="",
        valoare_curenta=None,
        valoare_curenta_text="",
        interval_zile=0,
        zile_termen_reactie=3,
        sarcina_preventiva="Monitorizare parametru măsurabil",
    )


@st.dialog("📐 Parametru — Înregistrare & Grafic", width="large")
def _dlg_parametru(
    firma_id: int,
    masina_obj: dict[str, Any],
    nod_id: int,
    sub_nume: str,
    nod_cale: str,
    parametri_nod: list[dict[str, Any]],
    parametru_initial: str,
    cfg: ConfigMasuratori = CFG,
) -> None:
    m_id = int(masina_obj["id"])
    m_nume = _curata_text(masina_obj.get("denumire"))
    st.caption(f"**{m_nume}** • {nod_cale}")

    existente_map: dict[str, str] = {}
    for pr in parametri_nod:
        p_nom = _curata_text(pr.get("denumire_parametru"))
        if p_nom:
            existente_map[p_nom] = _curata_text(pr.get("unitate_masura")) or cfg.unitati_masura[0]

    op_param = [*existente_map.keys(), cfg.eticheta_parametru_nou]
    default_idx = op_param.index(parametru_initial) if parametru_initial in op_param else (0 if existente_map else len(op_param) - 1)

    sel_param = st.selectbox("Parametru (existent sau nou)", options=op_param, index=default_idx, key="dlg_param_sel")
    este_nou = sel_param == cfg.eticheta_parametru_nou

    c1, c2, c3, c4 = st.columns([1.7, 1.1, 1.1, 0.9], vertical_alignment="bottom")
    with c1:
        param_nou_txt = st.text_input("Denumire parametru nou", placeholder="ex: Temp. rulment față", disabled=not este_nou, key="dlg_param_nou")
    with c2:
        um_default = existente_map.get(sel_param, cfg.unitati_masura[0])
        um_idx = cfg.unitati_masura.index(um_default) if um_default in cfg.unitati_masura else cfg.unitati_masura.index(cfg.unitate_alta)
        um_sel = st.selectbox("Unitate de măsură", options=list(cfg.unitati_masura), index=um_idx, key="dlg_um_sel")
    with c3:
        val_in = st.number_input(cfg.label_valoare, format=cfg.format_input, step=cfg.pas_numeric, key="dlg_val_in")
    with c4:
        btn_add = st.button("➕ Adaugă", type="primary", use_container_width=True, key="dlg_btn_add")

    um_custom = ""
    if um_sel == cfg.unitate_alta:
        um_custom = _curata_text(st.text_input("Unitate personalizată", value="" if um_default in cfg.unitati_masura else um_default, key="dlg_um_custom"))
    um_final = um_custom or um_sel

    parametru_activ = param_nou_txt if este_nou else sel_param

    if btn_add:
        p_curat = _curata_text(parametru_activ)
        if not p_curat:
            st.error("Completează denumirea parametrului.")
        else:
            _predefineste_parametru_in_structura(
                firma_id=firma_id,
                masina_id=m_id,
                nod_id=nod_id,
                denumire_parametru=p_curat,
                unitate_masura=um_final,
            )
            MasuratoriRepository.insert({
                "firma_id": firma_id,
                "masina_id": m_id,
                "subansamblu": nod_cale,
                "parametru": p_curat,
                "valoare": float(val_in),
                "unitate_masura": um_final,
                "data_masurare": datetime.now(),
            })
            _invalideaza_cache_masuratori()
            st.success(f"Adăugat **{p_curat}**: {cfg.format_cu_semn.format(val_in)} {um_final}")
            st.rerun()

    masuratori_db = MasuratoriRepository.get_by_masina(m_id) or []
    rows_param = _filtreaza_citiri_nod(masuratori_db, sub_nume=sub_nume, nod_nume=nod_cale, parametru_nume=parametru_activ or None)

    st.markdown("---")
    fig, df_tabel = _construieste_grafic_serie(
        rows=rows_param,
        titlu=f"Evoluție — {parametru_activ or 'Parametru'} ({nod_cale})",
        grupeaza_pe_serie=False,
        cfg=cfg,
    )
    if fig is not None and df_tabel is not None:
        st.plotly_chart(fig, use_container_width=True, key=f"dlg_chart_{nod_id}_{_cheie_canonica(parametru_activ)}")
        st.dataframe(df_tabel, use_container_width=True, hide_index=True)
    else:
        st.info("Nu există încă citiri înregistrate pentru acest parametru.")


@st.dialog("📊 Grafic Suprapus — Toți Parametrii Mașinii", width="large")
def _dlg_grafic_suprapus(masina_obj: dict[str, Any], masuratori_db: list[dict[str, Any]], cfg: ConfigMasuratori = CFG) -> None:
    m_id = int(masina_obj["id"])
    m_nume = _curata_text(masina_obj.get("denumire"))
    st.caption(f"Mașină: **{m_nume}** — bifează/debifează seriile pe care vrei să le vezi sau să le ascunzi.")

    if not masuratori_db:
        st.info("Nu există măsurători înregistrate pentru această mașină.")
        return

    serii_disponibile = list(
        dict.fromkeys(
            f"{_curata_text(r.get('subansamblu'))} • {_curata_text(r.get('parametru'))} ({_curata_text(r.get('unitate_masura'))})"
            for r in masuratori_db
        )
    )
    sel_anterior = [s for s in (st.session_state.get(K_OVERLAY_SEL) or serii_disponibile) if s in serii_disponibile]
    if not sel_anterior:
        sel_anterior = serii_disponibile

    sel_serii = st.multiselect(
        "Parametri afișați pe grafic (debifează pentru a ascunde)",
        options=serii_disponibile,
        default=sel_anterior,
        key="dlg_overlay_ms",
    )
    st.session_state[K_OVERLAY_SEL] = sel_serii

    rows_filtrate = [
        r for r in masuratori_db
        if f"{_curata_text(r.get('subansamblu'))} • {_curata_text(r.get('parametru'))} ({_curata_text(r.get('unitate_masura'))})" in set(sel_serii)
    ]

    fig, df_tabel = _construieste_grafic_serie(
        rows=rows_filtrate,
        titlu=f"Comparație parametri — {m_nume}",
        grupeaza_pe_serie=True,
        cfg=cfg,
    )
    if fig is not None and df_tabel is not None:
        st.plotly_chart(fig, use_container_width=True, key=f"dlg_overlay_chart_{m_id}")
        st.dataframe(df_tabel, use_container_width=True, hide_index=True)
    else:
        st.info("Selectează cel puțin un parametru pentru a afișa graficul.")


def _creare_rapida_ansamblu_cb(firma_id: int, masina_id: int) -> None:
    sub_nou = _curata_text(st.session_state.get("mas_rap_sub"))
    subsub_nou = _curata_text(st.session_state.get("mas_rap_subsub"))
    if not sub_nou:
        st.session_state["mas_rap_msg"] = ("warning", "Completează denumirea subansamblului.")
        return

    structura = StructuraMasinaRepository.get_structura_masina(masina_id)
    parinte_existent = next((s for s in structura if _cheie_canonica(s.get("denumire")) == _cheie_canonica(sub_nou)), None)

    if parinte_existent is None:
        parinte_id = StructuraMasinaRepository.adauga_nod_structura(
            firma_id=firma_id,
            masina_id=masina_id,
            parinte_id=None,
            denumire=sub_nou,
            cod_intern="",
            descriere="Creat rapid din Măsurători",
        )
    else:
        parinte_id = int(parinte_existent["id"])

    if subsub_nou:
        exista_ss = any(
            _cheie_canonica(ss.get("denumire")) == _cheie_canonica(subsub_nou)
            for ss in (parinte_existent or {}).get("subsubansambluri") or []
        )
        if not exista_ss:
            StructuraMasinaRepository.adauga_nod_structura(
                firma_id=firma_id,
                masina_id=masina_id,
                parinte_id=parinte_id,
                denumire=subsub_nou,
                cod_intern="",
                descriere="Creat rapid din Măsurători",
            )

    _invalideaza_cache_masuratori()
    st.session_state["mas_rap_sub"] = ""
    st.session_state["mas_rap_subsub"] = ""
    eticheta = f"{sub_nou} / {subsub_nou}" if subsub_nou else sub_nou
    st.session_state["mas_rap_msg"] = ("success", f"Salvat în structură: **{eticheta}**.")


def _render_nod_parametri_si_grafice(
    *,
    firma_id: int,
    masina_obj: dict[str, Any],
    sub_nume: str,
    nod: dict[str, Any],
    masuratori_db: list[dict[str, Any]],
    cfg: ConfigMasuratori,
) -> None:
    nod_id = int(nod["id"])
    nod_cale = nod["cale"]
    parametri_nod = nod["parametri"]

    if nod["este_subsub"]:
        st.markdown(f"#### ↳ 🔧 {nod['nume']}")

    # Buton rapid pentru parametru nou sau deschidere popup existent
    c_new, _ = st.columns([1.8, 3.2])
    if c_new.button(
        "➕ Parametru nou / Popup",
        key=f"btn_pop_new_{nod_id}",
        use_container_width=True,
    ):
        st.session_state[K_MODAL] = {
            "kind": "param",
            "nod_id": nod_id,
            "sub_nume": sub_nume,
            "nod_cale": nod_cale,
            "parametri": parametri_nod,
            "parametru": cfg.eticheta_parametru_nou,
        }
        st.rerun()

    if parametri_nod:
        for pr in parametri_nod:
            p_nom = _curata_text(pr.get("denumire_parametru"))
            um = _curata_text(pr.get("unitate_masura"))
            rows_p = _filtreaza_citiri_nod(masuratori_db, sub_nume=sub_nume, nod_nume=nod_cale, parametru_nume=p_nom)
            ult_txt = "-"
            if rows_p:
                ult = rows_p[-1]
                try:
                    ult_txt = f"{cfg.format_cu_semn.format(float(ult['valoare']))} {um}".strip()
                except (TypeError, ValueError):
                    ult_txt = _curata_text(ult.get("valoare"))

            r1, r2, r3 = st.columns([2.6, 1.4, 1.2], vertical_alignment="center")
            r1.markdown(f"• **{p_nom}** ({um or '-'})")
            r2.caption(f"Ultima: `{ult_txt}` • {len(rows_p)} citiri")
            if r3.button("📊 Măsoară / Grafic", key=f"btn_pop_{nod_id}_{_cheie_canonica(p_nom)}", use_container_width=True):
                st.session_state[K_MODAL] = {
                    "kind": "param",
                    "nod_id": nod_id,
                    "sub_nume": sub_nume,
                    "nod_cale": nod_cale,
                    "parametri": parametri_nod,
                    "parametru": p_nom,
                }
                st.rerun()
    else:
        st.caption("Niciun parametru predefinit încă la acest nivel.")

    # Grafic local al subansamblului / subsubansamblului
    rows_nod = _filtreaza_citiri_nod(masuratori_db, sub_nume=sub_nume, nod_nume=nod_cale)
    fig_nod, _ = _construieste_grafic_serie(
        rows=rows_nod,
        titlu=f"Grafic {nod_cale}",
        grupeaza_pe_serie=True,
        cfg=cfg,
    )
    if fig_nod is not None:
        st.plotly_chart(fig_nod, use_container_width=True, key=f"chart_nod_{nod_id}")


def render_masuratori(cfg: ConfigMasuratori = CFG) -> None:
    st.subheader("📊 Măsurători pe Subansambluri")

    firme_db = _get_firme_cached()
    if not firme_db:
        st.warning("⚠️ Adaugă mai întâi o firmă.")
        return

    firma_id, sel_firma, masina_obj = _rezolva_context(firme_db)
    if masina_obj is None:
        st.warning("⚠️ Nu există mașini înregistrate pentru firma din context.")
        return

    m_id = int(masina_obj["id"])
    m_nume = _curata_text(masina_obj.get("denumire"))
    masuratori_db = MasuratoriRepository.get_by_masina(m_id) or []

    top_l, top_r = st.columns([3.2, 1.5], vertical_alignment="center")
    top_l.caption(f"Context activ: **{sel_firma}** / **{m_nume}** • {len(masuratori_db)} citiri totale")
    if top_r.button("📊 Grafic suprapus (toți)", use_container_width=True, key="btn_open_overlay"):
        st.session_state[K_MODAL] = {"kind": "overlay"}
        st.rerun()

    # Feedback creare rapidă
    msg = st.session_state.pop("mas_rap_msg", None)
    if msg:
        lvl, txt = msg
        getattr(st, lvl if lvl in ("success", "warning", "info", "error") else "info")(txt)

    # Bară creare rapidă subansamblu / subsubansamblu (doar denumiri)
    with st.container(border=True):
        c1, c2, c3 = st.columns([2.0, 2.0, 1.2], vertical_alignment="bottom")
        c1.text_input("Subansamblu nou (salvat în structură)", placeholder="ex: Grup hidraulic", key="mas_rap_sub")
        c2.text_input("Subsubansamblu (opțional)", placeholder="ex: Pompă principală", key="mas_rap_subsub")
        c3.button(
            "➕ Adaugă în structură",
            type="primary",
            use_container_width=True,
            key="btn_mas_rap_add",
            on_click=_creare_rapida_ansamblu_cb,
            args=(firma_id, m_id),
        )

    structura = StructuraMasinaRepository.get_structura_masina(m_id)
    subansambluri_ui = _aplatizeaza_noduri_structura(structura)

    if not subansambluri_ui:
        st.info("Nu există încă subansambluri definite pentru această mașină. Folosește bara de mai sus pentru a crea unul.")
        return

    for sub in subansambluri_ui:
        nr_cit_sub = len(_filtreaza_citiri_nod(masuratori_db, sub_nume=sub["nume"]))
        nr_par_sub = sum(len(n["parametri"]) for n in sub["noduri_nivel"])
        titlu_exp = f"📦 {sub['nume']}  •  {nr_par_sub} parametri  •  {nr_cit_sub} citiri"

        with st.expander(titlu_exp, expanded=False):
            for nod in sub["noduri_nivel"]:
                _render_nod_parametri_si_grafice(
                    firma_id=firma_id,
                    masina_obj=masina_obj,
                    sub_nume=sub["nume"],
                    nod=nod,
                    masuratori_db=masuratori_db,
                    cfg=cfg,
                )
                st.markdown("---")

    # Randare popup activ (un singur @st.dialog la un moment dat)
    modal_state = st.session_state.get(K_MODAL)
    if isinstance(modal_state, dict):
        kind = modal_state.get("kind")
        if kind == "overlay":
            _dlg_grafic_suprapus(masina_obj=masina_obj, masuratori_db=masuratori_db, cfg=cfg)
        elif kind == "param":
            _dlg_parametru(
                firma_id=firma_id,
                masina_obj=masina_obj,
                nod_id=int(modal_state["nod_id"]),
                sub_nume=str(modal_state["sub_nume"]),
                nod_cale=str(modal_state["nod_cale"]),
                parametri_nod=list(modal_state.get("parametri") or []),
                parametru_initial=str(modal_state.get("parametru") or ""),
                cfg=cfg,
            )