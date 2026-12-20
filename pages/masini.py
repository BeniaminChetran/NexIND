# ----------------------------------
# -------pages/masini.py------------
# ----------------------------------

from datetime import date, timedelta
import streamlit as st

import config
from repositories.alarme_masini_repository import (
    AlarmeMasiniRepository,
    SEVERITATI_ALARMA_AUTO,
    STARI_ALARMA_AUTO,
)
from repositories.audit_masina_repository import (
    AuditMasinaRepository,
    extrage_lista_linii_hash,
)
from repositories.autovehicule_repository import (
    AutovehiculeRepository,
    TARI_AUTO_FRECVENTE,
)
from repositories.firme_repository import FirmeRepository
from repositories.masini_repository import (
    ALL_SISTEME_DEFAULT,
    CATEGORII_DOCUMENTE_MASINA,
    EXTENSII_PERMISE_MASINA,
    MasiniRepository,
)
from repositories.piese_repository import PieseRepository
from repositories.structura_masina_repository import (
    OPERATORI_PRAG_PARAMETRU,
    TIPURI_PARAMETRU_SUBANSAMBLU,
    StructuraMasinaRepository,
)
from utils.sectiune_masina_cmms import render_sectiune_cmms_masina
from utils.context_selectie import get_context_activ

OPT_FRECVENTE = tuple(
    getattr(config, "OPT_FRECVENTE_INTRETINERE", ("Lunară", "Trimestrială", "Semestrială", "Anuală"))
)
FRECVENTA_IMPLICITA = getattr(
    config,
    "FRECVENTA_IMPLICITA",
    OPT_FRECVENTE[1] if len(OPT_FRECVENTE) > 1 else OPT_FRECVENTE[0],
)
INTERVAL_IMPLICIT_ZILE = int(getattr(config, "INTERVAL_IMPLICIT_ZILE", 90))
PAS_INTERVAL_ZILE = int(getattr(config, "PAS_INTERVAL_ZILE", 15))
PLACEHOLDER_FIRMA = getattr(config, "PLACEHOLDER_FIRMA", "-- Alege firma --")
MAX_DOC_SIZE_MB = int(getattr(config, "MAX_DOC_SIZE_MB", 25))
CATEGORII_DOCUMENTE = tuple(
    getattr(config, "OPT_CATEGORII_DOCUMENTE_MASINA", CATEGORII_DOCUMENTE_MASINA)
)
EXTENSII_PERMISE = tuple(
    getattr(config, "EXTENSII_PERMISE_MASINA", EXTENSII_PERMISE_MASINA)
)


def _este_modul_deblocat() -> bool:
    for cheie in (
        "sistem_admin_deblocat",
        "admin_deblocat",
        "deblocat_sistem_admin",
        "admin_unlocked",
        "is_unlocked",
    ):
        if bool(st.session_state.get(cheie)):
            return True
    return False


def _parse_date_sigur(val, fallback: date) -> date:
    if isinstance(val, date):
        return val
    if val:
        try:
            return date.fromisoformat(str(val)[:10])
        except ValueError:
            pass
    return fallback


def _are_valoare_data(val) -> bool:
    if val is None:
        return False
    if isinstance(val, date):
        return True
    return str(val).strip() != ""


def _formateaza_marime(marime_bytes: int | None) -> str:
    val = float(marime_bytes or 0)
    if val < 1024:
        return f"{int(val)} B"
    if val < 1024 * 1024:
        return f"{val / 1024:.1f} KB"
    return f"{val / (1024 * 1024):.2f} MB"


def _parse_float_optional(raw_txt: str) -> float | None:
    s = str(raw_txt or "").strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _invalideaza_cache_masini(firma_id: int | None = None):
    if hasattr(MasiniRepository, "get_all") and hasattr(MasiniRepository.get_all, "clear"):
        MasiniRepository.get_all.clear()

    if hasattr(MasiniRepository, "get_by_firma") and hasattr(MasiniRepository.get_by_firma, "clear"):
        if firma_id is not None:
            try:
                MasiniRepository.get_by_firma.clear(int(firma_id))
                return
            except TypeError:
                pass
        MasiniRepository.get_by_firma.clear()


def _construieste_payload_masina(
    *,
    firma_id: int,
    denumire: str,
    tip_masina: str,
    serie: str,
    tip_intretinere: str,
    fara_intretinere: bool,
    interval_zile: int,
    data_intretinere: date | None,
    ultima_intretinere: date | None = None,
    include_sisteme: bool = False,
) -> dict:
    este_fara = bool(fara_intretinere)
    interval_curat = 0 if este_fara else max(0, int(interval_zile or 0))
    data_urmatoare = None if este_fara else data_intretinere

    payload = {
        "firma_id": int(firma_id),
        "denumire": denumire.strip(),
        "tip_masina": (tip_masina or "").strip(),
        "serie": (serie or "").strip(),
        "tip_intretinere": tip_intretinere,
        "data_intretinere": data_urmatoare,
        "fara_intretinere": este_fara,
        "interval_intretinere_zile": interval_curat,
        "ultima_intretinere": ultima_intretinere,
    }
    if include_sisteme:
        payload["sisteme_active"] = ALL_SISTEME_DEFAULT
    return payload


def _salveaza_masina_noua_cb(firma_id: int):
    denumire = (st.session_state.get("nou_den") or "").strip()
    if not denumire:
        st.session_state["masini_feedback"] = ("error", "⚠️ Completează denumirea mașinii.")
        return

    este_auto = bool(st.session_state.get("masini_chk_auto_nou", False))
    este_fara = bool(st.session_state.get("masini_chk_fara_intretinere_nou", False))
    tip_int = st.session_state.get("nou_tip_int", FRECVENTA_IMPLICITA)
    interval_zile = int(st.session_state.get("nou_interval_zile", INTERVAL_IMPLICIT_ZILE) or 0)
    data_urm = st.session_state.get("nou_data_int")

    payload = _construieste_payload_masina(
        firma_id=firma_id,
        denumire=denumire,
        tip_masina=st.session_state.get("nou_tip_masina", ""),
        serie=st.session_state.get("nou_serie", ""),
        tip_intretinere=tip_int,
        fara_intretinere=este_fara,
        interval_zile=interval_zile,
        data_intretinere=data_urm,
        include_sisteme=True,
    )

    try:
        inserat = MasiniRepository.insert(payload)
        masina_noua_id = None
        if isinstance(inserat, dict) and inserat.get("id") is not None:
            masina_noua_id = int(inserat["id"])
        else:
            toate_f = MasiniRepository.get_by_firma(firma_id) or []
            for item in toate_f:
                if str(item.get("denumire") or "").strip() == denumire:
                    masina_noua_id = int(item["id"])
                    break

        if este_auto and masina_noua_id is not None:
            AutovehiculeRepository.salveaza_profil(
                masina_id=masina_noua_id,
                firma_id=firma_id,
                este_auto=True,
            )
            AutovehiculeRepository.asigura_subansambluri_auto(firma_id, masina_noua_id)

        _invalideaza_cache_masini(firma_id)
        msg_extra = " (marcată **Auto** cu subansamblurile standard create)" if este_auto else ""
        st.session_state["masini_feedback"] = ("success", f"✅ Mașina **{denumire}** a fost adăugată{msg_extra}.")
        st.session_state["nou_den"] = ""
        st.session_state["nou_tip_masina"] = ""
        st.session_state["nou_serie"] = ""
        st.session_state["nou_tip_int"] = FRECVENTA_IMPLICITA
        st.session_state["nou_interval_zile"] = INTERVAL_IMPLICIT_ZILE
        st.session_state["nou_data_int"] = date.today() + timedelta(days=INTERVAL_IMPLICIT_ZILE)
        st.session_state["masini_chk_auto_nou"] = False
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la adăugare: {exc}")


