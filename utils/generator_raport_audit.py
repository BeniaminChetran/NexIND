# ----------------------------------------------------------
# ------- utils/generator_raport_audit.py ------------------
# ----------------------------------------------------------

from __future__ import annotations

from io import BytesIO
from typing import Any


def _curata_pdf_text(val: Any) -> str:
    txt = str(val or "")
    # Înlocuim diacriticele românești pentru compatibilitate sigură cu fonturile standard PDF
    map_diacritice = str.maketrans({
        "ă": "a",
        "â": "a",
        "î": "i",
        "ș": "s",
        "ț": "t",
        "Ă": "A",
        "Â": "A",
        "Î": "I",
        "Ș": "S",
        "Ț": "T",
    })
    return txt.translate(map_diacritice)


def genereaza_pdf_raport_audit(date_audit: dict[str, Any]) -> bytes:
    """
    Generează PDF-ul raportului de audit tehnic (folosind fpdf2 dacă este instalat,
    sau reportlab ca alternativă).
    """
    info = date_audit.get("info") or {}
    domenii = date_audit.get("rezumat_domenii") or []
    mec = date_audit.get("mecanica") or {}
    el = date_audit.get("electric") or {}
    auto = date_audit.get("automatizare") or {}
    ups = date_audit.get("ups_it") or {}
    masuri = date_audit.get("masuri_corective") or []
    conc = date_audit.get("concluzii") or {}

    try:
        from fpdf import FPDF  # type: ignore

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=14)
        pdf.add_page()

        def _titlu_sectiune(titlu: str) -> None:
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_fill_color(230, 236, 245)
            pdf.cell(0, 7, _curata_pdf_text(titlu), ln=True, fill=True)
            pdf.ln(1)

        def _linie_camp(eticheta: str, valoare: Any) -> None:
            pdf.set_font("Helvetica", "B", 9)
            pdf.write(5, _curata_pdf_text(f"{eticheta}: "))
            pdf.set_font("Helvetica", "", 9)
            pdf.multi_cell(0, 5, _curata_pdf_text(valoare or "-"))

        pdf.set_font("Helvetica", "B", 14)
        pdf.multi_cell(0, 7, _curata_pdf_text("RAPORT DE AUDIT TEHNIC SI DIAGNOSTICARE ECHIPAMENT"))
        pdf.set_font("Helvetica", "I", 9)
        pdf.multi_cell(
            0,
            5,
            _curata_pdf_text(
                "Evaluarea starii tehnice, constatarea neconformitatilor si planul de masuri corective / modernizare"
            ),
        )

        _titlu_sectiune("1. INFORMATII GENERALE RAPORT")
        _linie_camp("Beneficiar / Client", info.get("beneficiar"))
        _linie_camp("Nr. Raport / Data", f"{info.get('nr_raport') or '-'} / {info.get('data_raport') or '-'}")
        _linie_camp("Echipament auditat", info.get("echipament"))
        _linie_camp("Model / Serie", info.get("model_serie"))
        _linie_camp("Locatie / Sectie", info.get("locatie_sectie"))
        _linie_camp("Referinta Fisa Audit", info.get("referinta_fisa"))
        _linie_camp("Echipa de audit", info.get("echipa_audit"))
        _linie_camp("Status general utilaj", info.get("status_general"))

        _titlu_sectiune("2. REZUMAT EXECUTIV SI SCOR DE STARE TEHNICA")
        for d in domenii:
            _linie_camp(
                d.get("domeniu") or "Domeniu",
                f"Stare: {d.get('stare') or '-'} | Risc: {d.get('risc') or '-'} | Obs: {d.get('observatie') or '-'}",
            )

        _titlu_sectiune("3. CONSTATARI DETALIATE PE SUBSISTEME")
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _curata_pdf_text("3.1. Mecanica, ghidaje si cutie de viteze"), ln=True)
        _linie_camp("Ulei si lubrifiere", mec.get("ulei_lubrifiere"))
        _linie_camp("Masuratori jocuri", mec.get("masuratori_jocuri"))
        _linie_camp("Comportament in functionare", mec.get("comportament_functionare"))

        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _curata_pdf_text("3.2. Tablou electric si termoviziune (IR)"), ln=True)
        _linie_camp("Zone fierbinti", el.get("zone_fierbinti"))
        _linie_camp("Temperaturi inregistrate", el.get("temperaturi_ir"))
        _linie_camp("Conformitate si siguranta", el.get("conformitate_siguranta"))

        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _curata_pdf_text("3.3. Automatizare (PLC, Ladder si Variatoare)"), ln=True)
        _linie_camp("Diagnosticare PLC", auto.get("diagnostic_plc"))
        _linie_camp("Diagnosticare Variatoare", auto.get("diagnostic_variatoare"))
        _linie_camp("Recomandari diagnoza", auto.get("recomandari_diagnoza"))

        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _curata_pdf_text("3.4. Putere de rezerva (UPS) si infrastructura IT"), ln=True)
        _linie_camp("Continuitate alimentare / UPS", ups.get("continuitate_ups"))
        _linie_camp("Conectivitate si retea", ups.get("conectivitate_retea"))

        _titlu_sectiune("4. PLAN DE MASURI CORECTIVE SI RECOMANDARI")
        for idx, m in enumerate(masuri, start=1):
            if not any(str(m.get(k) or "").strip() for k in ("masura", "termen")):
                continue
            _linie_camp(
                f"#{m.get('nr') or idx} [{m.get('prioritate') or '-'}] ({m.get('responsabil') or '-'}, Termen: {m.get('termen') or '-'})",
                m.get("masura"),
            )

        _titlu_sectiune("5. CONCLUZII FINALE, OPTIUNI DE CONTINUARE SI SEMNATURI")
        _linie_camp("Optiunea A (Interventii punctuale imediate)", conc.get("optiunea_a"))
        _linie_camp("Optiunea B (Proiect pilot de modernizare si monitorizare)", conc.get("optiunea_b"))
        _linie_camp(
            "Auditor / Consultant Tehnic",
            f"{conc.get('auditor_nume') or '________________'} | Functia: {conc.get('auditor_functie') or '________________'} | Data/Semnatura: {conc.get('auditor_data_semnatura') or '________________'}",
        )
        _linie_camp(
            "Beneficiar / Manager Mentenanta",
            f"{conc.get('beneficiar_nume') or '________________'} | Functia: {conc.get('beneficiar_functie') or '________________'} | Data/Semnatura: {conc.get('beneficiar_data_semnatura') or '________________'}",
        )

        out = pdf.output(dest="S")
        if isinstance(out, (bytes, bytearray)):
            return bytes(out)
        return str(out).encode("latin-1", errors="replace")
    except ImportError:
        pass

    # Fallback ReportLab dacă fpdf2 nu este instalat
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    y = height - 40

    def _scrie(linie: str, bold: bool = False) -> None:
        nonlocal y
        if y < 45:
            c.showPage()
            y = height - 40
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10 if bold else 9)
        for parte in _curata_pdf_text(linie).splitlines() or [""]:
            c.drawString(40, y, parte[:115])
            y -= 14

    _scrie("RAPORT DE AUDIT TEHNIC SI DIAGNOSTICARE ECHIPAMENT", bold=True)
    _scrie(f"Beneficiar: {info.get('beneficiar') or '-'} | Raport: {info.get('nr_raport') or '-'} | Data: {info.get('data_raport') or '-'}")
    _scrie(f"Echipament: {info.get('echipament') or '-'} | Model/Serie: {info.get('model_serie') or '-'} | Status: {info.get('status_general') or '-'}")
    y -= 6
    _scrie("2. REZUMAT DOMENII", bold=True)
    for d in domenii:
        _scrie(f"- {d.get('domeniu')}: Stare={d.get('stare')} | Risc={d.get('risc')} | {d.get('observatie') or ''}")
    y -= 6
    _scrie("3. CONSTATARI SUBSISTEME", bold=True)
    _scrie(f"Mecanica: {mec.get('ulei_lubrifiere') or ''} | {mec.get('masuratori_jocuri') or ''} | {mec.get('comportament_functionare') or ''}")
    _scrie(f"Electric / IR: {el.get('zone_fierbinti') or ''} | {el.get('temperaturi_ir') or ''} | {el.get('conformitate_siguranta') or ''}")
    _scrie(f"PLC / Variatoare: {auto.get('diagnostic_plc') or ''} | {auto.get('diagnostic_variatoare') or ''} | {auto.get('recomandari_diagnoza') or ''}")
    _scrie(f"UPS / IT: {ups.get('continuitate_ups') or ''} | {ups.get('conectivitate_retea') or ''}")
    y -= 6
    _scrie("4. MASURI CORECTIVE", bold=True)
    for m in masuri:
        if str(m.get("masura") or "").strip():
            _scrie(f"- [{m.get('prioritate')}] {m.get('masura')} (Termen: {m.get('termen') or '-'}, Resp: {m.get('responsabil') or '-'})")
    y -= 6
    _scrie("5. CONCLUZII & SEMNATURI", bold=True)
    _scrie("Optiunea A:", bold=True)
    _scrie(conc.get("optiunea_a") or "")
    _scrie("Optiunea B:", bold=True)
    _scrie(conc.get("optiunea_b") or "")
    _scrie(f"Auditor: {conc.get('auditor_nume') or '-'} ({conc.get('auditor_functie') or '-'}) | Beneficiar: {conc.get('beneficiar_nume') or '-'} ({conc.get('beneficiar_functie') or '-'})")

    c.save()
    return buf.getvalue()