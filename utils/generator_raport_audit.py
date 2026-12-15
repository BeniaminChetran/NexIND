# ----------------------------------------------------------
# ------- utils/generator_raport_audit.py ------------------
# ----------------------------------------------------------

from __future__ import annotations

from io import BytesIO
import os
from typing import Any


def _gaseste_font_unicode() -> tuple[str, str]:
    """
    Caută un font TrueType cu suport complet pentru diacritice românești (ă, â, î, ș, ț).
    Dacă nu găsește, întoarce ('Helvetica', 'Helvetica-Bold').
    """
    candidati = [
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ),
        (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ),
        (
            "C:\\Windows\\Fonts\\arial.ttf",
            "C:\\Windows\\Fonts\\arialbd.ttf",
        ),
    ]
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        for reg_path, bold_path in candidati:
            if os.path.exists(reg_path) and os.path.exists(bold_path):
                pdfmetrics.registerFont(TTFont("AuditSans", reg_path))
                pdfmetrics.registerFont(TTFont("AuditSans-Bold", bold_path))
                return "AuditSans", "AuditSans-Bold"
    except Exception:
        pass

    return "Helvetica", "Helvetica-Bold"


def _escape_xml(val: Any, fallback: str = "-") -> str:
    txt = str(val if val is not None else "").strip()
    if not txt:
        txt = fallback
    txt = txt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return txt.replace("\n", "<br/>")