def _actualizeaza_masina_cb(masina_id: int, firma_id: int, ultima_are_valoare: bool):
    key_prefix = f"m_{firma_id}_{masina_id}"
    denumire = (st.session_state.get(f"{key_prefix}_den") or "").strip()
    if not denumire:
        st.session_state["masini_feedback"] = ("error", "⚠️ Denumirea mașinii nu poate fi goală.")
        return

    este_fara = bool(st.session_state.get(f"chk_fara_int_edit_{firma_id}_{masina_id}", False))
    interval_val = int(st.session_state.get(f"{key_prefix}_interval", INTERVAL_IMPLICIT_ZILE) or 0)
    ultima_val = st.session_state.get(f"{key_prefix}_ultima")
    data_urm_val = st.session_state.get(f"{key_prefix}_data_urm")

    payload_update = _construieste_payload_masina(
        firma_id=firma_id,
        denumire=denumire,
        tip_masina=st.session_state.get(f"{key_prefix}_tip", ""),
        serie=st.session_state.get(f"{key_prefix}_serie", ""),
        tip_intretinere=st.session_state.get(f"{key_prefix}_frec", FRECVENTA_IMPLICITA),
        fara_intretinere=este_fara,
        interval_zile=interval_val,
        data_intretinere=data_urm_val,
        ultima_intretinere=ultima_val if ultima_are_valoare else None,
        include_sisteme=False,
    )

    try:
        if not hasattr(MasiniRepository, "update"):
            raise RuntimeError("MasiniRepository.update nu este implementată.")
        MasiniRepository.update(int(masina_id), payload_update)
        _invalideaza_cache_masini(firma_id)
        st.session_state["masini_feedback"] = ("success", f"✅ Modificările pentru **{denumire}** au fost salvate.")
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la actualizare: {exc}")


def _sterge_masina_cb(masina_id: int, firma_id: int, denumire_afisata: str):
    try:
        if not hasattr(MasiniRepository, "delete"):
            raise RuntimeError("MasiniRepository.delete nu este implementată.")
        MasiniRepository.delete(int(masina_id))
        _invalideaza_cache_masini(firma_id)

        if st.session_state.get(f"masina_activa_{firma_id}") == int(masina_id):
            st.session_state[f"masina_activa_{firma_id}"] = None

        st.session_state["masini_feedback"] = ("warning", f"🗑️ Mașina **{denumire_afisata}** a fost ștearsă.")
        st.session_state["masini_needs_rerun"] = True
    except Exception as exc:
        st.session_state["masini_feedback"] = ("error", f"❌ Eroare la ștergere: {exc}")


def _afiseaza_feedback():
    feedback = st.session_state.pop("masini_feedback", None)
    if not feedback:
        return
    nivel, mesaj = feedback
    if nivel == "success":
        st.success(mesaj)
    elif nivel == "warning":
        st.warning(mesaj)
    else:
        st.error(mesaj)


def _randare_formular_adaugare(firma_id: int):
    with st.expander("➕ Adaugă Mașină / Autovehicul Nou", expanded=False):
        st.session_state.setdefault("nou_den", "")
        st.session_state.setdefault("nou_tip_masina", "")
        st.session_state.setdefault("nou_serie", "")
        st.session_state.setdefault("nou_tip_int", FRECVENTA_IMPLICITA)
        st.session_state.setdefault("nou_interval_zile", INTERVAL_IMPLICIT_ZILE)
        st.session_state.setdefault("nou_data_int", date.today() + timedelta(days=INTERVAL_IMPLICIT_ZILE))

        col_b1, col_b2 = st.columns(2)
        with col_b1:
            este_auto_nou = st.checkbox(
                "🚗 Auto (autovehicul — creează automat subansamblurile standard)",
                value=False,
                key="masini_chk_auto_nou",
            )
        with col_b2:
            fara_intretinere_nou = st.checkbox(
                "🚫 Fără întreținere (utilajul nu necesită mentenanță periodică)",
                value=False,
                key="masini_chk_fara_intretinere_nou",
            )

        with st.form("form_adauga_masina_noua"):
            c1, c2 = st.columns(2)
            with c1:
                st.text_input("Denumire Mașină / Autovehicul *", key="nou_den")
                st.text_input("Producător / Model", key="nou_tip_masina")
                st.text_input("Serie Fabricație / Nr. Înmatriculare / VIN", key="nou_serie")
            with c2:
                st.selectbox(
                    "Frecvență / Tip Întreținere",
                    options=list(OPT_FRECVENTE),
                    key="nou_tip_int",
                )
                if not fara_intretinere_nou:
                    st.number_input(
                        "Durata până la următoarea întreținere (zile)",
                        min_value=0,
                        step=PAS_INTERVAL_ZILE,
                        key="nou_interval_zile",
                    )
                    st.date_input(
                        "Data următoarei întrețineri",
                        key="nou_data_int",
                    )
                else:
                    st.caption("ℹ️ Opțiunea **Fără întreținere** este activă — nu se setează dată de întreținere.")

            if este_auto_nou:
                st.caption("ℹ️ După salvare poți completa **ITP**, **Asigurări & Vignete pe țări** și **Km revizie** în secțiunea **🚗 Autovehicul**.")

            st.form_submit_button(
                "💾 Salvează Mașina",
                type="primary",
                on_click=_salveaza_masina_noua_cb,
                args=(firma_id,),
            )


def _randare_bloc_lista_tara(
    *,
    titlu_sectiune: str,
    prefix_key: str,
    elemente: list[dict[str, str]],
    placeholder_doc: str,
) -> list[dict[str, str]]:
    st.markdown(f"**{titlu_sectiune}**")
    lista_actualizata: list[dict[str, str]] = []

    if elemente:
        for idx, item in enumerate(elemente):
            tara_v = item.get("tara") or "-"
            doc_v = item.get("document") or "-"
            d_start = item.get("data_start") or "-"
            d_exp = item.get("data_expirare") or "-"
            obs_v = item.get("observatii") or ""

            c_txt, c_del = st.columns([5.2, 0.8], vertical_alignment="center")
            with c_txt:
                extra_obs = f" • _{obs_v}_" if obs_v else ""
                st.markdown(
                    f"• 🌍 **{tara_v}** — `{doc_v}` | De la: `{d_start}` → Expiră: **`{d_exp}`**{extra_obs}"
                )
            with c_del:
                sterge = st.checkbox("🗑️", key=f"{prefix_key}_del_{idx}", help="Bifează pentru a elimina la salvare")

            if not sterge:
                lista_actualizata.append(item)
    else:
        st.caption("Nicio înregistrare adăugată încă.")

    with st.expander(f"➕ Adaugă {titlu_sectiune.lower()} (pe țară)", expanded=False):
        a1, a2 = st.columns([1.4, 1.8])
        with a1:
            tara_sel = st.selectbox(
                "Țara",
                options=list(TARI_AUTO_FRECVENTE),
                key=f"{prefix_key}_add_tara_sel",
            )
            tara_custom = ""
            if tara_sel == "Altă țară":
                tara_custom = st.text_input("Specifică țara *", key=f"{prefix_key}_add_tara_custom")
        with a2:
            doc_txt = st.text_input(
                "Tip / Serie / Nr. document",
                placeholder=placeholder_doc,
                key=f"{prefix_key}_add_doc",
            )

        a3, a4, a5 = st.columns([1.2, 1.2, 1.8])
        with a3:
            are_start = st.checkbox("Setează data efectuării/început", value=True, key=f"{prefix_key}_add_has_start")
            d_start_val = st.date_input("Data efectuării / început", value=date.today(), key=f"{prefix_key}_add_start") if are_start else None
        with a4:
            are_exp = st.checkbox("Setează data expirării", value=True, key=f"{prefix_key}_add_has_exp")
            d_exp_val = st.date_input("Data expirării", value=date.today() + timedelta(days=365), key=f"{prefix_key}_add_exp") if are_exp else None
        with a5:
            obs_txt = st.text_input("Observații", placeholder="ex: rovinietă, e-vigneta, poliță", key=f"{prefix_key}_add_obs")

        if st.button(f"➕ Adaugă în listă ({titlu_sectiune})", key=f"{prefix_key}_btn_add_item"):
            tara_final = (tara_custom if tara_sel == "Altă țară" else tara_sel).strip()
            if not tara_final:
                st.warning("⚠️ Completează țara.")
            else:
                lista_actualizata.append({
                    "tara": tara_final,
                    "document": (doc_txt or "").strip(),
                    "data_start": d_start_val.isoformat() if isinstance(d_start_val, date) else "",
                    "data_expirare": d_exp_val.isoformat() if isinstance(d_exp_val, date) else "",
                    "observatii": (obs_txt or "").strip(),
                })
                st.success(f"✅ Adăugat pentru **{tara_final}** (apasă *Salvează profilul Auto* pentru a persista).")

    return lista_actualizata


