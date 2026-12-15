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
        "–": "-",
        "—": "-",
        "•": "-",
        "„": '"',
        "”": '"',
        "’": "'",
    })
    return txt.translate(map_diacritice)


def _fmt_val(val: Any, fallback: str = "-") -> str:
    s = str(val or "").strip()
    return _curata_pdf_text(s) if s else fallback


def _calculeaza_inaltime_rand(pdf: Any, texte: list[str], latimi: list[float], line_h: float = 4.6, pad_v: float = 2.4) -> float:
    max_lines = 1
    for txt, w in zip(texte, latimi):
        w_util = max(8.0, float(w) - 3.0)
        linii_paragrafe = (txt or "-").splitlines() or ["-"]
        total_l = 0
        for p in linii_paragrafe:
            if not p.strip():
                total_l += 1
                continue
            cuvinte = p.split(" ")
            linie_curenta = ""
            for cuv in cuvinte:
                test = f"{linie_curenta} {cuv}".strip()
                if pdf.get_string_width(test) <= w_util:
                    linie_curenta = test
                else:
                    if linie_curenta:
                        total_l += 1
                    linie_curenta = cuv
            if linie_curenta:
                total_l += 1
        if total_l > max_lines:
            max_lines = total_l
    return max(7.0, max_lines * line_h + pad_v)


def _deseneaza_rand_tabel(
    pdf: Any,
    texte: list[str],
    latimi: list[float],
    *,
    bold: list[bool] | None = None,
    fill_rgb: tuple[int, int, int] | None = None,
    text_rgb: tuple[int, int, int] = (20, 25, 35),
    font_size: float = 8.5,
    line_h: float = 4.4,
    pad_v: float = 2.4,
    aligns: list[str] | None = None,
) -> None:
    pdf.set_font("Helvetica", "", font_size)
    h_rand = _calculeaza_inaltime_rand(pdf, texte, latimi, line_h=line_h, pad_v=pad_v)

    if pdf.get_y() + h_rand > pdf.h - pdf.b_margin:
        pdf.add_page()

    x_start = pdf.l_margin
    y_start = pdf.get_y()
    pdf.set_draw_color(160, 172, 190)
    pdf.set_text_color(*text_rgb)

    x_cur = x_start
    for idx, (txt, w) in enumerate(zip(texte, latimi)):
        is_b = bold[idx] if bold and idx < len(bold) else False
        al = aligns[idx] if aligns and idx < len(aligns) else "L"
        pdf.set_font("Helvetica", "B" if is_b else "", font_size)

        if fill_rgb is not None:
            pdf.set_fill_color(*fill_rgb)
            pdf.rect(x_cur, y_start, w, h_rand, style="DF")
        else:
            pdf.rect(x_cur, y_start, w, h_rand, style="D")

        pdf.set_xy(x_cur + 1.5, y_start + (pad_v / 2.0))
        pdf.multi_cell(
            w=max(6.0, w - 3.0),
            h=line_h,
            text=txt if txt.strip() else "-",
            border=0,
            align=al,
        )
        x_cur += w

    pdf.set_xy(x_start, y_start + h_rand)
    pdf.set_text_color(20, 25, 35)


