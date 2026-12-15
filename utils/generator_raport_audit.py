# ----------------------------------------------------------
# ------- utils/generator_raport_audit.py ------------------
# ----------------------------------------------------------

from __future__ import annotations

from io import BytesIO
from typing import Any


def _curata_pdf_text(val: Any) -> str:
    txt = str(val or "")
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


def _genereaza_cu_fpdf(date_audit: dict[str, Any]) -> bytes:
    from fpdf import FPDF  # type: ignore

    info = date_audit.get("info") or {}
    mec = date_audit.get("mecanica") or {}
    el = date_audit.get("electric") or {}
    auto = date_audit.get("automatizare") or {}
    ups = date_audit.get("ups_it") or {}
    masuri = date_audit.get("masuri_corective") or []
    domenii = date_audit.get("rezumat_domenii") or []
    conc = date_audit.get("concluzii") or {}

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(left=15.0, top=15.0, right=15.0)
    pdf.set_auto_page_break(auto=True, margin=15.0)
    pdf.add_page()
    w_lin = max(50.0, float(pdf.w) - float(pdf.l_margin) - float(pdf.r_margin))

    def _bloc(text: Any, size: int = 9, bold: bool = False, italic: bool = False, h: float = 5.0) -> None:
        stil = ("B" if bold else "") + ("I" if italic else "")
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", stil, size)
        continut = _curata_pdf_text(text).strip() or "-"
        pdf.multi_cell(w=w_lin, h=h, text=continut, new_x="LMARGIN", new_y="NEXT")

    def _sectiune(titlu: str) -> None:
        pdf.ln(3.0)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_fill_color(230, 236, 245)
        pdf.cell(w=w_lin, h=7.0, text=_curata_pdf_text(titlu), fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.0)

    def _camp(eticheta: str, val: Any) -> None:
        v = str(val).strip() if val is not None and str(val).strip() != "" else "-"
        if "\n" in v:
            _bloc(f"{eticheta}:", size=9, bold=True, h=5.0)
            _bloc(v, size=9, bold=False, h=4.8)
        else:
            _bloc(f"{eticheta}: {v}", size=9, bold=False, h=5.0)

    _bloc("RAPORT DE AUDIT TEHNIC SI DIAGNOSTICARE ECHIPAMENT", size=13, bold=True, h=7.0)
    _bloc(
        "Evaluarea starii tehnice, constatarea neconformitatilor si planul de masuri corective / modernizare",
        size=9,
        italic=True,
        h=5.0,
    )

    _sectiune("1. INFORMATII GENERALE & PROBLEME RECLAMATE DE OPERATORI")
    _camp("Beneficiar / Client", info.get("beneficiar"))
    _camp("Nr. Raport / Data", f"{info.get('nr_raport') or '-'} / {info.get('data_raport') or '-'}")
    _camp("Echipament auditat", info.get("echipament"))
    _camp("Model / Serie", info.get("model_serie"))
    _camp("Locatie / Sectie", info.get("locatie_sectie"))
    _camp("Referinta Fisa Audit", info.get("referinta_fisa"))
    _camp("Echipa de audit", info.get("echipa_audit"))
    _camp("Status general utilaj", info.get("status_general"))
    _camp("Probleme reclamate de operatori", info.get("reclamatii_operatori"))

    _sectiune("2. MECANICA (SUBANSAMBLURI, AXE, GHIDAJE, ROLE & LUBRIFIERE)")
    _camp("Subansambluri si starea lor", mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere"))
    _camp("Masuratori jocuri / tolerante", mec.get("masuratori_jocuri"))
    _camp("Comportament in functionare", mec.get("comportament_functionare"))

    _sectiune("3. TABLOU ELECTRIC & TERMOVIZIUNE (IR)")
    _camp("Tablouri, circuite si componente", el.get("tablouri_componente") or el.get("zone_fierbinti"))
    _camp("Temperaturi IR / masuratori", el.get("temperaturi_ir"))
    _camp("Conformitate si siguranta", el.get("conformitate_siguranta"))

    _sectiune("4. AUTOMATIZARE (PLC, LADDER & VARIATOARE)")
    _camp("Diagnosticare PLC", auto.get("diagnostic_plc"))
    _camp("Diagnosticare Variatoare", auto.get("diagnostic_variatoare"))
    _camp("Recomandari diagnoza", auto.get("recomandari_diagnoza"))

    _sectiune("5. PUTERE DE REZERVA (UPS) & INFRASTRUCTURA IT")
    _camp("Continuitate alimentare / UPS", ups.get("continuitate_ups"))
    _camp("Conectivitate si retea", ups.get("conectivitate_retea"))

    _sectiune("6. PLAN DE MASURI CORECTIVE SI RECOMANDARI")
    for idx, m in enumerate(masuri, start=1):
        if not any(str(m.get(k) or "").strip() for k in ("masura", "termen")):
            continue
        _camp(
            f"#{m.get('nr') or idx} [{m.get('prioritate') or '-'}] ({m.get('responsabil') or '-'}, Termen: {m.get('termen') or '-'})",
            m.get("masura"),
        )

    _sectiune("7. REZUMAT EXECUTIV SI SCOR DE STARE TEHNICA")
    for d in domenii:
        _camp(
            d.get("domeniu") or "Domeniu",
            f"Stare: {d.get('stare') or '-'} | Risc: {d.get('risc') or '-'} | Obs: {d.get('observatie') or '-'}",
        )

    _sectiune("8. CONCLUZII FINALE, OPTIUNI DE CONTINUARE SI SEMNATURI")
    _camp("Optiunea A (Interventii punctuale imediate)", conc.get("optiunea_a"))
    _camp("Optiunea B (Proiect pilot de modernizare si monitorizare)", conc.get("optiunea_b"))
    _camp(
        "Auditor / Consultant Tehnic",
        f"{conc.get('auditor_nume') or '________________'} | Functia: {conc.get('auditor_functie') or '________________'} | Data/Semnatura: {conc.get('auditor_data_semnatura') or '________________'}",
    )
    _camp(
        "Beneficiar / Manager Mentenanta",
        f"{conc.get('beneficiar_nume') or '________________'} | Functia: {conc.get('beneficiar_functie') or '________________'} | Data/Semnatura: {conc.get('beneficiar_data_semnatura') or '________________'}",
    )

    out = pdf.output()
    if isinstance(out, (bytes, bytearray)):
        return bytes(out)
    return str(out).encode("latin-1", errors="replace")


def _genereaza_cu_reportlab(date_audit: dict[str, Any]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    info = date_audit.get("info") or {}
    mec = date_audit.get("mecanica") or {}
    el = date_audit.get("electric") or {}
    auto = date_audit.get("automatizare") or {}
    ups = date_audit.get("ups_it") or {}
    masuri = date_audit.get("masuri_corective") or []
    domenii = date_audit.get("rezumat_domenii") or []
    conc = date_audit.get("concluzii") or {}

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
    if info.get("reclamatii_operatori"):
        _scrie("Probleme reclamate de operatori:", bold=True)
        _scrie(str(info.get("reclamatii_operatori")))
    y -= 6
    _scrie("2. MECANICA", bold=True)
    _scrie(mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere") or "-")
    y -= 6
    _scrie("3. ELECTRIC / IR", bold=True)
    _scrie(el.get("tablouri_componente") or el.get("zone_fierbinti") or "-")
    y -= 6
    _scrie("4. PLC / VARIATOARE", bold=True)
    _scrie(f"{auto.get('diagnostic_plc') or ''} | {auto.get('diagnostic_variatoare') or ''}")
    y -= 6
    _scrie("5. UPS / IT", bold=True)
    _scrie(f"{ups.get('continuitate_ups') or ''} | {ups.get('conectivitate_retea') or ''}")
    y -= 6
    _scrie("6. MASURI CORECTIVE", bold=True)
    for m in masuri:
        if str(m.get("masura") or "").strip():
            _scrie(f"- [{m.get('prioritate')}] {m.get('masura')} (Termen: {m.get('termen') or '-'}, Resp: {m.get('responsabil') or '-'})")
    y -= 6
    _scrie("7. REZUMAT & SCOR", bold=True)
    for d in domenii:
        _scrie(f"- {d.get('domeniu')}: Stare={d.get('stare')} | Risc={d.get('risc')} | {d.get('observatie') or ''}")
    y -= 6
    _scrie("8. CONCLUZII & SEMNATURI", bold=True)
    _scrie(conc.get("optiunea_a") or "")
    _scrie(conc.get("optiunea_b") or "")

    c.save()
    return buf.getvalue()


def genereaza_pdf_raport_audit(date_audit: dict[str, Any]) -> bytes:
    for generator in (_genereaza_cu_fpdf, _genereaza_cu_reportlab):
        try:
            data = generator(date_audit)
            if data:
                return data
        except Exception:
            continue

    info = (date_audit or {}).get("info") or {}
    text_simpla = _curata_pdf_text(
        f"Raport Audit - Beneficiar: {info.get('beneficiar') or '-'} | Echipament: {info.get('echipament') or '-'}"
    ).replace("(", "[").replace(")", "]")
    stream = f"BT /F1 12 Tf 40 750 Td ({text_simpla[:120]}) Tj ET".encode("latin-1", errors="replace")
    return (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        b"4 0 obj << /Length " + str(len(stream)).encode("ascii") + b" >> stream\n" + stream + b"\nendstream endobj\n"
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
        b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n0000000330 00000 n \n"
        b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n400\n%%EOF"
    )