@st.fragment
def _randare_sectiune_autovehicul(m: dict, firma_id: int):
    mid = int(m["id"])
    profil = AutovehiculeRepository.get_profil(mid, firma_id)
    key_pref = f"auto_{firma_id}_{mid}"

    este_auto_val = st.checkbox(
        "🚗 **Auto** (acest utilaj este autovehicul)",
        value=bool(profil.get("este_auto")),
        key=f"{key_pref}_este_auto",
    )

    if este_auto_val:
        if st.button(
            "🧩 Populează / Verifică Subansamblurile Standard Auto",
            key=f"{key_pref}_btn_pop_sub",
        ):
            nr_noi = AutovehiculeRepository.asigura_subansambluri_auto(firma_id, mid)
            st.success(
                f"✅ Subansamblurile autovehiculului sunt pregătite ({nr_noi} subansambluri noi adăugate)."
            )
            st.rerun(scope="fragment")

    st.markdown("---")
    st.markdown("**📏 Kilometri parcurși & Revizii (km)**")
    k1, k2, k3 = st.columns(3)
    with k1:
        km_cur_in = st.number_input(
            "Odometru curent (km)",
            min_value=0,
            value=int(profil["km_curent"]) if profil.get("km_curent") is not None else 0,
            step=500,
            key=f"{key_pref}_km_curent",
        )
    with k2:
        km_ult_in = st.number_input(
            "Km la ultima revizie",
            min_value=0,
            value=int(profil["km_ultima_revizie"]) if profil.get("km_ultima_revizie") is not None else 0,
            step=500,
            key=f"{key_pref}_km_ultima_rev",
        )
    with k3:
        int_km_in = st.number_input(
            "Interval revizie între km",
            min_value=1000,
            value=int(profil.get("interval_revizie_km") or 15000),
            step=1000,
            key=f"{key_pref}_int_km",
        )

    km_parcursi_cicl = max(0, int(km_cur_in) - int(km_ult_in))
    km_ramasi = int(int_km_in) - km_parcursi_cicl
    st.caption(
        f"Parcurs de la ultima revizie: **`{km_parcursi_cicl:,}` km** | "
        f"Rămas până la revizie: **`{km_ramasi:,}` km**".replace(",", ".")
    )

    if st.button("⏱️ Adaugă / Înregistrează parametru «Km parcurși» în structură", key=f"{key_pref}_btn_add_km_param"):
        AutovehiculeRepository.asigura_parametru_km_revizie(
            firma_id=firma_id,
            masina_id=mid,
            km_curent=int(km_cur_in),
            km_ultima_revizie=int(km_ult_in),
            interval_revizie_km=int(int_km_in),
        )
        st.success("✅ Parametrul de kilometri între revizii a fost adăugat în structura autovehiculului.")
        st.rerun(scope="fragment")

    st.markdown("---")
    st.markdown("**🔍 ITP (Inspecție Tehnică Periodică)**")
    itp1, itp2, itp3, itp4 = st.columns([0.8, 1.6, 0.8, 1.6], vertical_alignment="center")
    with itp1:
        has_itp_data = st.checkbox(
            "Data ITP",
            value=_are_valoare_data(profil.get("data_itp")),
            key=f"{key_pref}_has_itp_d",
        )
    with itp2:
        data_itp_val = st.date_input(
            "Data efectuării ITP",
            value=_parse_date_sigur(profil.get("data_itp"), date.today()),
            disabled=not has_itp_data,
            key=f"{key_pref}_data_itp",
        )
    with itp3:
        has_itp_exp = st.checkbox(
            "Expiră",
            value=_are_valoare_data(profil.get("expira_itp")),
            key=f"{key_pref}_has_itp_e",
        )
    with itp4:
        expira_itp_val = st.date_input(
            "Data expirării ITP",
            value=_parse_date_sigur(profil.get("expira_itp"), date.today() + timedelta(days=365)),
            disabled=not has_itp_exp,
            key=f"{key_pref}_expira_itp",
        )

    st.markdown("---")
    asigurari_curente = _randare_bloc_lista_tara(
        titlu_sectiune="Asigurări (RCA / CASCO / CMR pe țări)",
        prefix_key=f"{key_pref}_asig",
        elemente=list(profil.get("asigurari") or []),
        placeholder_doc="ex: RCA / CASCO / Serie poliță",
    )

    st.markdown("---")
    vignete_curente = _randare_bloc_lista_tara(
        titlu_sectiune="Vignete / Roviniete / Taxe drum (pe țări)",
        prefix_key=f"{key_pref}_vig",
        elemente=list(profil.get("vignete") or []),
        placeholder_doc="ex: Rovinietă RO / E-vigneta HU / BG",
    )

    st.markdown("---")
    if st.button("💾 Salvează Profilul Auto (ITP, Asigurări, Vignete & Km)", type="primary", key=f"{key_pref}_save_all"):
        try:
            AutovehiculeRepository.salveaza_profil(
                masina_id=mid,
                firma_id=firma_id,
                este_auto=este_auto_val,
                data_itp=data_itp_val if has_itp_data else None,
                expira_itp=expira_itp_val if has_itp_exp else None,
                km_curent=int(km_cur_in),
                km_ultima_revizie=int(km_ult_in),
                interval_revizie_km=int(int_km_in),
                asigurari=asigurari_curente,
                vignete=vignete_curente,
            )
            if este_auto_val:
                AutovehiculeRepository.asigura_subansambluri_auto(firma_id, mid)
            st.success("✅ Profilul autovehiculului a fost salvat.")
            st.rerun(scope="fragment")
        except Exception as exc:
            st.error(f"❌ Eroare la salvarea profilului auto: {exc}")


def _obtine_catalog_piese_lookup() -> tuple[list[str], dict[str, dict]]:
    piese_all = PieseRepository.get_all() or []
    optiuni = ["✍️ Piesă specifică mașinii (introducere manuală)"]
    detalii: dict[str, dict] = {}
    vazute = set()
    for p in piese_all:
        den = str(p.get("denumire") or "").strip()
        if not den:
            continue
        cod_p = str(p.get("cod_producator") or "").strip()
        cod_c = str(p.get("cod_comercial") or "").strip()
        mas = str(p.get("masina_montaj") or "").strip()
        lbl = den + (f" [{cod_p or cod_c}]" if (cod_p or cod_c) else "") + (f" ({mas})" if mas and mas != "General" else "")
        if lbl in vazute:
            continue
        vazute.add(lbl)
        optiuni.append(lbl)
        detalii[lbl] = {
            "piesa_id": p.get("id"),
            "denumire": den,
            "cod_producator": cod_p,
            "cod_achizitie": cod_c or cod_p,
            "furnizor": str(p.get("furnizor") or "").strip(),
            "proprietati": str(p.get("parametri") or "").strip(),
        }
    return optiuni, detalii


