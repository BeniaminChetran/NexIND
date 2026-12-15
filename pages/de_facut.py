# ---------------------------------------------------------
# SECȚIUNEA 3: TAB REVIZUIRE LA BIROU (LISTE CU MEMO COMPLET)
# ---------------------------------------------------------

def _extrage_data_limita_task(raw_data) -> datetime.date:
    limita_dt = _parse_data_si_ora_limita(raw_data, datetime.time(23, 59, 59))
    if limita_dt is not None:
        return limita_dt.date()
    return datetime.date.today() + datetime.timedelta(days=3)


def _extrage_ora_limita_task(raw_ora) -> datetime.time:
    if raw_ora is None or not str(raw_ora).strip():
        return datetime.time(17, 0)
    if isinstance(raw_ora, datetime.time):
        return raw_ora.replace(second=0, microsecond=0)
    if isinstance(raw_ora, datetime.datetime):
        return raw_ora.time().replace(second=0, microsecond=0)
    s_t = str(raw_ora).strip()[:8]
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.datetime.strptime(s_t, fmt).time().replace(second=0, microsecond=0)
        except Exception:
            continue
    return datetime.time(17, 0)


def _aplica_rutare_birou(
    task_row: dict,
    destinatie: str,
    stare_noua: str,
    text_complet: str,
    data_limita_noua: datetime.date | None = None,
    ora_limita_noua: datetime.time | None = None,
) -> None:
    tid = int(task_row["id"])
    firma_n = str(task_row.get("firma") or "").strip() or "Client general"
    fid = _to_int_or_none(task_row.get("firma_id"))
    masina_n = str(task_row.get("masina") or "").strip() or "-- Fără mașină (opțional) --"
    mid = _to_int_or_none(task_row.get("masina_id"))

    termen_data_final = data_limita_noua or _extrage_data_limita_task(task_row.get("de_facut_pana_la"))
    termen_ora_final = ora_limita_noua or _extrage_ora_limita_task(task_row.get("ora_limita"))

    try:
        TaskuriVizitaRepository.update(
            tid,
            text_complet,
            stare_noua,
            de_facut_pana_la=termen_data_final,
            ora_limita=termen_ora_final,
        )
    except TypeError:
        TaskuriVizitaRepository.update(
            tid,
            text_complet,
            stare_noua,
            de_facut_pana_la=termen_data_final,
        )

    if destinatie == "Trimite la Piese / Comandă":
        NecesarPieseRepository.noteaza_piesa_pe_teren(
            firma_client=firma_n,
            firma_id=fid,
            denumire_piesa=text_complet[:120],
            cantitate=1.0,
            masina=masina_n,
            cod_producator="",
            prioritate_piesa="Urgent" if stare_noua == "Urgent" else "Normal",
            status_comanda="De căutat",
            observatii=text_complet,
        )
        _goleste_cache_piese_si_rfq()
    elif destinatie == "Trimite la Ofertă Client" and _HAS_CERERI_REPO and CereriOfertaRepository is not None:
        CereriOfertaRepository.creeaza_cerere(
            firma_nume=firma_n,
            firma_id=fid,
            masina_nume=masina_n,
            masina_id=mid,
            termen_raspuns=datetime.date.today() + datetime.timedelta(days=2),
            observatii=text_complet,
            linii_piese=[
                {
                    "piesa_id": None,
                    "denumire_piesa": text_complet[:120],
                    "cod_producator": "",
                    "piese_inlocuitoare": "",
                    "cantitate": 1.0,
                    "pret_unitar": 0.0,
                    "moneda": "EUR",
                    "termen_livrare_zile": "",
                }
            ],
            furnizori_selectati=[],
        )
        _goleste_cache_piese_si_rfq()
    elif destinatie == "Trimite la Intervenție / Raport":
        st.session_state["nav_categorie_principala"] = "🛠️ 2. Execuție & Rapoarte"
        st.session_state["nav_submeniu_activ"] = "📝 Intervenții"
        st.session_state["interventie_prefill_firma"] = firma_n
        st.session_state["interventie_prefill_masina"] = "" if masina_n.startswith("--") else masina_n
        st.session_state["interventie_prefill_descriere"] = text_complet

    _goleste_cache_taskuri()