def _deseneaza_bara_capitol(pdf: Any, titlu: str, w_total: float) -> None:
    if pdf.get_y() + 14.0 > pdf.h - pdf.b_margin:
        pdf.add_page()
    pdf.ln(3.0)
    pdf.set_x(pdf.l_margin)
    pdf.set_fill_color(24, 54, 96)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(
        w=w_total,
        h=7.2,
        text="  " + _curata_pdf_text(titlu),
        border=0,
        fill=True,
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_text_color(20, 25, 35)
    pdf.ln(1.2)


def _deseneaza_subcapitol_box(pdf: Any, titlu_sub: str, elemente: list[tuple[str, str]], w_total: float) -> None:
    if pdf.get_y() + 18.0 > pdf.h - pdf.b_margin:
        pdf.add_page()

    pdf.ln(1.8)
    pdf.set_x(pdf.l_margin)
    pdf.set_fill_color(233, 240, 249)
    pdf.set_draw_color(160, 172, 190)
    pdf.set_text_color(20, 45, 85)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(
        w=w_total,
        h=6.4,
        text="  " + _curata_pdf_text(titlu_sub),
        border="LTR",
        fill=True,
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_text_color(20, 25, 35)

    linii_continut: list[str] = []
    for eticheta, val in elemente:
        v_curat = _fmt_val(val, "-")
        if "\n" in v_curat:
            linii_continut.append(f"- {eticheta}:\n{v_curat}")
        else:
            linii_continut.append(f"- {eticheta}: {v_curat}")

    corp_text = "\n".join(linii_continut)
    _deseneaza_rand_tabel(
        pdf,
        [_curata_pdf_text(corp_text)],
        [w_total],
        bold=[False],
        fill_rgb=(255, 255, 255),
        font_size=8.6,
        line_h=4.5,
        pad_v=3.0,
    )


def _genereaza_cu_fpdf(date_audit: dict[str, Any]) -> bytes:
    from fpdf import FPDF  # type: ignore

    info = date_audit.get("info") or {}
    mec = date_audit.get("mecanica") or {}
    el = date_audit.get("electric") or {}
    auto = date_audit.get("automatizare") or {}
    ups = date_audit.get("ups_it") or {}
    masuri = list(date_audit.get("masuri_corective") or [])
    domenii = list(date_audit.get("rezumat_domenii") or [])
    conc = date_audit.get("concluzii") or {}

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(left=12.0, top=12.0, right=12.0)
    pdf.set_auto_page_break(auto=True, margin=13.0)
    pdf.add_page()
    w_tot = float(pdf.w) - float(pdf.l_margin) - float(pdf.r_margin)  # ~186 mm

    # ---------------- ANTET RAPORT ----------------
    pdf.set_fill_color(24, 54, 96)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(
        w=w_tot,
        h=9.0,
        text=_curata_pdf_text("RAPORT DE AUDIT TEHNIC SI DIAGNOSTICARE ECHIPAMENT"),
        align="C",
        fill=True,
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_fill_color(233, 240, 249)
    pdf.set_text_color(30, 50, 80)
    pdf.set_font("Helvetica", "I", 8.8)
    pdf.cell(
        w=w_tot,
        h=6.2,
        text=_curata_pdf_text(
            "Evaluarea starii tehnice, constatarea neconformitatilor si planul de masuri corective / modernizare"
        ),
        align="C",
        fill=True,
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_text_color(20, 25, 35)

    # ---------------- 1. INFORMATII GENERALE RAPORT ----------------
    _deseneaza_bara_capitol(pdf, "1. INFORMATII GENERALE RAPORT", w_tot)
    w_col_info = [w_tot / 2.0, w_tot / 2.0]

    nr_rap = _fmt_val(info.get("nr_raport"), "_____")
    dt_rap = _fmt_val(info.get("data_raport"), "____.____.202__")
    ref_fisa = _fmt_val(info.get("referinta_fisa"), "FA-MEC-01")
    st_gen = _fmt_val(info.get("status_general"), "Operational / Cu restrictii / Oprit")

    randuri_info = [
        (
            f"Beneficiar / Client:\n{_fmt_val(info.get('beneficiar'))}",
            f"Nr. Raport / Data:\n{nr_rap} / {dt_rap}",
        ),
        (
            f"Echipament auditat:\n{_fmt_val(info.get('echipament'))}",
            f"Model / Serie:\n{_fmt_val(info.get('model_serie'))}",
        ),
        (
            f"Locatie / Sectie:\n{_fmt_val(info.get('locatie_sectie'))}",
            f"Referinta Fisa Audit:\n{ref_fisa}",
        ),
        (
            f"Echipa de audit:\n{_fmt_val(info.get('echipa_audit'))}",
            f"Status general utilaj:\n{st_gen}",
        ),
    ]
    for stg, dr in randuri_info:
        _deseneaza_rand_tabel(
            pdf,
            [stg, dr],
            w_col_info,
            bold=[False, False],
            font_size=8.6,
            line_h=4.5,
            pad_v=2.6,
        )

    reclamatii = str(info.get("reclamatii_operatori") or "").strip()
    if reclamatii:
        _deseneaza_rand_tabel(
            pdf,
            [_curata_pdf_text(f"Probleme reclamate de operatori:\n{reclamatii}")],
            [w_tot],
            bold=[False],
            fill_rgb=(252, 248, 236),
            font_size=8.5,
            line_h=4.5,
            pad_v=2.6,
        )

    # ---------------- 2. REZUMAT EXECUTIV SI SCOR DE STARE TEHNICA ----------------
    _deseneaza_bara_capitol(pdf, "2. REZUMAT EXECUTIV SI SCOR DE STARE TEHNICA", w_tot)
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "", 8.4)
    pdf.multi_cell(
        w=w_tot,
        h=4.3,
        text=_curata_pdf_text(
            "Prezentul raport sintetizeaza constatarile tehnice obtinute in urma auditului efectuat asupra "
            "echipamentului, incluzand verificarile mecanice, analiza cutiei de viteze, scanarea termograficа "
            "a tabloului electric, diagnoza PLC / variatoarelor de frecventa si evaluarea infrastructurii de "
            "rezerva si IT."
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(1.5)

    w_rez = [w_tot * 0.34, w_tot * 0.16, w_tot * 0.15, w_tot * 0.35]
    _deseneaza_rand_tabel(
        pdf,
        ["Domeniu auditat", "Stare generala", "Nivel risc", "Observatie cheie"],
        w_rez,
        bold=[True, True, True, True],
        fill_rgb=(222, 232, 246),
        font_size=8.5,
        aligns=["L", "C", "C", "L"],
    )
    for d in domenii:
        _deseneaza_rand_tabel(
            pdf,
            [
                _fmt_val(d.get("domeniu")),
                _fmt_val(d.get("stare"), "Buna"),
                _fmt_val(d.get("risc"), "Scazut"),
                _fmt_val(d.get("observatie"), ""),
            ],
            w_rez,
            bold=[False, True, True, False],
            font_size=8.4,
            aligns=["L", "C", "C", "L"],
        )

    # ---------------- 3. CONSTATARI DETALIATE PE SUBSISTEME ----------------
    _deseneaza_bara_capitol(pdf, "3. CONSTATARI DETALIATE PE SUBSISTEME", w_tot)

    _deseneaza_subcapitol_box(
        pdf,
        "3.1. Starea mecanica, ghidaje si cutie de viteze",
        [
            (
                "Subansambluri, axe, ghidaje, role & lubrifiere",
                mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere"),
            ),
            ("Masuratori jocuri / tolerante (comparator)", mec.get("masuratori_jocuri")),
            ("Comportament in functionare", mec.get("comportament_functionare")),
        ],
        w_tot,
    )

    _deseneaza_subcapitol_box(
        pdf,
        "3.2. Tablou electric si concluzii termoviziune (IR)",
        [
            (
                "Tablouri, circuite, componente & zone fierbinti identificate",
                el.get("tablouri_componente") or el.get("zone_fierbinti"),
            ),
            ("Temperaturi inregistrate / masuratori IR", el.get("temperaturi_ir")),
            ("Conformitate electrica si siguranta", el.get("conformitate_siguranta")),
        ],
        w_tot,
    )

    _deseneaza_subcapitol_box(
        pdf,
        "3.3. Automatizare (PLC, Ladder Diagram si Variatoare de Frecventa)",
        [
            ("Diagnosticare PLC", auto.get("diagnostic_plc")),
            ("Diagnosticare Variatoare", auto.get("diagnostic_variatoare")),
            ("Recomandari diagnoza", auto.get("recomandari_diagnoza")),
        ],
        w_tot,
    )

    _deseneaza_subcapitol_box(
        pdf,
        "3.4. Putere de rezerva (UPS) si infrastructura IT",
        [
            ("Continuitate alimentare", ups.get("continuitate_ups")),
            ("Conectivitate si retea", ups.get("conectivitate_retea")),
        ],
        w_tot,
    )

    # ---------------- 4. PLAN DE MASURI CORECTIVE SI RECOMANDARI ----------------
    _deseneaza_bara_capitol(pdf, "4. PLAN DE MASURI CORECTIVE SI RECOMANDARI", w_tot)
    w_mas = [w_tot * 0.06, w_tot * 0.44, w_tot * 0.18, w_tot * 0.14, w_tot * 0.18]
    _deseneaza_rand_tabel(
        pdf,
        ["Nr.", "Masura corectiva / Interventie propusa", "Prioritate", "Termen propus", "Responsabil"],
        w_mas,
        bold=[True, True, True, True, True],
        fill_rgb=(222, 232, 246),
        font_size=8.4,
        aligns=["C", "L", "C", "C", "C"],
    )

    while len(masuri) < 5:
        idx_n = len(masuri) + 1
        masuri.append({
            "nr": idx_n,
            "masura": "",
            "prioritate": "Urgent (0-7 zile)" if idx_n <= 2 else ("Mediu (30 zile)" if idx_n <= 4 else "Planificat / Pilot"),
            "termen": "",
            "responsabil": "Client / Furnizor",
        })

    for idx, m in enumerate(masuri, start=1):
        _deseneaza_rand_tabel(
            pdf,
            [
                f"{m.get('nr') or idx}.",
                _fmt_val(m.get("masura"), ""),
                _fmt_val(m.get("prioritate"), "-"),
                _fmt_val(m.get("termen"), ""),
                _fmt_val(m.get("responsabil"), "Client / Furnizor"),
            ],
            w_mas,
            bold=[True, False, False, False, False],
            font_size=8.3,
            aligns=["C", "L", "C", "C", "C"],
        )

    # ---------------- 5. CONCLUZII FINALE SI OPTIUNI DE CONTINUARE ----------------
    _deseneaza_bara_capitol(pdf, "5. CONCLUZII FINALE SI OPTIUNI DE CONTINUARE PENTRU CLIENT", w_tot)
    w_conc = [w_tot / 2.0, w_tot / 2.0]
    _deseneaza_rand_tabel(
        pdf,
        [
            "Optiunea A: Interventii punctuale imediate",
            "Optiunea B: Proiect pilot de modernizare si monitorizare",
        ],
        w_conc,
        bold=[True, True],
        fill_rgb=(222, 232, 246),
        font_size=8.5,
    )
    _deseneaza_rand_tabel(
        pdf,
        [
            _fmt_val(conc.get("optiunea_a")),
            _fmt_val(conc.get("optiunea_b")),
        ],
        w_conc,
        bold=[False, False],
        font_size=8.3,
        line_h=4.4,
    )

    pdf.ln(3.0)
    _deseneaza_rand_tabel(
        pdf,
        [
            "Elaborat si aprobat (Auditor / Consultant Tehnic)",
            "Acceptat (Beneficiar / Manager Mentenanta)",
        ],
        w_conc,
        bold=[True, True],
        fill_rgb=(233, 240, 249),
        font_size=8.5,
    )
    semn_aud = (
        f"Nume si prenume: {_fmt_val(conc.get('auditor_nume'), '___________________________')}\n"
        f"Functia: {_fmt_val(conc.get('auditor_functie'), '___________________________________')}\n"
        f"Data si semnatura: {_fmt_val(conc.get('auditor_data_semnatura'), '__________________________')}"
    )
    semn_ben = (
        f"Nume si prenume: {_fmt_val(conc.get('beneficiar_nume'), '___________________________')}\n"
        f"Functia: {_fmt_val(conc.get('beneficiar_functie'), '___________________________________')}\n"
        f"Data si semnatura: {_fmt_val(conc.get('beneficiar_data_semnatura'), '__________________________')}"
    )
    _deseneaza_rand_tabel(
        pdf,
        [semn_aud, semn_ben],
        w_conc,
        bold=[False, False],
        font_size=8.4,
        line_h=5.2,
        pad_v=3.5,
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
    _scrie("1. INFORMATII GENERALE RAPORT", bold=True)
    _scrie(f"Beneficiar: {info.get('beneficiar') or '-'} | Nr. Raport / Data: {info.get('nr_raport') or '-'} / {info.get('data_raport') or '-'}")
    _scrie(f"Echipament: {info.get('echipament') or '-'} | Model/Serie: {info.get('model_serie') or '-'}")
    _scrie(f"Locatie/Sectie: {info.get('locatie_sectie') or '-'} | Referinta: {info.get('referinta_fisa') or '-'}")
    _scrie(f"Echipa audit: {info.get('echipa_audit') or '-'} | Status: {info.get('status_general') or '-'}")
    if info.get("reclamatii_operatori"):
        _scrie("Probleme reclamate de operatori:", bold=True)
        _scrie(str(info.get("reclamatii_operatori")))

    y -= 6
    _scrie("2. REZUMAT EXECUTIV SI SCOR DE STARE TEHNICA", bold=True)
    for d in domenii:
        _scrie(f"- {d.get('domeniu')}: Stare={d.get('stare')} | Risc={d.get('risc')} | {d.get('observatie') or ''}")

    y -= 6
    _scrie("3. CONSTATARI DETALIATE PE SUBSISTEME", bold=True)
    _scrie("3.1. Starea mecanica, ghidaje si cutie de viteze", bold=True)
    _scrie(mec.get("subansambluri_stare") or mec.get("ulei_lubrifiere") or "-")
    _scrie("3.2. Tablou electric si concluzii termoviziune (IR)", bold=True)
    _scrie(el.get("tablouri_componente") or el.get("zone_fierbinti") or "-")
    _scrie("3.3. Automatizare (PLC, Ladder Diagram si Variatoare)", bold=True)
    _scrie(f"{auto.get('diagnostic_plc') or ''} | {auto.get('diagnostic_variatoare') or ''}")
    _scrie("3.4. Putere de rezerva (UPS) si infrastructura IT", bold=True)
    _scrie(f"{ups.get('continuitate_ups') or ''} | {ups.get('conectivitate_retea') or ''}")

    y -= 6
    _scrie("4. PLAN DE MASURI CORECTIVE SI RECOMANDARI", bold=True)
    for idx, m in enumerate(masuri, start=1):
        _scrie(f"{idx}. [{m.get('prioritate')}] {m.get('masura') or '-'} | Termen: {m.get('termen') or '-'} | Resp: {m.get('responsabil') or '-'}")

    y -= 6
    _scrie("5. CONCLUZII FINALE SI OPTIUNI DE CONTINUARE PENTRU CLIENT", bold=True)
    _scrie("Optiunea A:", bold=True)
    _scrie(conc.get("optiunea_a") or "")
    _scrie("Optiunea B:", bold=True)
    _scrie(conc.get("optiunea_b") or "")
    _scrie(f"Auditor: {conc.get('auditor_nume') or '______'} | Beneficiar: {conc.get('beneficiar_nume') or '______'}")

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