def _randare_bloc_piese_si_parametri_nod(
    *,
    nod: dict,
    firma_id: int,
    masina_id: int,
    scope_prefix: str,
    optiuni_cat: list[str],
    detalii_cat: dict[str, dict],
):
    nod_id = int(nod["id"])
    piese_nod = nod.get("piese") or []
    param_nod = nod.get("parametri") or []

    with st.expander(f"🔩 Piese & Consumabile ({len(piese_nod)})", expanded=False):
        if piese_nod:
            for ps in piese_nod:
                ps_id = int(ps["id"])
                cod_txt = ps.get("cod_achizitie") or ps.get("cod_producator") or "-"
                furn_txt = ps.get("furnizor") or "-"
                prop_txt = f" • Prop: {ps['proprietati']}" if ps.get("proprietati") else ""
                c_p1, c_p2 = st.columns([5.2, 0.8], vertical_alignment="center")
                with c_p1:
                    st.markdown(
                        f"• **{ps.get('denumire_piesa')}** (Cant: `{ps.get('cantitate', 1)}`) "
                        f"| Cod achiziție/prod.: `{cod_txt}` | Furnizor: `{furn_txt}`{prop_txt}"
                    )
                with c_p2:
                    if st.button("🗑️", key=f"del_ps_{scope_prefix}_{ps_id}", help="Elimină piesa"):
                        StructuraMasinaRepository.sterge_piesa_subansamblu(ps_id)
                        st.rerun(scope="fragment")
        else:
            st.caption("Nicio piesă asociată încă la acest nivel.")

        st.markdown("**Adaugă piesă / consumabil la acest nivel**")
        sel_cat = st.selectbox(
            "Preia din catalogul general sau definește piesă specifică utilajului",
            options=optiuni_cat,
            key=f"sel_cat_ps_{scope_prefix}_{nod_id}",
        )
        este_manual = sel_cat == "✍️ Piesă specifică mașinii (introducere manuală)"
        ref_cat = detalii_cat.get(sel_cat, {})

        with st.form(f"form_add_ps_{scope_prefix}_{nod_id}", clear_on_submit=True):
            fp1, fp2, fp3 = st.columns([2.0, 1.3, 1.3])
            with fp1:
                den_ps = st.text_input(
                    "Denumire piesă / consumabil *",
                    value="" if este_manual else str(ref_cat.get("denumire") or ""),
                )
            with fp2:
                cod_ach_ps = st.text_input(
                    "Cod achiziție / comercial",
                    value="" if este_manual else str(ref_cat.get("cod_achizitie") or ""),
                )
            with fp3:
                cod_prod_ps = st.text_input(
                    "Cod producător",
                    value="" if este_manual else str(ref_cat.get("cod_producator") or ""),
                )

            fp4, fp5, fp6 = st.columns([1.4, 2.0, 0.8])
            with fp4:
                furn_ps = st.text_input(
                    "Furnizor",
                    value="" if este_manual else str(ref_cat.get("furnizor") or ""),
                )
            with fp5:
                prop_ps = st.text_input(
                    "Proprietăți specifice utilajului (ex: 24VDC, viton, 6%)",
                    value="" if este_manual else str(ref_cat.get("proprietati") or ""),
                )
            with fp6:
                cant_ps = st.number_input("Cant.", min_value=0.01, value=1.0, step=1.0, format="%.2f")

            if st.form_submit_button("➕ Asociază Piesa", type="primary"):
                try:
                    StructuraMasinaRepository.adauga_piesa_subansamblu(
                        firma_id=firma_id,
                        masina_id=masina_id,
                        subansamblu_id=nod_id,
                        piesa_id=None if este_manual else ref_cat.get("piesa_id"),
                        denumire_piesa=den_ps,
                        cod_producator=cod_prod_ps,
                        cod_achizitie=cod_ach_ps,
                        furnizor=furn_ps,
                        proprietati=prop_ps,
                        cantitate=cant_ps,
                    )
                    st.success("✅ Piesa a fost asociată.")
                    st.rerun(scope="fragment")
                except ValueError as ve:
                    st.error(f"⚠️ {ve}")

    nr_declansati = sum(1 for pr in param_nod if (pr.get("evaluare") or {}).get("declansat"))
    badge_param = f" • 🚨 {nr_declansati} declanșat(i)" if nr_declansati else ""
    with st.expander(f"📏 Parametri & Praguri Mentenanță ({len(param_nod)}{badge_param})", expanded=False):
        if param_nod:
            for pr in param_nod:
                pr_id = int(pr["id"])
                ev = pr.get("evaluare") or {}
                declansat = bool(ev.get("declansat"))
                scad_ef = ev.get("data_scadenta_efectiva")
                um_txt = f" {pr['unitate_masura']}" if pr.get("unitate_masura") else ""
                piesa_asoc_txt = (
                    f" • Piesă: `{pr['piesa_asociata_nume']}`"
                    + (f" [{pr['piesa_asociata_cod_achizitie']}]" if pr.get("piesa_asociata_cod_achizitie") else "")
                    if pr.get("piesa_asociata_nume")
                    else ""
                )

                with st.container(border=True):
                    stare_icon = "🚨 DECLANȘAT" if declansat else "✅ OK"
                    scad_str = f" • Scadență: `{scad_ef.isoformat()}`" if scad_ef else ""
                    st.markdown(
                        f"**{pr.get('denumire_parametru')}** ({stare_icon}) — "
                        f"Sarcină: **{pr.get('sarcina_preventiva')}**{piesa_asoc_txt}{scad_str}"
                    )
                    st.caption(
                        f"Tip: {pr.get('tip_parametru')} | Regulă: {pr.get('operator_prag')} | "
                        f"Prag min: `{pr.get('prag_min') if pr.get('prag_min') is not None else '-'}` | "
                        f"Prag max: `{pr.get('prag_max') if pr.get('prag_max') is not None else '-'}` | "
                        f"Status: {ev.get('motiv') or '-'}"
                    )

                    with st.expander("✏️ Actualizează valoare măsurată / Resetează ciclu", expanded=False):
                        u1, u2, u3, u4 = st.columns([1.2, 1.2, 1.2, 1.0], vertical_alignment="bottom")
                        with u1:
                            val_num_nou = st.text_input(
                                f"Valoare curentă{um_txt}",
                                value="" if pr.get("valoare_curenta") is None else f"{float(pr['valoare_curenta']):g}",
                                key=f"upd_vnum_{scope_prefix}_{pr_id}",
                            )
                        with u2:
                            val_txt_nou = st.text_input(
                                "Valoare text / stare",
                                value=str(pr.get("valoare_curenta_text") or ""),
                                key=f"upd_vtxt_{scope_prefix}_{pr_id}",
                            )
                        with u3:
                            scad_noua = st.date_input(
                                "Scadență estimată / limită",
                                value=scad_ef or date.today(),
                                key=f"upd_scad_{scope_prefix}_{pr_id}",
                            )
                        with u4:
                            res_ciclu = st.checkbox(
                                "Resetează (efectuat azi)",
                                value=False,
                                key=f"upd_res_{scope_prefix}_{pr_id}",
                            )

                        b_u1, b_u2 = st.columns([2, 1])
                        if b_u1.button("💾 Salvează citirea", key=f"btn_upd_pr_{scope_prefix}_{pr_id}", type="primary"):
                            StructuraMasinaRepository.actualizeaza_valoare_parametru(
                                pr_id,
                                valoare_curenta=_parse_float_optional(val_num_nou),
                                valoare_curenta_text=val_txt_nou,
                                data_scadenta=scad_noua,
                                reseteaza_ciclu=res_ciclu,
                            )
                            st.success("✅ Parametru actualizat.")
                            st.rerun(scope="fragment")
                        if b_u2.button("🗑️ Șterge parametrul", key=f"btn_del_pr_{scope_prefix}_{pr_id}"):
                            StructuraMasinaRepository.sterge_parametru_subansamblu(pr_id)
                            st.rerun(scope="fragment")
        else:
            st.caption("Niciun parametru definit încă. Poți adăuga mai mulți parametri pe același subansamblu.")

        st.markdown("**➕ Adaugă parametru nou pe acest subansamblu**")
        opt_piese_asoc = {"-- Fără piesă asociată --": None}
        for ps in piese_nod:
            cod_lbl = ps.get("cod_achizitie") or ps.get("cod_producator") or ""
            lbl_p = f"{ps['denumire_piesa']}" + (f" [{cod_lbl}]" if cod_lbl else "")
            opt_piese_asoc[lbl_p] = int(ps["id"])

        with st.form(f"form_add_param_{scope_prefix}_{nod_id}", clear_on_submit=True):
            pa1, pa2, pa3 = st.columns([1.8, 1.4, 0.8])
            with pa1:
                den_param = st.text_input(
                    "Denumire parametru *",
                    placeholder="ex: Km parcurși / Ore funcționare / Concentrație emulsie",
                )
            with pa2:
                tip_param = st.selectbox("Tip parametru", options=list(TIPURI_PARAMETRU_SUBANSAMBLU))
            with pa3:
                um_param = st.text_input("UM", placeholder="km, ore, °C, bar")

            pa4, pa5, pa6, pa7 = st.columns([1.8, 0.9, 0.9, 1.2])
            with pa4:
                op_prag = st.selectbox("Condiție declanșare", options=list(OPERATORI_PRAG_PARAMETRU))
            with pa5:
                prag_min_txt = st.text_input("Prag minim", placeholder="ex: 6")
            with pa6:
                prag_max_txt = st.text_input("Prag maxim", placeholder="ex: 15000")
            with pa7:
                val_ref_txt = st.text_input("Valoare ref. (text)", placeholder="ex: OK / Curat")

            pa8, pa9, pa10, pa11 = st.columns([1.1, 1.1, 1.1, 1.3])
            with pa8:
                val_cur_txt = st.text_input("Valoare curentă (număr)", placeholder="ex: 8500")
            with pa9:
                int_zile_p = st.number_input("Interval periodic (zile)", min_value=0, value=0, step=15)
            with pa10:
                zile_reactie_p = st.number_input("Termen execuție la depășire (zile)", min_value=0, value=3, step=1)
            with pa11:
                piesa_asoc_lbl = st.selectbox("Piesă / consumabil asociat", options=list(opt_piese_asoc.keys()))

            sarcina_prev = st.text_input(
                "Sarcină mentenanță preventivă declanșată *",
                placeholder="ex: Revizie / Schimb ulei și filtre",
            )

            if st.form_submit_button("💾 Adaugă Parametrul", type="primary"):
                try:
                    StructuraMasinaRepository.adauga_parametru_subansamblu(
                        firma_id=firma_id,
                        masina_id=masina_id,
                        subansamblu_id=nod_id,
                        piesa_asociata_id=opt_piese_asoc.get(piesa_asoc_lbl),
                        denumire_parametru=den_param,
                        tip_parametru=tip_param,
                        unitate_masura=um_param,
                        operator_prag=op_prag,
                        prag_min=_parse_float_optional(prag_min_txt),
                        prag_max=_parse_float_optional(prag_max_txt),
                        valoare_referinta_text=val_ref_txt,
                        valoare_curenta=_parse_float_optional(val_cur_txt),
                        valoare_curenta_text=val_cur_txt if _parse_float_optional(val_cur_txt) is None else "",
                        interval_zile=int(int_zile_p),
                        zile_termen_reactie=int(zile_reactie_p),
                        sarcina_preventiva=sarcina_prev,
                    )
                    st.success(f"✅ Parametrul **{den_param}** a fost adăugat.")
                    st.rerun(scope="fragment")
                except ValueError as ve:
                    st.error(f"⚠️ {ve}")


