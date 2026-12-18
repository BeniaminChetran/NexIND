# ------------------------------------------------
# --- pages/dashboard.py (Indicatori & Analiză) -
# ----------------- (Optimizat) ------------------
# ------------------------------------------------

from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import streamlit as st

from config import db_cursor
from repositories.structura_masina_repository import StructuraMasinaRepository

SQL_NU_ESTE_INCHISA_STARE_FINALA = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(stare_finala, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""

SQL_NU_ESTE_INCHISA_MASINI_ALIAS = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(m.stare, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""

SQL_NU_ESTE_INCHISA_MASINI = """
    LOWER(
        TRANSLATE(
            TRIM(COALESCE(stare, '')),
            'ăâîșțĂÂÎȘȚ',
            'aaistAAIST'
        )
    ) NOT LIKE '%%inchis%%'
"""


def _safe_float(val: object, default: float = 0.0) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_date_sigur(val: object, fallback: date) -> date:
    if isinstance(val, date):
        return val
    if val:
        try:
            return date.fromisoformat(str(val)[:10])
        except ValueError:
            pass
    return fallback


@st.cache_data(ttl=120, show_spinner=False)
def incarca_date_dashboard():
    with db_cursor() as c:
        c.execute(f"""
            SELECT
                COUNT(*) AS interventii,
                COALESCE(SUM(durata), 0) AS minute,
                COUNT(DISTINCT NULLIF(TRIM(firma), '')) AS clienti,
                COUNT(DISTINCT NULLIF(TRIM(masina), '')) AS utilaje,
                COUNT(*) FILTER (
                    WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                      AND stare_finala = 'Oprită / Necesar piese'
                ) AS utilaje_oprite,
                COUNT(*) FILTER (
                    WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
                      AND LOWER(COALESCE(stare_finala, '')) LIKE '%%supraveghere%%'
                ) AS utilaje_supraveghere
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND data_creare >= DATE_TRUNC('month', CURRENT_DATE)
              AND data_creare < (DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month')
        """)
        kpi_res = dict(c.fetchone() or {})

        c.execute(f"""
            SELECT
                COUNT(*) AS total_masini_rep,
                COUNT(*) FILTER (
                    WHERE LOWER(COALESCE(stare_finala, '')) LIKE 'funcțional%%'
                       OR LOWER(COALESCE(stare_finala, '')) LIKE 'functional%%'
                ) AS reusite_masini_rep
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
        """)
        masini_rep_res = dict(c.fetchone() or {})

        try:
            c.execute("""
                SELECT
                    COUNT(*) AS total_el_rep,
                    COUNT(*) FILTER (
                        WHERE LOWER(COALESCE(stare_finala, '')) IN ('funcțional', 'functional')
                    ) AS reusite_el_rep
                FROM reparatii_electronice
            """)
            el_rep_res = dict(c.fetchone() or {})
        except Exception:
            el_rep_res = {"total_el_rep": 0, "reusite_el_rep": 0}

        c.execute(f"""
            SELECT defect, COUNT(*) AS aparitii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND defect IS NOT NULL AND TRIM(defect) <> ''
            GROUP BY defect
            ORDER BY aparitii DESC
            LIMIT 10
        """)
        top_def = [dict(r) for r in (c.fetchall() or [])]

        c.execute(f"""
            SELECT firma, COUNT(*) AS interventii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND firma IS NOT NULL AND TRIM(firma) <> ''
            GROUP BY firma
            ORDER BY interventii DESC
            LIMIT 10
        """)
        top_cli = [dict(r) for r in (c.fetchall() or [])]

        c.execute(f"""
            SELECT masina, COUNT(*) AS interventii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND masina IS NOT NULL AND TRIM(masina) <> ''
            GROUP BY masina
            ORDER BY interventii DESC
            LIMIT 10
        """)
        top_ut = [dict(r) for r in (c.fetchall() or [])]

    return kpi_res, masini_rep_res, el_rep_res, top_def, top_cli, top_ut


@st.cache_data(ttl=120, show_spinner=False)
def incarca_memento_intretinere(zile_inainte: int = 14) -> list[dict]:
    zile = max(0, int(zile_inainte))
    try:
        with db_cursor() as c:
            c.execute(f"""
                SELECT
                    m.id,
                    COALESCE(NULLIF(TRIM(f.nume_firma), ''), 'Fără firmă') AS firma,
                    m.denumire AS utilaj,
                    m.data_intretinere::date AS data_scadenta,
                    (m.data_intretinere::date - CURRENT_DATE) AS zile_ramase
                FROM masini m
                LEFT JOIN firme f ON f.id = m.firma_id
                WHERE COALESCE(m.fara_intretinere, FALSE) = FALSE
                  AND {SQL_NU_ESTE_INCHISA_MASINI_ALIAS}
                  AND m.data_intretinere IS NOT NULL
                  AND m.data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                ORDER BY m.data_intretinere::date ASC, firma ASC, m.denumire ASC
            """, (zile,))
            return [dict(r) for r in (c.fetchall() or [])]
    except Exception:
        try:
            with db_cursor() as c:
                c.execute(f"""
                    SELECT
                        id,
                        'Fără firmă' AS firma,
                        denumire AS utilaj,
                        data_intretinere::date AS data_scadenta,
                        (data_intretinere::date - CURRENT_DATE) AS zile_ramase
                    FROM masini
                    WHERE COALESCE(fara_intretinere, FALSE) = FALSE
                      AND {SQL_NU_ESTE_INCHISA_MASINI}
                      AND data_intretinere IS NOT NULL
                      AND data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY data_intretinere::date ASC, denumire ASC
                """, (zile,))
                return [dict(r) for r in (c.fetchall() or [])]
        except Exception:
            with db_cursor() as c:
                c.execute("""
                    SELECT
                        id,
                        'Fără firmă' AS firma,
                        denumire AS utilaj,
                        data_intretinere::date AS data_scadenta,
                        (data_intretinere::date - CURRENT_DATE) AS zile_ramase
                    FROM masini
                    WHERE COALESCE(fara_intretinere, FALSE) = FALSE
                      AND data_intretinere IS NOT NULL
                      AND data_intretinere::date <= (CURRENT_DATE + make_interval(days => %s))
                    ORDER BY data_intretinere::date ASC, denumire ASC
                """, (zile,))
                return [dict(r) for r in (c.fetchall() or [])]


@st.cache_data(ttl=120, show_spinner=False)
def incarca_defecte_recurente(zile_inainte: int = 180) -> list[dict]:
    zile = max(1, int(zile_inainte))
    with db_cursor() as c:
        c.execute(f"""
            SELECT
                COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă') AS firma,
                COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat') AS masina,
                TRIM(defect) AS defect,
                COUNT(*) AS repetitii
            FROM reparatii
            WHERE {SQL_NU_ESTE_INCHISA_STARE_FINALA}
              AND defect IS NOT NULL
              AND TRIM(defect) <> ''
              AND data_creare >= (CURRENT_DATE - make_interval(days => %s))
            GROUP BY
                COALESCE(NULLIF(TRIM(firma), ''), 'Fără firmă'),
                COALESCE(NULLIF(TRIM(masina), ''), 'Utilaj nespecificat'),
                TRIM(defect)
            HAVING COUNT(*) >= 3
            ORDER BY repetitii DESC, firma ASC, masina ASC
            LIMIT 50
        """, (zile,))
        return [dict(r) for r in (c.fetchall() or [])]


def _goleste_cache_analiza():
    for fn in (incarca_date_dashboard, incarca_memento_intretinere, incarca_defecte_recurente):
        try:
            fn.clear()
        except Exception:
            pass
    StructuraMasinaRepository.clear_cache()


def _reprogrameaza_intretinere_db(item: dict, noua_data: date):
    if item.get("sursa") == "masina":
        masina_id = int(item["masina_id"])
        zile_dif = max(0, (noua_data - date.today()).days)
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini
                SET data_intretinere = %s,
                    fara_intretinere = FALSE,
                    interval_intretinere_zile = CASE
                        WHEN COALESCE(interval_intretinere_zile, 0) > 0 THEN interval_intretinere_zile
                        ELSE %s
                    END
                WHERE id = %s
                """,
                (noua_data, zile_dif, masina_id),
            )
    else:
        param_id = int(item["parametru_id"])
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini_subansamblu_parametri
                SET data_scadenta = %s,
                    activ = TRUE
                WHERE id = %s
                """,
                (noua_data, param_id),
            )


def _anuleaza_intretinere_db(item: dict):
    if item.get("sursa") == "masina":
        masina_id = int(item["masina_id"])
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini
                SET fara_intretinere = TRUE,
                    data_intretinere = NULL
                WHERE id = %s
                """,
                (masina_id,),
            )
    else:
        param_id = int(item["parametru_id"])
        with db_cursor() as c:
            c.execute(
                """
                UPDATE masini_subansamblu_parametri
                SET activ = FALSE
                WHERE id = %s
                """,
                (param_id,),
            )


@st.dialog("🗓️ Reprogramare / Anulare Întreținere")
def _dialog_reprogramare_intretinere(item: dict):
    st.markdown(f"**Firmă:** {item.get('firma') or 'Fără firmă'}")
    st.markdown(f"**Utilaj / Mașină:** {item.get('utilaj') or '-'}")
    if item.get("subansamblu_piesa") and item.get("subansamblu_piesa") != "-":
        st.markdown(f"**Subansamblu / Piesă:** {item.get('subansamblu_piesa')}")
    st.markdown(f"**Sarcină / Motiv:** {item.get('sarcina_motiv') or '-'}")

    data_curenta = _parse_date_sigur(item.get("data_scadenta"), date.today() + timedelta(days=7))
    noua_data = st.date_input(
        "Alege noua dată de întreținere",
        value=data_curenta if data_curenta >= date.today() else date.today() + timedelta(days=7),
        key="dash_popup_noua_data_intretinere",
    )

    col_salveaza, col_anuleaza = st.columns(2)
    with col_salveaza:
        if st.button("💾 Salvează noua dată", type="primary", use_container_width=True, key="dash_popup_btn_salveaza"):
            _reprogrameaza_intretinere_db(item, noua_data)
            _goleste_cache_analiza()
            st.session_state["dash_reprog_feedback"] = (
                "success",
                f"✅ Întreținerea pentru **{item.get('utilaj')}** a fost reprogramată la **{noua_data.isoformat()}**.",
            )
            st.session_state.pop("dash_item_reprogramare", None)
            st.rerun()

    with col_anuleaza:
        if st.button("🚫 Anulează întreținerea", use_container_width=True, key="dash_popup_btn_anuleaza"):
            _anuleaza_intretinere_db(item)
            _goleste_cache_analiza()
            st.session_state["dash_reprog_feedback"] = (
                "warning",
                f"🚫 Întreținerea pentru **{item.get('utilaj')}** a fost anulată.",
            )
            st.session_state.pop("dash_item_reprogramare", None)
            st.rerun()


def render_dashboard():
    col_title, col_refresh = st.columns([5.2, 0.8], vertical_alignment="center")
    with col_title:
        st.title("📊 Indicatori & Analiză")
    with col_refresh:
        st.button(
            "🔄",
            help="Reîmprospătează indicatorii",
            use_container_width=True,
            key="btn_dash_refresh_unic",
            on_click=_goleste_cache_analiza,
        )

    feedback = st.session_state.pop("dash_reprog_feedback", None)
    if feedback:
        nivel, msg = feedback
        if nivel == "success":
            st.success(msg)
        else:
            st.warning(msg)

    kpi_res, masini_rep_res, el_rep_res, top_def, top_cli, top_ut = incarca_date_dashboard()

    interventii_luna = int(kpi_res.get("interventii") or 0)
    ore_lucrate = round(_safe_float(kpi_res.get("minute"), 0.0) / 60.0, 1)
    clienti_activi = int(kpi_res.get("clienti") or 0)
    utilaje_active = int(kpi_res.get("utilaje") or 0)
    utilaje_oprite = int(kpi_res.get("utilaje_oprite") or 0)
    utilaje_supr = int(kpi_res.get("utilaje_supraveghere") or 0)

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("🔧 Intervenții lună", interventii_luna)
    c2.metric("⏱ Ore lucrate", ore_lucrate)
    c3.metric("🏢 Clienți activi", clienti_activi)
    c4.metric("⚙️ Utilaje active", utilaje_active)
    c5.metric("🚨 Oprite", utilaje_oprite)
    c6.metric("👀 Supraveghere", utilaje_supr)

    reusite_masini = int(masini_rep_res.get("reusite_masini_rep") or 0)
    total_masini = int(masini_rep_res.get("total_masini_rep") or 0)
    pct_masini = f"{round((reusite_masini / total_masini) * 100)}%" if total_masini > 0 else "0%"

    reusite_el = int(el_rep_res.get("reusite_el_rep") or 0)
    total_el = int(el_rep_res.get("total_el_rep") or 0)
    pct_el = f"{round((reusite_el / total_el) * 100)}%" if total_el > 0 else "0%"

    m_r1, m_r2 = st.columns(2)
    m_r1.metric("⚙️ Reparații Mașini Reușite", f"{reusite_masini} / {total_masini}", delta=pct_masini)
    m_r2.metric("⚡ Reparații Electronice Reușite", f"{reusite_el} / {total_el}", delta=pct_el)

    st.markdown("---")
    with st.expander("📅 Întrețineri & Sarcini Preventive Scadente", expanded=False):
        col_z, col_custom, col_info = st.columns([1.3, 1.5, 2.2], vertical_alignment="bottom")
        with col_z:
            zile_avans = st.selectbox(
                "Perioadă scadență:",
                options=[3, 7, 14, 21, 30, 60, 90],
                index=2,
                format_func=lambda x: f"Următoarele {x} zile",
                key="dash_memento_intretinere_zile",
            )
        with col_custom:
            pana_la_data = st.date_input(
                "Sau până la data de:",
                value=date.today() + timedelta(days=zile_avans),
                key="dash_memento_data_limita",
            )

        zile_efective = max(0, (pana_la_data - date.today()).days)
        alerta_rows = incarca_memento_intretinere(zile_efective)
        sarcini_preventive_rows = StructuraMasinaRepository.get_scadente_preventive_perioada(
            zile_inainte=zile_efective,
            data_end=pana_la_data,
        )

        total_scadente = len(alerta_rows) + len(sarcini_preventive_rows)
        with col_info:
            if total_scadente:
                st.warning(
                    f"⏰ **{total_scadente}** scadențe până la **{pana_la_data.isoformat()}** "
                    f"({len(alerta_rows)} revizii utilaje + {len(sarcini_preventive_rows)} sarcini subansambluri/parametri)."
                )
            else:
                st.success(f"✅ Nicio întreținere sau sarcină preventivă scadentă până la **{pana_la_data.isoformat()}**.")

        if total_scadente:
            randuri_combinate = []
            items_selectabile: dict[str, dict] = {}

            for idx, r in enumerate(alerta_rows):
                item = {
                    "sursa": "masina",
                    "masina_id": int(r["id"]),
                    "firma": r.get("firma") or "Fără firmă",
                    "utilaj": r.get("utilaj") or "",
                    "subansamblu_piesa": "-",
                    "sarcina_motiv": "Întreținere periodică utilaj",
                    "data_scadenta": r.get("data_scadenta"),
                    "zile_ramase": int(r.get("zile_ramase") or 0),
                }
                randuri_combinate.append({
                    "Tip": "🔧 Revizie generală utilaj",
                    "Firmă": item["firma"],
                    "Utilaj": item["utilaj"],
                    "Subansamblu / Piesă": item["subansamblu_piesa"],
                    "Sarcină / Motiv": item["sarcina_motiv"],
                    "Scadență": str(item["data_scadenta"] or ""),
                    "Zile": item["zile_ramase"],
                })
                eticheta = f"🔧 {item['utilaj']} ({item['firma']}) — Scadență: {item['data_scadenta']} [#{idx + 1}]"
                items_selectabile[eticheta] = item

            for idx, sp in enumerate(sarcini_preventive_rows):
                sub_piesa = sp.get("subansamblu_cale") or "-"
                if sp.get("piesa_asociata"):
                    sub_piesa += f" • Piesă: {sp['piesa_asociata']}"
                prefix_alerta = "🚨 " if sp.get("declansat") else "📅 "
                item = {
                    "sursa": "parametru",
                    "parametru_id": int(sp["parametru_id"]),
                    "masina_id": int(sp["masina_id"]),
                    "firma": sp.get("firma") or "Fără firmă",
                    "utilaj": sp.get("utilaj") or "",
                    "subansamblu_piesa": sub_piesa,
                    "sarcina_motiv": f"{sp.get('sarcina_preventiva')} ({sp.get('motiv')})",
                    "data_scadenta": sp.get("data_scadenta"),
                    "zile_ramase": int(sp.get("zile_ramase") or 0),
                }
                randuri_combinate.append({
                    "Tip": f"{prefix_alerta}Mentenanță preventivă",
                    "Firmă": item["firma"],
                    "Utilaj": item["utilaj"],
                    "Subansamblu / Piesă": item["subansamblu_piesa"],
                    "Sarcină / Motiv": item["sarcina_motiv"],
                    "Scadență": str(item["data_scadenta"] or ""),
                    "Zile": item["zile_ramase"],
                })
                eticheta = (
                    f"{prefix_alerta}{item['utilaj']} ({item['firma']}) • {item['sarcina_motiv']} "
                    f"— Scadență: {item['data_scadenta']} [P#{idx + 1}]"
                )
                items_selectabile[eticheta] = item

            randuri_combinate.sort(key=lambda x: (x["Zile"], x["Firmă"], x["Utilaj"]))
            st.dataframe(
                pd.DataFrame(randuri_combinate),
                hide_index=True,
                use_container_width=True,
            )

            st.markdown("**Selectează mașina / întreținerea din listă și reprogramează sau anulează**")
            col_sel, col_btn = st.columns([3.8, 1.4], vertical_alignment="bottom")
            with col_sel:
                eticheta_aleasa = st.selectbox(
                    "Mașină / Întreținere",
                    options=list(items_selectabile.keys()),
                    key="dash_select_masina_reprogramare",
                )
            with col_btn:
                if st.button("🗓️ Reprogramează", type="primary", use_container_width=True, key="dash_btn_deschide_popup_reprog"):
                    st.session_state["dash_item_reprogramare"] = items_selectabile[eticheta_aleasa]

    if st.session_state.get("dash_item_reprogramare"):
        _dialog_reprogramare_intretinere(st.session_state["dash_item_reprogramare"])

    st.markdown("---")
    st.subheader("⚠️ Defecte Recurente")
    f_col1, f_col2, f_col3 = st.columns(3)
    with f_col1:
        zile_defecte = st.selectbox(
            "Perioadă:",
            options=[30, 60, 90, 180, 365, 730, 1095],
            index=3,
            format_func=lambda x: f"Ultimele {x} zile",
            key="dash_defecte_recurente_zile",
        )
    def_rec_toate = incarca_defecte_recurente(zile_defecte)
    firme_disp = ["Toate firmele"] + sorted({d["firma"] for d in def_rec_toate if d.get("firma")})
    with f_col2:
        firma_sel = st.selectbox("Firmă:", options=firme_disp, key="dash_defecte_recurente_firma")
    masini_disp = ["Toate mașinile"] + sorted({
        d["masina"]
        for d in def_rec_toate
        if d.get("masina") and (firma_sel == "Toate firmele" or d.get("firma") == firma_sel)
    })
    with f_col3:
        masina_sel = st.selectbox("Mașină:", options=masini_disp, key="dash_defecte_recurente_masina")

    def_rec_filtrate = [
        d
        for d in def_rec_toate
        if (firma_sel == "Toate firmele" or d.get("firma") == firma_sel)
        and (masina_sel == "Toate mașinile" or d.get("masina") == masina_sel)
    ]
    if def_rec_filtrate:
        for d in def_rec_filtrate:
            st.warning(
                f"⚠️ **{d['firma']} — {d['masina']}** \n"
                f"Defect: {d['defect']} • Apariții: **{d['repetitii']}**"
            )
    else:
        st.success(f"Nu există defecte recurente în ultimele {zile_defecte} zile pentru filtrele selectate.")

    st.markdown("---")
    if top_def:
        fig_defecte = px.bar(pd.DataFrame(top_def), x="aparitii", y="defect", orientation="h", title="Top 10 Defecte")
        st.plotly_chart(fig_defecte, use_container_width=True, key="grafic_top_defecte_dashboard")

    col1, col2 = st.columns(2)
    with col1:
        if top_cli:
            fig_clienti = px.bar(
                pd.DataFrame(top_cli),
                x="interventii",
                y="firma",
                orientation="h",
                title="Top Clienți după număr intervenții",
            )
            st.plotly_chart(fig_clienti, use_container_width=True, key="grafic_top_clienti_dashboard")
    with col2:
        if top_ut:
            fig_utilaje = px.bar(
                pd.DataFrame(top_ut),
                x="masina",
                y="interventii",
                title="Top Utilaje după număr intervenții",
            )
            st.plotly_chart(fig_utilaje, use_container_width=True, key="grafic_top_utilaje_dashboard")
