# ------------------------------------------------------------------
# ------- utils/modul_parametri_subansambluri.py -------------------
# ------------------------------------------------------------------

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
import streamlit as st

from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import MasiniRepository
from repositories.masuratori_repository import MasuratoriRepository
from repositories.structura_masina_repository import StructuraMasinaRepository

NOTIFICARE_MODUL_COMUN = (
    "ℹ️ **Același modul de înregistrare:** Valorile introduse aici sau în pagina **Măsurători** "
    "folosesc același modul comun — actualizează parametrul pe subansamblu/subsubansamblu, "
    "reevaluează pragurile/scadențele, actualizează **Dashboard** și adaugă citirea în istoricul măsurătorilor."
)


def _parse_float_optional(raw_val: Any) -> float | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, (int, float)):
        return float(raw_val)
    s = str(raw_val).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _parse_date_sigur(val: Any, fallback: date) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if val:
        try:
            return date.fromisoformat(str(val)[:10])
        except ValueError:
            pass
    return fallback


def _colecteaza_parametri_masina(masina_id: int) -> list[dict[str, Any]]:
    """
    Întoarce toți parametrii definiți pe subansamblurile și subsubansamblurile utilajului,
    împreună cu calea ierarhică și evaluarea curentă a pragului.
    """
    arbore = StructuraMasinaRepository.get_structura_masina(int(masina_id)) or []
    lista: list[dict[str, Any]] = []

    for sub in arbore:
        sub_nume = str(sub.get("denumire") or "Subansamblu").strip()
        for pr in (sub.get("parametri") or []):
            item = dict(pr)
            item["subansamblu_nume"] = sub_nume
            item["cale_ierarhica"] = sub_nume
            lista.append(item)

        for ss in (sub.get("subsubansambluri") or []):
            ss_nume = str(ss.get("denumire") or "Subsubansamblu").strip()
            for pr in (ss.get("parametri") or []):
                item = dict(pr)
                item["subansamblu_nume"] = ss_nume
                item["cale_ierarhica"] = f"{sub_nume} → {ss_nume}"
                lista.append(item)

    return lista


def _invalideaza_toate_cache_legate() -> None:
    StructuraMasinaRepository.clear_cache()
    clear_mas = getattr(MasuratoriRepository.get_by_masina, "clear", None)
    if callable(clear_mas):
        try:
            clear_mas()
        except Exception:
            pass


def _salveaza_valoare_parametru_modul_comun(
    *,
    firma_id: int,
    masina_id: int,
    parametru: dict[str, Any],
    valoare_num_raw: str,
    valoare_text_raw: str,
    data_scadenta_noua: date,
    reseteaza_ciclu: bool,
    inregistreaza_in_istoric: bool,
) -> tuple[bool, str]:
    param_id = int(parametru["id"])
    val_num = _parse_float_optional(valoare_num_raw)
    val_txt = str(valoare_text_raw or "").strip()

    if val_num is None and not val_txt and not reseteaza_ciclu:
        return False, "Introdu o valoare numerică, o valoare text/stare sau bifează resetarea ciclului."

    val_txt_final = val_txt if val_num is None else (val_txt or "")

    StructuraMasinaRepository.actualizeaza_valoare_parametru(
        param_id,
        valoare_curenta=val_num,
        valoare_curenta_text=val_txt_final,
        data_scadenta=data_scadenta_noua,
        reseteaza_ciclu=reseteaza_ciclu,
    )

    if inregistreaza_in_istoric and val_num is not None:
        um_txt = str(parametru.get("unitate_masura") or "").strip() or "unit."
        sub_txt = str(parametru.get("cale_ierarhica") or parametru.get("subansamblu_nume") or "General").strip()
        param_nume = str(parametru.get("denumire_parametru") or "Parametru").strip()
        MasuratoriRepository.insert({
            "firma_id": int(firma_id),
            "masina_id": int(masina_id),
            "subansamblu": sub_txt,
            "parametru": param_nume,
            "valoare": float(val_num),
            "unitate_masura": um_txt,
            "data_masurare": datetime.now(),
        })

    _invalideaza_toate_cache_legate()

    # Recitim evaluarea actualizată pentru a informa utilizatorul imediat
    parametri_actualizati = _colecteaza_parametri_masina(masina_id)
    pr_nou = next((x for x in parametri_actualizati if int(x["id"]) == param_id), None)
    ev_nou = (pr_nou or {}).get("evaluare") or {}
    if ev_nou.get("declansat"):
        return (
            True,
            f"Salvat! Pragul a fost declanșat ({ev_nou.get('motiv')}) — sarcina preventivă: "
            f"**{parametru.get('sarcina_preventiva')}**.",
        )

    scad_ef = ev_nou.get("data_scadenta_efectiva")
    scad_info = f" • Scadență actualizată: **{scad_ef.isoformat()}**" if scad_ef else ""
    return True, f"Valoarea parametrului **{parametru.get('denumire_parametru')}** a fost salvată.{scad_info}"