@st.fragment
def _randare_structura_ierarhica_masina(m: dict, firma_id: int):
    mid = int(m["id"])
    structura = StructuraMasinaRepository.get_structura_masina(mid)
    optiuni_cat, detalii_cat = _obtine_catalog_piese_lookup()

    st.caption(
        "Definește structura utilajului pe niveluri: **Subansamblu → Subsubansamblu**, "
        "iar la fiecare nivel poți asocia **piese** și **mai mulți parametri** de monitorizare."
    )

    with st.expander("➕ Adaugă Subansamblu Principal", expanded=False):
        with st.form(f"form_add_sub_principal_{firma_id}_{mid}", clear_on_submit=True):
            s1, s2, s3 = st.columns([2.0, 1.2, 2.0])
            with s1:
                den_sub = st.text_input("Denumire Subansamblu *", placeholder="ex: Sistem de răcire / Motor / Frâne")
            with s2:
                cod_sub = st.text_input("Cod intern / poziție", placeholder="ex: SUB-01")
            with s3:
                desc_sub = st.text_input("Descriere / Observații", placeholder="opțional")

            if st.form_submit_button("💾 Creează Subansamblul", type="primary"):
                try:
                    StructuraMasinaRepository.adauga_nod_structura(
                        firma_id=firma_id,
                        masina_id=mid,
                        parinte_id=None,
                        denumire=den_sub,
                        cod_intern=cod_sub,
                        descriere=desc_sub,
                    )
                    st.success(f"✅ Subansamblul **{den_sub}** a fost creat.")
                    st.rerun(scope="fragment")
                except ValueError as ve:
                    st.error(f"⚠️ {ve}")

    if not structura:
        st.info("Nu există încă subansambluri definite pentru această mașină.")
        return

    for sub in structura:
        sub_id = int(sub["id"])
        sub_cod = f" [{sub['cod_intern']}]" if sub.get("cod_intern") else ""
        nr_subsub = len(sub.get("subsubansambluri") or [])
        nr_piese_s = len(sub.get("piese") or [])
        nr_param_s = len(sub.get("parametri") or [])
        nr_alerte_s = sum(1 for pr in (sub.get("parametri") or []) if (pr.get("evaluare") or {}).get("declansat"))
        for ss in (sub.get("subsubansambluri") or []):
            nr_alerte_s += sum(1 for pr in (ss.get("parametri") or []) if (pr.get("evaluare") or {}).get("declansat"))

        alerta_tag = f" • 🚨 {nr_alerte_s} alertă" if nr_alerte_s else ""
        titlu_sub = (
            f"📦 {sub['denumire']}{sub_cod} "
            f"({nr_subsub} subsubansambluri • {nr_piese_s} piese • {nr_param_s} param.{alerta_tag})"
        )

        with st.expander(titlu_sub, expanded=False):
            if sub.get("descriere"):
                st.caption(sub["descriere"])

            _randare_bloc_piese_si_parametri_nod(
                nod=sub,
                firma_id=firma_id,
                masina_id=mid,
                scope_prefix=f"sub_{sub_id}",
                optiuni_cat=optiuni_cat,
                detalii_cat=detalii_cat,
            )

            with st.expander("➕ Adaugă Subsubansamblu în acest subansamblu", expanded=False):
                with st.form(f"form_add_subsub_{sub_id}", clear_on_submit=True):
                    ss1, ss2, ss3 = st.columns([2.0, 1.2, 2.0])
                    with ss1:
                        den_ss = st.text_input("Denumire Subsubansamblu *", placeholder="ex: Filtru ulei / Discuri față")
                    with ss2:
                        cod_ss = st.text_input("Cod intern", placeholder="ex: SUB-01.1")
                    with ss3:
                        desc_ss = st.text_input("Descriere", placeholder="opțional")

                    if st.form_submit_button("💾 Creează Subsubansamblul", type="primary"):
                        try:
                            StructuraMasinaRepository.adauga_nod_structura(
                                firma_id=firma_id,
                                masina_id=mid,
                                parinte_id=sub_id,
                                denumire=den_ss,
                                cod_intern=cod_ss,
                                descriere=desc_ss,
                            )
                            st.success(f"✅ Subsubansamblul **{den_ss}** a fost creat.")
                            st.rerun(scope="fragment")
                        except ValueError as ve:
                            st.error(f"⚠️ {ve}")

            for ss in (sub.get("subsubansambluri") or []):
                ss_id = int(ss["id"])
                ss_cod = f" [{ss['cod_intern']}]" if ss.get("cod_intern") else ""
                nr_p_ss = len(ss.get("piese") or [])
                nr_pr_ss = len(ss.get("parametri") or [])
                nr_al_ss = sum(1 for pr in (ss.get("parametri") or []) if (pr.get("evaluare") or {}).get("declansat"))
                al_ss_tag = f" • 🚨 {nr_al_ss}" if nr_al_ss else ""

                with st.expander(
                    f"↳ 🔧 Subsubansamblu: {ss['denumire']}{ss_cod} ({nr_p_ss} piese • {nr_pr_ss} param.{al_ss_tag})",
                    expanded=False,
                ):
                    if ss.get("descriere"):
                        st.caption(ss["descriere"])

                    _randare_bloc_piese_si_parametri_nod(
                        nod=ss,
                        firma_id=firma_id,
                        masina_id=mid,
                        scope_prefix=f"subsub_{ss_id}",
                        optiuni_cat=optiuni_cat,
                        detalii_cat=detalii_cat,
                    )

                    if st.button("🗑️ Șterge Subsubansamblul", key=f"del_subsub_{ss_id}"):
                        StructuraMasinaRepository.sterge_nod_structura(ss_id)
                        st.rerun(scope="fragment")

            if st.button("🗑️ Șterge Subansamblul (și subsubansamblurile lui)", key=f"del_sub_{sub_id}"):
                StructuraMasinaRepository.sterge_nod_structura(sub_id)
                st.rerun(scope="fragment")