def _randeaza_carduri_revizuire_birou(task_list: list[dict], prefix_grp: str):
    acum = datetime.datetime.now()
    for t in sorted(task_list, key=_cheie_sortare_task):
        tid = int(t["id"])
        termen_str = formateaza_termen_complet(t.get("de_facut_pana_la"), t.get("ora_limita"))
        masina_str = f" • {t.get('masina')}" if t.get("masina") else ""
        stare_act = normalizeaza_stare_task_vizita(t.get("stare"))
        nota_init = str(t.get("note_vizita") or "")
        overdue_lbl = " • **OVERDUE**" if _este_task_overdue(t, acum) else ""
        data_init = _extrage_data_limita_task(t.get("de_facut_pana_la"))
        ora_init = _extrage_ora_limita_task(t.get("ora_limita"))

        with st.container(border=True):
            st.markdown(
                f"**{t.get('firma') or 'Fără firmă'}**{masina_str} • "
                f"Data: `{str(t.get('data_vizita') or '')[:10]}` • "
                f"Termen: **`{termen_str}`** • Stare: **`{stare_act}`**{overdue_lbl}"
            )
            nota_edit = st.text_area(
                "Text complet notiță / task",
                value=nota_init,
                height=130,
                key=f"birou_memo_{prefix_grp}_{tid}",
            )

            c_dt, c_hr, c_st, c_dest, c_save, c_del = st.columns(
                [1.25, 1.05, 1.35, 1.65, 1.15, 0.7],
                vertical_alignment="bottom",
            )
            with c_dt:
                data_limita_noua = st.date_input(
                    "Data termen",
                    value=data_init,
                    key=f"birou_data_{prefix_grp}_{tid}",
                )
            with c_hr:
                ora_limita_noua = st.time_input(
                    "Ora limită",
                    value=ora_init,
                    key=f"birou_ora_{prefix_grp}_{tid}",
                )
            with c_st:
                idx_st = OPTIUNI_STARE_TASK_VIZITA.index(stare_act) if stare_act in OPTIUNI_STARE_TASK_VIZITA else 0
                stare_noua = st.selectbox(
                    "Stare nouă",
                    options=OPTIUNI_STARE_TASK_VIZITA,
                    index=idx_st,
                    key=f"birou_stare_{prefix_grp}_{tid}",
                )
            with c_dest:
                dest_noua = st.selectbox(
                    "Trimite / Rutare",
                    options=OPTIUNI_DESTINATIE_BIROU,
                    key=f"birou_dest_{prefix_grp}_{tid}",
                )
            with c_save:
                if st.button("💾 Aplică", key=f"birou_save_{prefix_grp}_{tid}", type="primary", use_container_width=True):
                    text_final = str(nota_edit or "").strip()
                    if not text_final:
                        st.error("⚠️ Textul notiței nu poate fi gol.")
                    else:
                        _aplica_rutare_birou(
                            t,
                            dest_noua,
                            stare_noua,
                            text_final,
                            data_limita_noua=data_limita_noua,
                            ora_limita_noua=ora_limita_noua,
                        )
                        _rerun_app(f"✅ Actualizat #{tid} ({stare_noua} • {dest_noua}).")
            with c_del:
                if st.button("🗑️", key=f"birou_del_{prefix_grp}_{tid}", help="Șterge notița", use_container_width=True):
                    TaskuriVizitaRepository.delete(tid)
                    _goleste_cache_taskuri()
                    _rerun_app("🗑️ Notiță ștearsă.")


def render_revizuire_birou_taskuri(taskuri: list[dict]):
    st.subheader("📥 Revizuire la Birou — Notițe & Task-uri (Text Complet)")
    st.caption("Vezi toată nota într-un câmp mare, îi ajustezi termenul și starea, și decizi unde o trimiți după întoarcerea de pe teren.")

    if not taskuri:
        st.info("Nu există notițe sau task-uri de revizuit.")
        return

    firme_disp = ["Toate firmele"] + sorted({
        str(t.get("firma") or "").strip() for t in taskuri if str(t.get("firma") or "").strip()
    })
    cf1, cf2, cf3 = st.columns([1.4, 1.4, 1.6])
    with cf1:
        sel_firma = st.selectbox("Firmă", options=firme_disp, key="birou_filtru_firma")
    with cf2:
        sel_stare = st.selectbox(
            "Stare",
            options=["Active (fără Finalizat)", "Overdue", "Toate"] + OPTIUNI_STARE_TASK_VIZITA,
            key="birou_filtru_stare",
        )
    with cf3:
        cautare = st.text_input("Caută în text / firmă / utilaj", placeholder="cuvânt cheie...", key="birou_cautare").strip().lower()

    acum = datetime.datetime.now()
    filtrate = []
    for t in taskuri:
        fn = str(t.get("firma") or "").strip()
        mn = str(t.get("masina") or "").strip()
        nt = str(t.get("note_vizita") or "")
        st_t = normalizeaza_stare_task_vizita(t.get("stare"))
        is_ov = _este_task_overdue(t, acum)

        if sel_firma != "Toate firmele" and fn != sel_firma:
            continue
        if sel_stare == "Active (fără Finalizat)" and st_t == "Finalizat":
            continue
        if sel_stare == "Overdue" and not is_ov:
            continue
        if sel_stare not in ("Active (fără Finalizat)", "Overdue", "Toate") and st_t != sel_stare:
            continue
        if cautare and cautare not in nt.lower() and cautare not in fn.lower() and cautare not in mn.lower():
            continue
        filtrate.append(t)

    if not filtrate:
        st.info("Nu există notițe pentru filtrele alese.")
        return

    urg_b = [t for t in filtrate if t.get("stare") == "Urgent" or _este_task_overdue(t, acum)]
    norm_b = [t for t in filtrate if t not in urg_b and t.get("stare") != "Finalizat"]
    fin_b = [t for t in filtrate if t.get("stare") == "Finalizat"]

    if urg_b:
        st.markdown("#### 🟠 Urgente / Overdue")
        _randeaza_carduri_revizuire_birou(urg_b, "urg")

    if norm_b:
        st.markdown("#### 🟡 În lucru / Normale")
        _randeaza_carduri_revizuire_birou(norm_b, "norm")

    if fin_b:
        with st.expander(f"✅ Finalizate ({len(fin_b)})", expanded=False):
            _randeaza_carduri_revizuire_birou(fin_b, "fin")
            