def render_modul_inregistrare_parametri_subansambluri(
    *,
    context_locatie: str,
    firma_id_preset: int | None = None,
    masina_id_preset: int | None = None,
    key_prefix: str = "mod_param_comun",
    on_saved_callback=None,
) -> None:
    """
    Modul comun de înregistrare a valorilor parametrilor pe subansamblu / subsubansamblu,
    utilizat atât în `pages/masuratori.py`, cât și în `pages/de_facut.py` (De făcut & Teren).
    """
    st.markdown(f"#### 📏 Înregistrare Valori Parametri Subansambluri / Subsubansambluri ({context_locatie})")
    st.info(NOTIFICARE_MODUL_COMUN)

    firme_db = FirmeRepository.get_all() or []
    firme_map = {str(f["nume_firma"]): int(f["id"]) for f in firme_db if f.get("nume_firma")}
    if not firme_map:
        st.warning("⚠️ Nu există firme înregistrate.")
        return

    opt_firme = sorted(firme_map.keys(), key=lambda x: x.strip().lower())
    idx_firma = 0
    if firma_id_preset is not None:
        for i, nume_f in enumerate(opt_firme):
            if firme_map[nume_f] == int(firma_id_preset):
                idx_firma = i
                break

    col_f, col_m = st.columns(2)
    with col_f:
        sel_firma = st.selectbox(
            "Firmă",
            options=opt_firme,
            index=idx_firma,
            key=f"{key_prefix}_sel_firma",
        )
        firma_id = firme_map[sel_firma]

    masini_db = MasiniRepository.get_by_firma(firma_id) or []
    masini_map = {str(m["denumire"]): m for m in masini_db if m.get("denumire")}
    if not masini_map:
        st.info("Nu există utilaje înregistrate pentru firma selectată.")
        return

    opt_masini = list(masini_map.keys())
    idx_mas = 0
    if masina_id_preset is not None:
        for i, nume_m in enumerate(opt_masini):
            if int(masini_map[nume_m]["id"]) == int(masina_id_preset):
                idx_mas = i
                break

    with col_m:
        sel_masina = st.selectbox(
            "Utilaj / Mașină",
            options=opt_masini,
            index=idx_mas,
            key=f"{key_prefix}_sel_masina",
        )
        masina_obj = masini_map[sel_masina]
        masina_id = int(masina_obj["id"])

    parametri_masina = _colecteaza_parametri_masina(masina_id)
    if not parametri_masina:
        st.info(
            "Nu sunt încă definiți parametri pe subansambluri / subsubansambluri pentru acest utilaj. "
            "Îi poți adăuga în **Mașini → Subansambluri, Subsubansambluri, Piese & Parametri**."
        )
        return

    # Filtru opțional după subansamblu / subsubansamblu
    cai_disponibile = ["Toate subansamblurile / subsubansamblurile"] + list(
        dict.fromkeys(str(p.get("cale_ierarhica") or "") for p in parametri_masina if p.get("cale_ierarhica"))
    )
    cale_sel = st.selectbox(
        "Filtrează după Subansamblu / Subsubansamblu",
        options=cai_disponibile,
        key=f"{key_prefix}_filtru_cale_{masina_id}",
    )

    parametri_filtrati = (
        parametri_masina
        if cale_sel == "Toate subansamblurile / subsubansamblurile"
        else [p for p in parametri_masina if p.get("cale_ierarhica") == cale_sel]
    )

    def _eticheta_param(p: dict[str, Any]) -> str:
        ev = p.get("evaluare") or {}
        stare = "🚨 DECLANȘAT" if ev.get("declansat") else "✅ OK"
        um = f" {p['unitate_masura']}" if p.get("unitate_masura") else ""
        val_afis = (
            f"{float(p['valoare_curenta']):g}{um}"
            if p.get("valoare_curenta") is not None
            else (str(p.get("valoare_curenta_text") or "-") or "-")
        )
        return (
            f"[{stare}] {p.get('cale_ierarhica')} • {p.get('denumire_parametru')} "
            f"(Actual: {val_afis}) → {p.get('sarcina_preventiva')}"
        )

    etichete_map = {_eticheta_param(p): p for p in parametri_filtrati}
    sel_eticheta = st.selectbox(
        "Alege parametrul de actualizat",
        options=list(etichete_map.keys()),
        key=f"{key_prefix}_sel_param_{masina_id}",
    )
    pr_activ = etichete_map[sel_eticheta]
    pr_id = int(pr_activ["id"])
    ev_activ = pr_activ.get("evaluare") or {}
    scad_curenta = _parse_date_sigur(
        ev_activ.get("data_scadenta_efectiva") or pr_activ.get("data_scadenta"),
        date.today() + timedelta(days=int(pr_activ.get("interval_zile") or 30)),
    )
    um_label = f" ({pr_activ['unitate_masura']})" if pr_activ.get("unitate_masura") else ""

    st.caption(
        f"Regulă: **{pr_activ.get('operator_prag')}** | "
        f"Prag min: `{pr_activ.get('prag_min') if pr_activ.get('prag_min') is not None else '-'}` | "
        f"Prag max: `{pr_activ.get('prag_max') if pr_activ.get('prag_max') is not None else '-'}` | "
        f"Status actual: **{ev_activ.get('motiv') or '-'}**"
    )

    with st.form(f"{key_prefix}_form_{masina_id}_{pr_id}", clear_on_submit=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            val_num_input = st.text_input(
                f"Valoare măsurată / cumulată{um_label}",
                value="" if pr_activ.get("valoare_curenta") is None else f"{float(pr_activ['valoare_curenta']):g}",
            )
        with c2:
            val_txt_input = st.text_input(
                "Valoare text / stare",
                value=str(pr_activ.get("valoare_curenta_text") or ""),
            )
        with c3:
            scad_input = st.date_input(
                "Data scadență estimată / limită",
                value=scad_curenta,
            )

        c4, c5 = st.columns(2)
        with c4:
            reseteaza_chk = st.checkbox(
                "🔄 Resetează ciclul (sarcina preventivă a fost efectuată azi)",
                value=False,
            )
        with c5:
            inregistreaza_ist_chk = st.checkbox(
                "📈 Adaugă și în istoricul / graficul din Măsurători",
                value=True,
            )

        if st.form_submit_button("💾 Salvează Valoarea Parametrului", type="primary"):
            ok, mesaj = _salveaza_valoare_parametru_modul_comun(
                firma_id=firma_id,
                masina_id=masina_id,
                parametru=pr_activ,
                valoare_num_raw=val_num_input,
                valoare_text_raw=val_txt_input,
                data_scadenta_noua=scad_input,
                reseteaza_ciclu=reseteaza_chk,
                inregistreaza_in_istoric=inregistreaza_ist_chk,
            )
            if ok:
                st.success(f"✅ {mesaj}")
                if callable(on_saved_callback):
                    on_saved_callback()
                st.rerun()
            else:
                st.warning(f"⚠️ {mesaj}")