@st.fragment
def _randare_parametri_echipament(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"param_{firma_id}_{mid}"
    param_dict = (
        m.get("parametri_tehnici_json")
        if isinstance(m.get("parametri_tehnici_json"), dict)
        else {}
    )

    with st.form(f"form_parametri_masina_{firma_id}_{mid}"):
        p1, p2 = st.columns([1.2, 1.8])
        with p1:
            loc = st.text_input(
                "Locație / Hală / Linie",
                value=str(m.get("locatie_utilaj") or ""),
                key=f"{key_prefix}_loc",
            )
        with p2:
            obs_teh = st.text_area(
                "Observații tehnice generale",
                value=str(m.get("observatii_tehnice") or ""),
                height=110,
                key=f"{key_prefix}_obs",
            )

        st.markdown("**Parametri personalizați (perechi Denumire = Valoare, câte unul pe linie)**")
        linii_init = "\n".join(
            f"{k} = {v}" for k, v in param_dict.items() if str(k).strip()
        )
        linii_raw = st.text_area(
            "Parametri personalizați",
            value=linii_init,
            placeholder=(
                "Ex:\n"
                "Alimentare = 400V AC / 3-fazat / 50Hz\n"
                "Presiune lucru = 6 bar / 160 bar\n"
                "Fluide = Ulei hidraulic HLP 46, Emulsie 6%\n"
                "Putere instalată = 18.5 kW"
            ),
            height=220,
            key=f"{key_prefix}_extra",
        )

        if st.form_submit_button("💾 Salvează Parametrii Echipamentului", type="primary"):
            param_parsed: dict[str, str] = {}
            for line in str(linii_raw or "").splitlines():
                txt = line.strip()
                if not txt or "=" not in txt:
                    continue
                k_part, v_part = txt.split("=", 1)
                k_clean = k_part.strip()
                v_clean = v_part.strip()
                if k_clean:
                    param_parsed[k_clean] = v_clean

            try:
                MasiniRepository.update_parametri_echipament(
                    mid,
                    alimentare_electrica="",
                    presiune_lucru="",
                    locatie_utilaj=loc,
                    tipuri_fluide="",
                    observatii_tehnice=obs_teh,
                    parametri_tehnici=param_parsed,
                )
                _invalideaza_cache_masini(firma_id)
                st.success("✅ Parametrii echipamentului au fost salvați.")
                st.rerun(scope="fragment")
            except Exception as exc:
                st.error(f"❌ Eroare la salvarea parametrilor: {exc}")


@st.fragment
def _randare_documente_echipament(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"doc_{firma_id}_{mid}"

    st.caption(
        f"Formate acceptate: {', '.join(ext.upper() for ext in EXTENSII_PERMISE)} "
        f"(max. {MAX_DOC_SIZE_MB} MB / fișier)."
    )

    with st.form(f"form_upload_doc_masina_{firma_id}_{mid}", clear_on_submit=True):
        u1, u2 = st.columns([1.4, 2.0])
        with u1:
            categorie = st.selectbox(
                "Categorie fișier",
                options=list(CATEGORII_DOCUMENTE),
                key=f"{key_prefix}_cat",
            )
        with u2:
            titlu_doc = st.text_input(
                "Titlu / Descriere scurtă (opțional — implicit numele fișierului)",
                key=f"{key_prefix}_titlu",
            )

        fisier_incarc = st.file_uploader(
            "Selectează fișier (PDF, schemă electrică, desen mecanic, poză...)",
            type=list(EXTENSII_PERMISE),
            key=f"{key_prefix}_file",
        )
        obs_doc = st.text_input(
            "Observații fișier (ex: versiune schemă, revizie, panou)",
            key=f"{key_prefix}_obs",
        )

        if st.form_submit_button("📤 Încarcă Fișierul", type="primary"):
            if fisier_incarc is None:
                st.error("⚠️ Selectează un fișier înainte de încărcare.")
            else:
                continut = fisier_incarc.getvalue()
                if len(continut) > MAX_DOC_SIZE_MB * 1024 * 1024:
                    st.error(f"⚠️ Fișierul depășește limita de {MAX_DOC_SIZE_MB} MB.")
                else:
                    try:
                        MasiniRepository.adauga_document(
                            masina_id=mid,
                            firma_id=firma_id,
                            categorie_fisier=categorie,
                            titlu=(titlu_doc or "").strip() or fisier_incarc.name,
                            nume_fisier=fisier_incarc.name,
                            mime_type=fisier_incarc.type or "application/octet-stream",
                            continut_bytes=continut,
                            observatii=obs_doc,
                        )
                        _invalideaza_cache_masini(firma_id)
                        st.success(f"✅ Fișierul **{fisier_incarc.name}** a fost încărcat.")
                        st.rerun(scope="fragment")
                    except Exception as exc:
                        st.error(f"❌ Eroare la încărcarea fișierului: {exc}")

    st.markdown("**Fișiere atașate utilajului**")
    documente = MasiniRepository.get_documente(mid)
    if not documente:
        st.info("Nu există fișiere încărcate pentru acest utilaj.")
        return

    for doc in documente:
        doc_id = int(doc["id"])
        cat_txt = doc.get("categorie_fisier") or "Fișier"
        titlu_txt = doc.get("titlu") or doc.get("nume_fisier") or f"Document #{doc_id}"
        nume_f = doc.get("nume_fisier") or f"document_{doc_id}"
        marime_txt = _formateaza_marime(doc.get("marime_bytes"))
        data_txt = str(doc.get("creat_la") or "")[:16]
        mime_low = str(doc.get("mime_type") or "").lower()
        ext_low = nume_f.rsplit(".", 1)[-1].lower() if "." in nume_f else ""
        este_imagine = mime_low.startswith("image/") or ext_low in ("png", "jpg", "jpeg", "webp")

        with st.container(border=True):
            c_info, c_dl, c_del = st.columns([4.0, 1.3, 1.0], vertical_alignment="center")
            with c_info:
                st.markdown(f"**[{cat_txt}] {titlu_txt}**")
                st.caption(f"Fișier: `{nume_f}` | Dimensiune: {marime_txt} | Încărcat: {data_txt}")
                if doc.get("observatii"):
                    st.caption(f"Observații: {doc['observatii']}")

            with c_dl:
                if st.button("⬇️ Pregătește descărcarea", key=f"prep_dl_{key_prefix}_{doc_id}", use_container_width=True):
                    doc_complet = MasiniRepository.get_document_cu_continut(doc_id)
                    raw_bytes = (
                        bytes(doc_complet["continut_binar"])
                        if doc_complet and doc_complet.get("continut_binar")
                        else b""
                    )
                    if raw_bytes:
                        st.session_state[f"doc_bytes_{doc_id}"] = raw_bytes
                    else:
                        st.caption("Indisponibil")

                cached_bytes = st.session_state.get(f"doc_bytes_{doc_id}")
                if cached_bytes:
                    st.download_button(
                        label="📥 Descarcă acum",
                        data=cached_bytes,
                        file_name=nume_f,
                        mime=doc.get("mime_type") or "application/octet-stream",
                        key=f"dl_{key_prefix}_{doc_id}",
                        use_container_width=True,
                    )

            with c_del:
                if st.button("🗑️ Șterge", key=f"del_{key_prefix}_{doc_id}", use_container_width=True):
                    try:
                        MasiniRepository.sterge_document(doc_id)
                        st.session_state.pop(f"doc_bytes_{doc_id}", None)
                        _invalideaza_cache_masini(firma_id)
                        st.success(f"🗑️ Fișierul **{nume_f}** a fost șters.")
                        st.rerun(scope="fragment")
                    except Exception as exc:
                        st.error(f"❌ Eroare la ștergere: {exc}")

            if este_imagine:
                with st.expander("🖼️ Previzualizare imagine", expanded=False):
                    doc_img = MasiniRepository.get_document_cu_continut(doc_id)
                    img_bytes = (
                        bytes(doc_img["continut_binar"]) if doc_img and doc_img.get("continut_binar") else b""
                    )
                    if img_bytes:
                        st.image(img_bytes, caption=titlu_txt, use_container_width=True)
                    else:
                        st.caption("Imagine indisponibilă.")


@st.fragment
def _randare_istoric_audit_masina(m: dict):
    mid = int(m["id"])
    den_masina = str(m.get("denumire") or "")
    audituri_m = AuditMasinaRepository.get_audituri_pentru_masina(masina_id=mid, masina_nume=den_masina)

    if not audituri_m:
        st.info("Nu există audituri înregistrate pentru această mașină.")
        return

    for au in audituri_m:
        dd = au.get("date_dict") or {}
        inf_a = dd.get("info") or {}
        mec_a = dd.get("mecanica") or {}
        el_a = dd.get("electric") or {}
        stare_tag = "🟡 INCOMPLET" if au.get("este_incomplet") else "✅ COMPLET"
        nr_rap = au.get("nr_raport") or "-"

        with st.container(border=True):
            st.markdown(
                f"**Audit #{au['id']}** • Raport: `{nr_rap}` • Data: `{au.get('data_audit') or '-'}` "
                f"• Status: **{au.get('status_general') or '-'}** — {stare_tag}"
            )

            rec_op = extrage_lista_linii_hash(inf_a.get("reclamatii_operatori"))
            if rec_op:
                st.markdown("**🗣️ Probleme reclamate de operatori:**")
                for r in rec_op:
                    st.markdown(f"- {r}")

            sub_mec = extrage_lista_linii_hash(mec_a.get("subansambluri_stare") or mec_a.get("ulei_lubrifiere"))
            if sub_mec:
                st.markdown("**⚙️ Subansambluri / repere mecanice notate:**")
                for s in sub_mec:
                    st.markdown(f"- {s}")

            sub_el = extrage_lista_linii_hash(el_a.get("tablouri_componente") or el_a.get("zone_fierbinti"))
            if sub_el:
                st.markdown("**⚡ Tablouri / repere electrice & IR notate:**")
                for e in sub_el:
                    st.markdown(f"- {e}")

            if not rec_op and not sub_mec and not sub_el:
                st.caption("Fără notițe punctuale înregistrate în acest audit.")


def _render_expander_alarme_masina(firma_id: int, masina_id: int, is_unlocked: bool) -> None:
    with st.expander("🚨 Alarme mașină (tabel separat)", expanded=False):
        alarme = AlarmeMasiniRepository.get_by_masina(masina_id)

        if alarme:
            st.dataframe(
                [
                    {
                        "ID": a["id"],
                        "Cod": a["cod_alarma"],
                        "Alarmă": a["denumire"],
                        "Sistem": a["sistem"],
                        "Severitate": a["severitate"],
                        "Stare": a["stare"],
                        "Cauză": a["cauza_probabila"],
                        "Acțiune": a["actiune_recomandata"],
                    }
                    for a in alarme
                ],
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.caption("Nu există alarme înregistrate pentru această mașină.")

        if not is_unlocked:
            st.info("Deblochează modul din SistemAdmin pentru a adăuga, corecta sau șterge alarme.")
            return

        with st.form(f"form_add_alarma_{masina_id}", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns([1.0, 1.8, 1.0, 1.0])
            cod_nou = c1.text_input("Cod alarmă *", placeholder="ex: DTC-P0562 / ALM-01")
            den_noua = c2.text_input("Denumire alarmă *", placeholder="ex: Tensiune baterie scăzută")
            sev_noua = c3.selectbox("Severitate", options=list(SEVERITATI_ALARMA_AUTO), index=1)
            stare_noua = c4.selectbox("Stare", options=list(STARI_ALARMA_AUTO), index=0)

            s1, c_cauza, c_act = st.columns([1.0, 1.5, 1.5])
            sis_nou = s1.text_input("Sistem", value="Auto")
            cauza_noua = c_cauza.text_input("Cauză probabilă")
            act_noua = c_act.text_input("Acțiune recomandată")
            obs_noua = st.text_input("Observații")

            if st.form_submit_button("➕ Adaugă alarmă", type="primary"):
                if not cod_nou.strip() or not den_noua.strip():
                    st.error("Completează «Cod alarmă» și «Denumire alarmă».")
                else:
                    AlarmeMasiniRepository.insert(
                        firma_id=firma_id,
                        masina_id=masina_id,
                        cod_alarma=cod_nou,
                        denumire=den_noua,
                        sistem=sis_nou,
                        severitate=sev_noua,
                        stare=stare_noua,
                        cauza_probabila=cauza_noua,
                        actiune_recomandata=act_noua,
                        observatii=obs_noua,
                    )
                    st.toast("Alarmă adăugată.")
                    st.rerun()

        if alarme:
            opt_map = {
                f"#{a['id']} — {a['cod_alarma']} ({a['denumire']})": a
                for a in alarme
            }
            sel_key = st.selectbox(
                "Selectează o alarmă pentru corectare sau ștergere",
                options=list(opt_map.keys()),
                key=f"sel_alarma_edit_{masina_id}",
            )
            a_sel = opt_map[sel_key]
            aid = int(a_sel["id"])

            with st.form(f"form_edit_alarma_{aid}"):
                ec1, ec2, ec3, ec4 = st.columns([1.0, 1.8, 1.0, 1.0])
                e_cod = ec1.text_input("Cod alarmă *", value=str(a_sel.get("cod_alarma") or ""))
                e_den = ec2.text_input("Denumire alarmă *", value=str(a_sel.get("denumire") or ""))
                sev_opts = list(SEVERITATI_ALARMA_AUTO)
                e_sev = ec3.selectbox(
                    "Severitate",
                    options=sev_opts,
                    index=sev_opts.index(a_sel["severitate"]) if a_sel.get("severitate") in sev_opts else 1,
                )
                stare_opts = list(STARI_ALARMA_AUTO)
                e_stare = ec4.selectbox(
                    "Stare",
                    options=stare_opts,
                    index=stare_opts.index(a_sel["stare"]) if a_sel.get("stare") in stare_opts else 0,
                )

                es1, ec_cauza, ec_act = st.columns([1.0, 1.5, 1.5])
                e_sis = es1.text_input("Sistem", value=str(a_sel.get("sistem") or "Auto"))
                e_cauza = ec_cauza.text_input("Cauză probabilă", value=str(a_sel.get("cauza_probabila") or ""))
                e_act = ec_act.text_input("Acțiune recomandată", value=str(a_sel.get("actiune_recomandata") or ""))
                e_obs = st.text_input("Observații", value=str(a_sel.get("observatii") or ""))

                b_upd, b_del = st.columns([1, 1])
                if b_upd.form_submit_button("💾 Corectează alarma", type="primary", use_container_width=True):
                    if not e_cod.strip() or not e_den.strip():
                        st.error("Completează «Cod alarmă» și «Denumire alarmă».")
                    else:
                        AlarmeMasiniRepository.update(
                            aid,
                            cod_alarma=e_cod,
                            denumire=e_den,
                            sistem=e_sis,
                            severitate=e_sev,
                            stare=e_stare,
                            cauza_probabila=e_cauza,
                            actiune_recomandata=e_act,
                            observatii=e_obs,
                        )
                        st.toast("Alarmă actualizată.")
                        st.rerun()

                if b_del.form_submit_button("🗑️ Șterge alarma", use_container_width=True):
                    AlarmeMasiniRepository.delete(aid)
                    st.toast("Alarmă ștearsă.")
                    st.rerun()


def _randare_detalii_utilaj(m: dict, firma_id: int):
    mid = int(m["id"])
    key_prefix = f"m_{firma_id}_{mid}"
    este_fara = bool(m.get("fara_intretinere", False))
    denumire_curenta = str(m.get("denumire") or "")
    profil_auto = AutovehiculeRepository.get_profil(mid, firma_id)

    with st.expander("🚗 Autovehicul (Auto), Km Revizie, ITP, Asigurări & Vignete", expanded=bool(profil_auto.get("este_auto"))):
        _randare_sectiune_autovehicul(m, firma_id)

    with st.expander("✏️ Date Generale & Mentenanță Periodic Utilaj", expanded=False):
        fara_int_edit = st.checkbox(
            "🚫 Fără întreținere",
            value=este_fara,
            key=f"chk_fara_int_edit_{firma_id}_{mid}",
        )

        int_curent = int(m.get("interval_intretinere_zile") or 0)
        interval_default = int_curent if int_curent > 0 else INTERVAL_IMPLICIT_ZILE
        ultima_raw = m.get("ultima_intretinere")
        ultima_are_valoare = _are_valoare_data(ultima_raw)

        st.session_state.setdefault(f"{key_prefix}_den", denumire_curenta)
        st.session_state.setdefault(f"{key_prefix}_tip", str(m.get("tip_masina") or ""))
        st.session_state.setdefault(f"{key_prefix}_serie", str(m.get("serie") or ""))

        frec_curenta = str(m.get("tip_intretinere") or FRECVENTA_IMPLICITA)
        frec_valida = frec_curenta if frec_curenta in OPT_FRECVENTE else FRECVENTA_IMPLICITA
        st.session_state.setdefault(f"{key_prefix}_frec", frec_valida)
        st.session_state.setdefault(f"{key_prefix}_interval", interval_default)
        st.session_state.setdefault(f"{key_prefix}_ultima", _parse_date_sigur(ultima_raw, date.today()))
        st.session_state.setdefault(
            f"{key_prefix}_data_urm",
            _parse_date_sigur(
                m.get("data_intretinere"),
                date.today() + timedelta(days=interval_default),
            ),
        )

        with st.form(f"form_editeaza_masina_{firma_id}_{mid}"):
            e1, e2 = st.columns(2)
            with e1:
                st.text_input("Denumire Mașină / Utilaj *", key=f"{key_prefix}_den")
                st.text_input("Producător / Model", key=f"{key_prefix}_tip")
                st.text_input("Serie Fabricație", key=f"{key_prefix}_serie")

            with e2:
                st.selectbox(
                    "Frecvență / Tip Întreținere",
                    options=list(OPT_FRECVENTE),
                    key=f"{key_prefix}_frec",
                )
                st.number_input(
                    "Durata până la următoarea întreținere (zile)",
                    min_value=0,
                    step=PAS_INTERVAL_ZILE,
                    key=f"{key_prefix}_interval",
                )
                st.date_input(
                    "Ultima întreținere",
                    key=f"{key_prefix}_ultima",
                )

                if not fara_int_edit:
                    st.date_input(
                        "Data următoarei întrețineri",
                        key=f"{key_prefix}_data_urm",
                    )
                else:
                    st.caption("ℹ️ Mașina este marcată **Fără întreținere** — data următoarei întrețineri va fi golită.")

            b_save, b_del = st.columns([2, 1])
            b_save.form_submit_button(
                "💾 Salvează Modificările",
                type="primary",
                on_click=_actualizeaza_masina_cb,
                args=(mid, firma_id, ultima_are_valoare),
            )
            b_del.form_submit_button(
                "🗑️ Șterge Mașina",
                on_click=_sterge_masina_cb,
                args=(mid, firma_id, denumire_curenta),
            )

    with st.expander("🧩 Subansambluri, Subsubansambluri, Piese & Parametri", expanded=False):
        _randare_structura_ierarhica_masina(m, firma_id)

    with st.expander("🧾 Audituri, Reclamații Operatori & Subansambluri Note", expanded=False):
        _randare_istoric_audit_masina(m)

    _render_expander_alarme_masina(
        firma_id=firma_id,
        masina_id=mid,
        is_unlocked=_este_modul_deblocat(),
    )

    with st.expander("⚙️ CMMS, Parole & Seturi Parametri", expanded=False):
        render_sectiune_cmms_masina(
            firma_id=firma_id,
            masina_obj=m,
        )

    with st.expander("📐 Parametri Tehnici Echipament", expanded=False):
        _randare_parametri_echipament(m, firma_id)

    with st.expander("📁 Documente, Scheme Electrice & Poze", expanded=False):
        _randare_documente_echipament(m, firma_id)


def _randare_lista_utilaje(firma_id: int, sel_firma: str):
    st.markdown(f"#### 📋 Utilaje înregistrate — {sel_firma}")
    masini_firma = MasiniRepository.get_by_firma(firma_id) or []
    if not masini_firma:
        st.info("Nu există utilaje înregistrate pentru această firmă.")
        return

    activ_key = f"masina_activa_{firma_id}"
    masina_activa_id = st.session_state.get(activ_key)

    for m in masini_firma:
        mid = int(m["id"])
        este_fara = bool(m.get("fara_intretinere", False))
        profil_auto = AutovehiculeRepository.get_profil(mid, firma_id)
        auto_badge = "🚗 Auto • " if profil_auto.get("este_auto") else ""
        eticheta_int = "🚫 Fără întreținere" if este_fara else f"📅 Următoarea: {m.get('data_intretinere') or '-'}"
        este_deschis = masina_activa_id == mid

        with st.expander(f"⚙️ {auto_badge}{m.get('denumire')} ({eticheta_int})", expanded=este_deschis):
            if st.button(
                "🔼 Închide detaliile" if este_deschis else "✏️ Deschide structură, parametri & detalii",
                key=f"btn_toggle_{firma_id}_{mid}",
            ):
                st.session_state[activ_key] = None if este_deschis else mid
                st.rerun()

            if este_deschis:
                _randare_detalii_utilaj(m, firma_id)


def render_masini():
    st.subheader("⚙️ Gestiune Mașini / Utilaje")
    _afiseaza_feedback()

    ctx_activ = get_context_activ()
    if isinstance(ctx_activ, dict):
        firma_ctx = ctx_activ.get("firma") or ctx_activ.get("firma_ctx") or ctx_activ.get("firma_id")
        masina_ctx = ctx_activ.get("masina") or ctx_activ.get("masina_ctx") or ctx_activ.get("masina_id")
    elif isinstance(ctx_activ, (tuple, list)):
        firma_ctx = ctx_activ[0] if len(ctx_activ) > 0 else None
        masina_ctx = ctx_activ[1] if len(ctx_activ) > 1 else None
    else:
        firma_ctx, masina_ctx = None, None

    if firma_ctx is None or str(firma_ctx).strip() == "":
        st.info("ℹ️ Selectează o firmă din **Bara de context globală** de sus pentru a vedea sau gestiona utilajele.")
        return

    firme_db = FirmeRepository.get_all() or []
    if not firme_db:
        st.warning("⚠️ Nu există firme înregistrate în baza de date.")
        return

    firma_ctx_str = str(firma_ctx).strip()
    firma_ctx_norm = firma_ctx_str.lower()
    firma_ctx_id = int(firma_ctx_str) if firma_ctx_str.isdigit() else (int(firma_ctx) if isinstance(firma_ctx, int) else None)

    firma_obj = next(
        (
            f for f in firme_db
            if (firma_ctx_id is not None and f.get("id") is not None and int(f["id"]) == firma_ctx_id)
            or str(f.get("nume_firma") or "").strip().lower() == firma_ctx_norm
        ),
        None,
    )
    if not firma_obj:
        st.warning(f"⚠️ Firma din contextul global (**{firma_ctx}**) nu a fost găsită în nomenclator.")
        return

    firma_id = int(firma_obj["id"])
    sel_firma = str(firma_obj.get("nume_firma") or firma_ctx_str).strip()

    # Sincronizare opțională cu mașina din contextul global (o singură dată per firmă/mașină)
    activ_key = f"masina_activa_{firma_id}"
    sync_flag_key = f"_masini_ctx_sync_{firma_id}"
    if masina_ctx is not None and str(masina_ctx).strip() != "":
        masina_ctx_str = str(masina_ctx).strip()
        masina_ctx_norm = masina_ctx_str.lower()
        masina_ctx_id = int(masina_ctx_str) if masina_ctx_str.isdigit() else (int(masina_ctx) if isinstance(masina_ctx, int) else None)

        if st.session_state.get(sync_flag_key) != masina_ctx_norm:
            masini_firma = MasiniRepository.get_by_firma(firma_id) or []
            match_m = next(
                (
                    m for m in masini_firma
                    if (masina_ctx_id is not None and m.get("id") is not None and int(m["id"]) == masina_ctx_id)
                    or str(m.get("denumire") or "").strip().lower() == masina_ctx_norm
                ),
                None,
            )
            if match_m is not None:
                st.session_state[activ_key] = int(match_m["id"])
            st.session_state[sync_flag_key] = masina_ctx_norm

    st.caption(f"Firmă activă din context: **{sel_firma}**")

    st.markdown("---")
    _randare_formular_adaugare(firma_id)

    st.markdown("---")
    _randare_lista_utilaje(firma_id, sel_firma)

    if st.session_state.pop("masini_needs_rerun", False):
        st.rerun()