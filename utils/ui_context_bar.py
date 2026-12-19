# ------------------------------------------
# ------- utils/ui_context_bar.py ----------
# ------------------------------------------

from __future__ import annotations

import html
import streamlit as st

from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from utils.context_selectie import (
    get_context_activ,
    init_context_selectie,
    reseteaza_context_selectie,
    seteaza_context_selectie,
    sorteaza_firme_alfabetic,
    sorteaza_masini_alfabetic,
)


@st.cache_data(ttl=120, show_spinner=False)
def _incarca_firme_si_masini_ctx() -> tuple[list[dict], list[dict]]:
    firme = sorteaza_firme_alfabetic(FirmeRepository.get_all() or [])
    masini = sorteaza_masini_alfabetic(MasiniRepository.get_all() or [])
    return firme, masini


@st.dialog("🎯 Context de lucru: Firmă & Mașină")
def _dialog_selecteaza_context() -> None:
    firme, masini = _incarca_firme_si_masini_ctx()
    ctx_f, _, ctx_m, _, _ = get_context_activ()

    firme_map = {
        str(f.get("nume_firma") or "").strip(): f.get("id")
        for f in firme
        if str(f.get("nume_firma") or "").strip()
    }
    opt_firme = ["Toate firmele"] + list(firme_map.keys())
    idx_f = opt_firme.index(ctx_f) if ctx_f in opt_firme else 0

    sel_f = st.selectbox("Firmă / Client", options=opt_firme, index=idx_f, key="dlg_ctx_firma")
    fid_sel = firme_map.get(sel_f)

    masini_filtrate = [
        m for m in masini
        if str(m.get("denumire") or "").strip()
        and (fid_sel is None or m.get("firma_id") == fid_sel)
    ]
    masini_map = {
        str(m.get("denumire") or "").strip(): m.get("id")
        for m in masini_filtrate
    }
    opt_masini = ["Toate utilajele"] + list(masini_map.keys())
    idx_m = opt_masini.index(ctx_m) if ctx_m in opt_masini else 0

    sel_m = st.selectbox("Mașină / Utilaj", options=opt_masini, index=idx_m, key="dlg_ctx_masina")
    mid_sel = masini_map.get(sel_m)

    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button("✅ Aplică", type="primary", use_container_width=True, key="dlg_ctx_apply"):
            seteaza_context_selectie(
                firma=sel_f,
                masina=sel_m,
                firma_id=fid_sel,
                masina_id=mid_sel,
            )
            st.rerun()
    with c2:
        if st.button("🧹 Doar firma", use_container_width=True, key="dlg_ctx_clear_m"):
            seteaza_context_selectie(
                firma=sel_f,
                masina="Toate utilajele",
                firma_id=fid_sel,
                masina_id=None,
            )
            st.rerun()
    with c3:
        if st.button("🔄 Resetează tot", use_container_width=True, key="dlg_ctx_reset"):
            reseteaza_context_selectie(doar_masina=False)
            st.rerun()


def render_bara_context_global() -> None:
    init_context_selectie()
    ctx_f, _, ctx_m, _, _ = get_context_activ()

    label_f = html.escape(ctx_f or "Toate firmele")
    label_m = html.escape(ctx_m or "Toate utilajele")

    st.markdown(
        """
        <style>
            .nexind-ctx-text {
                font-size: clamp(1.15rem, 1.6vw, 1.55rem);
                font-weight: 600;
                line-height: 1.3;
                letter-spacing: -0.01em;
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: 0.45rem;
                padding: 0.15rem 0;
            }
            .nexind-ctx-label {
                opacity: 0.78;
                font-weight: 500;
            }
            .nexind-ctx-chip {
                padding: 0.12rem 0.55rem;
                border-radius: 0.45rem;
                background: rgba(128, 128, 128, 0.16);
                border: 1px solid rgba(128, 128, 128, 0.25);
            }
            .nexind-ctx-sep {
                opacity: 0.55;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        c1, c2, c3 = st.columns([4.0, 1.3, 1.2], vertical_alignment="center")
        with c1:
            st.markdown(
                f'<div class="nexind-ctx-text">'
                f'<span class="nexind-ctx-label">Context activ:</span>'
                f'<span class="nexind-ctx-chip">🏢 {label_f}</span>'
                f'<span class="nexind-ctx-sep">•</span>'
                f'<span class="nexind-ctx-chip">⚙️ {label_m}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
        with c2:
            if st.button("🎯 Schimbă context", use_container_width=True, key="btn_global_ctx_open"):
                _dialog_selecteaza_context()
        with c3:
            if (ctx_f or ctx_m) and st.button(
                "✖ Încheie",
                use_container_width=True,
                key="btn_global_ctx_end",
            ):
                reseteaza_context_selectie(doar_masina=False)
                st.rerun()