def _genereaza_cu_reportlab_tabele(date_audit: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    info = date_audit.get("info") or {}
    mec = date_audit.get("mecanica") or {}
    el = date_audit.get("electric") or {}
    auto = date_audit.get("automatizare") or {}
    ups = date_audit.get("ups_it") or {}
    masuri = list(date_audit.get("masuri_corective") or [])
    domenii = list(date_audit.get("rezumat_domenii") or [])
    conc = date_audit.get("concluzii") or {}

    font_reg, font_bold = _gaseste_font_unicode()
    usa_unicode = font_reg != "Helvetica"

    def _p_txt(val: Any, fallback: str = "-") -> str:
        s = str(val if val is not None else "").strip()
        if not s:
            s = fallback
        if not usa_unicode:
            s = s.translate(str.maketrans({
                "ă": "a", "â": "a", "î": "i", "ș": "s", "ț": "t",
                "Ă": "A", "Â": "A", "Î": "I", "Ș": "S", "Ț": "T",
                "–": "-", "—": "-", "•": "-", "„": '"', "”": '"', "’": "'",
            }))
        return _escape_xml(s, fallback=fallback)

    buf = BytesIO()
    margin = 12 * mm
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Raport de Audit Tehnic și Diagnosticare Echipament",
    )
    w_tot = A4[0] - 2 * margin
    styles = getSampleStyleSheet()

    navy = colors.HexColor("#1B365D")
    sub_bg = colors.HexColor("#E8EEF5")
    hdr_bg = colors.HexColor("#D9E2EC")
    border_col = colors.HexColor("#9FB3C8")
    warn_bg = colors.HexColor("#FFFBEB")

    st_banner_title = ParagraphStyle(
        "BannerTitle",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=12.5,
        leading=15,
        textColor=colors.white,
        alignment=1,
    )
    st_banner_sub = ParagraphStyle(
        "BannerSub",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#1B365D"),
        alignment=1,
    )
    st_sec_hdr = ParagraphStyle(
        "SecHdr",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=9.5,
        leading=12,
        textColor=colors.white,
    )
    st_sub_hdr = ParagraphStyle(
        "SubHdr",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=9.0,
        leading=11.5,
        textColor=colors.HexColor("#1B365D"),
    )
    st_cell = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=8.3,
        leading=10.8,
        textColor=colors.HexColor("#102A43"),
    )
    st_cell_b = ParagraphStyle(
        "CellB",
        parent=st_cell,
        fontName=font_bold,
    )
    st_cell_c = ParagraphStyle(
        "CellC",
        parent=st_cell,
        alignment=1,
    )
    st_cell_cb = ParagraphStyle(
        "CellCB",
        parent=st_cell_b,
        alignment=1,
    )

    def _capitol_bar(titlu: str) -> Table:
        t = Table([[Paragraph(_p_txt(titlu), st_sec_hdr)]], colWidths=[w_tot])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), navy),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        return t

    story: list[Any] = []

    # Antet principal
    banner = Table(
        [
            [Paragraph(_p_txt("RAPORT DE AUDIT TEHNIC ȘI DIAGNOSTICARE ECHIPAMENT"), st_banner_title)],
            [Paragraph(_p_txt("Evaluarea stării tehnice, constatarea neconformităților și planul de măsuri corective / modernizare"), st_banner_sub)],
        ],
        colWidths=[w_tot],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), navy),
        ("BACKGROUND", (0, 1), (0, 1), sub_bg),
        ("BOX", (0, 0), (-1, -1), 0.75, navy),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(banner)
    story.append(Spacer(1, 3 * mm))

    # 1. INFORMAȚII GENERALE RAPORT
    story.append(_capitol_bar("1. INFORMAȚII GENERALE RAPORT"))
    w_half = w_tot / 2.0
    nr_rap = _p_txt(info.get("nr_raport"), "_____")
    dt_rap = _p_txt(info.get("data_raport"), "____.____.202__")
    ref_fisa = _p_txt(info.get("referinta_fisa"), "FA-MEC-01")
    st_gen = _p_txt(info.get("status_general"), "Operațional / Cu restricții / Oprit")

    info_rows = [
        [
            Paragraph(f"<b>Beneficiar / Client:</b><br/>{_p_txt(info.get('beneficiar'), '')}", st_cell),
            Paragraph(f"<b>Nr. Raport / Data:</b><br/>{nr_rap} / {dt_rap}", st_cell),
        ],
        [
            Paragraph(f"<b>Echipament auditat:</b><br/>{_p_txt(info.get('echipament'), '')}", st_cell),
            Paragraph(f"<b>Model / Serie:</b><br/>{_p_txt(info.get('model_serie'), '')}", st_cell),
        ],
        [
            Paragraph(f"<b>Locație / Secție:</b><br/>{_p_txt(info.get('locatie_sectie'), '')}", st_cell),
            Paragraph(f"<b>Referință Fișă Audit:</b><br/>{ref_fisa}", st_cell),
        ],
        [
            Paragraph(f"<b>Echipa de audit:</b><br/>{_p_txt(info.get('echipa_audit'), '')}", st_cell),
            Paragraph(f"<b>Status general utilaj:</b><br/>{st_gen}", st_cell),
        ],
    ]
    t_info = Table(info_rows, colWidths=[w_half, w_half])
    t_info.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, border_col),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t_info)

    reclamatii = str(info.get("reclamatii_operatori") or "").strip()
    if reclamatii:
        t_rec = Table(
            [[Paragraph(f"<b>Probleme reclamate de operatori:</b><br/>{_p_txt(reclamatii)}", st_cell)]],
            colWidths=[w_tot],
        )
        t_rec.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), warn_bg),
            ("GRID", (0, 0), (-1, -1), 0.6, border_col),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(t_rec)

    story.append(Spacer(1, 3 * mm))

    # 2. REZUMAT EXECUTIV ȘI SCOR DE STARE TEHNICĂ
    story.append(_capitol_bar("2. REZUMAT EXECUTIV ȘI SCOR DE STARE TEHNICĂ"))
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph(
        _p_txt(
            "Prezentul raport sintetizează constatările tehnice obținute în urma auditului efectuat asupra "
            "echipamentului, incluzând verificările mecanice, analiza cutiei de viteze, scanarea termografică "
            "a tabloului electric, diagnoza PLC / variatoarelor de frecvență și evaluarea infrastructurii de "
            "rezervă și IT."
        ),
        st_cell,
    ))
    story.append(Spacer(1, 1.5 * mm))

    rez_data = [[
        Paragraph(_p_txt("Domeniu auditat"), st_cell_b),
        Paragraph(_p_txt("Stare generală"), st_cell_cb),
        Paragraph(_p_txt("Nivel risc"), st_cell_cb),
        Paragraph(_p_txt("Observație cheie"), st_cell_b),
    ]]
    for d in domenii:
        rez_data.append([
            Paragraph(_p_txt(d.get("domeniu")), st_cell),
            Paragraph(_p_txt(d.get("stare"), "Bună"), st_cell_c),
            Paragraph(_p_txt(d.get("risc"), "Scăzut"), st_cell_c),
            Paragraph(_p_txt(d.get("observatie"), ""), st_cell),
        ])

    t_rez = Table(
        rez_data,
        colWidths=[w_tot * 0.34, w_tot * 0.16, w_tot * 0.15, w_tot * 0.35],
        repeatRows=1,
    )
    t_rez.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
        ("GRID", (0, 0), (-1, -1), 0.6, border_col),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_rez)
    story.append(Spacer(1, 3 * mm))

    # 3. CONSTATĂRI DETALIATE PE SUBSISTEME
    story.append(_capitol_bar("3. CONSTATĂRI DETALIATE PE SUBSISTEME"))
    story.append(Spacer(1, 1.5 * mm))

    def _subcapitol_table(titlu_sub: str, elemente: list[tuple[str, Any]]) -> Table:
        linii_html = []
        for eticheta, val in elemente:
            v_str = _p_txt(val, "-")
            linii_html.append(f"• <b>{_p_txt(eticheta)}:</b> {v_str}")
        corp_html = "<br/>".join(linii_html)
        tbl = Table(
            [
                [Paragraph(_p_txt(titlu_sub), st_sub_hdr)],
                [Paragraph(corp_html, st_cell)],
            ],
            colWidths=[w_tot],
        )
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), sub_bg),
            ("GRID", (0, 0), (-1, -1), 0.6, border_col),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        return tbl

    story.append(_subcapitol_table(
        "3.1. Starea mecanică, ghidaje și cutie de viteze",
        [
            ("Subansambluri / stare ulei & lubrifiere", mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere")),
            ("Măsurători jocuri (comparator)", mec.get("masuratori_jocuri")),
            ("Comportament în funcționare", mec.get("comportament_functionare")),
        ],
    ))
    story.append(Spacer(1, 2 * mm))

    story.append(_subcapitol_table(
        "3.2. Tablou electric și concluzii termoviziune (IR)",
        [
            ("Tablouri, componente & zone fierbinți identificate", el.get("tablouri_componente") or el.get("zone_fierbinti")),
            ("Temperaturi înregistrate / IR", el.get("temperaturi_ir")),
            ("Conformitate electrică și siguranță", el.get("conformitate_siguranta")),
        ],
    ))
    story.append(Spacer(1, 2 * mm))

    story.append(_subcapitol_table(
        "3.3. Automatizare (PLC, Ladder Diagram și Variatoare de Frecvență)",
        [
            ("Diagnosticare PLC", auto.get("diagnostic_plc")),
            ("Diagnosticare Variatoare", auto.get("diagnostic_variatoare")),
            ("Recomandări diagnoză", auto.get("recomandari_diagnoza")),
        ],
    ))
    story.append(Spacer(1, 2 * mm))

    story.append(_subcapitol_table(
        "3.4. Putere de rezervă (UPS) și infrastructură IT",
        [
            ("Continuitate alimentare", ups.get("continuitate_ups")),
            ("Conectivitate și rețea", ups.get("conectivitate_retea")),
        ],
    ))
    story.append(Spacer(1, 3 * mm))

    # 4. PLAN DE MĂSURI CORECTIVE ȘI RECOMANDĂRI
    story.append(_capitol_bar("4. PLAN DE MĂSURI CORECTIVE ȘI RECOMANDĂRI"))
    story.append(Spacer(1, 1.5 * mm))

    while len(masuri) < 5:
        idx_n = len(masuri) + 1
        masuri.append({
            "nr": idx_n,
            "masura": "",
            "prioritate": "Urgent (0-7 zile)" if idx_n <= 2 else ("Mediu (30 zile)" if idx_n <= 4 else "Planificat / Pilot"),
            "termen": "",
            "responsabil": "Client / Furnizor",
        })

    mas_data = [[
        Paragraph(_p_txt("Nr."), st_cell_cb),
        Paragraph(_p_txt("Măsură corectivă / Intervenție propusă"), st_cell_b),
        Paragraph(_p_txt("Prioritate"), st_cell_cb),
        Paragraph(_p_txt("Termen propus"), st_cell_cb),
        Paragraph(_p_txt("Responsabil"), st_cell_cb),
    ]]
    for idx, m in enumerate(masuri, start=1):
        mas_data.append([
            Paragraph(f"{m.get('nr') or idx}.", st_cell_cb),
            Paragraph(_p_txt(m.get("masura"), ""), st_cell),
            Paragraph(_p_txt(m.get("prioritate"), "-"), st_cell_c),
            Paragraph(_p_txt(m.get("termen"), ""), st_cell_c),
            Paragraph(_p_txt(m.get("responsabil"), "Client / Furnizor"), st_cell_c),
        ])

    t_mas = Table(
        mas_data,
        colWidths=[w_tot * 0.06, w_tot * 0.44, w_tot * 0.18, w_tot * 0.14, w_tot * 0.18],
        repeatRows=1,
    )
    t_mas.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
        ("GRID", (0, 0), (-1, -1), 0.6, border_col),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_mas)
    story.append(Spacer(1, 3 * mm))

    # 5. CONCLUZII FINALE ȘI OPȚIUNI DE CONTINUARE PENTRU CLIENT
    story.append(_capitol_bar("5. CONCLUZII FINALE ȘI OPȚIUNI DE CONTINUARE PENTRU CLIENT"))
    story.append(Spacer(1, 1.5 * mm))

    t_opt = Table(
        [
            [
                Paragraph(_p_txt("Opțiunea A: Intervenții punctuale imediate"), st_cell_b),
                Paragraph(_p_txt("Opțiunea B: Proiect pilot de modernizare și monitorizare"), st_cell_b),
            ],
            [
                Paragraph(_p_txt(conc.get("optiunea_a")), st_cell),
                Paragraph(_p_txt(conc.get("optiunea_b")), st_cell),
            ],
        ],
        colWidths=[w_half, w_half],
    )
    t_opt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
        ("GRID", (0, 0), (-1, -1), 0.6, border_col),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t_opt)
    story.append(Spacer(1, 3 * mm))

    aud_block = (
        f"Nume și prenume: {_p_txt(conc.get('auditor_nume'), '___________________________')}<br/>"
        f"Funcția: {_p_txt(conc.get('auditor_functie'), '___________________________________')}<br/>"
        f"Data și semnătura: {_p_txt(conc.get('auditor_data_semnatura'), '__________________________')}"
    )
    ben_block = (
        f"Nume și prenume: {_p_txt(conc.get('beneficiar_nume'), '___________________________')}<br/>"
        f"Funcția: {_p_txt(conc.get('beneficiar_functie'), '___________________________________')}<br/>"
        f"Data și semnătura: {_p_txt(conc.get('beneficiar_data_semnatura'), '__________________________')}"
    )
    t_semn = Table(
        [
            [
                Paragraph(_p_txt("Elaborat și aprobat (Auditor / Consultant Tehnic)"), st_cell_b),
                Paragraph(_p_txt("Acceptat (Beneficiar / Manager Mentenanță)"), st_cell_b),
            ],
            [
                Paragraph(aud_block, st_cell),
                Paragraph(ben_block, st_cell),
            ],
        ],
        colWidths=[w_half, w_half],
    )
    t_semn.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), sub_bg),
        ("GRID", (0, 0), (-1, -1), 0.6, border_col),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t_semn)

    doc.build(story)
    return buf.getvalue()


def genereaza_pdf_raport_audit(date_audit: dict[str, Any]) -> bytes:
    return _genereaza_cu_reportlab_tabele(date_audit or {})