"""Synthetic protocols in other layouts (owner's protocols of 2026-11-23 show them; the text here
is invented): a Word protocol with heading styles, label/value tables, superscript footnote marks
and two study phases; a short PDF "PK memo" protocol with a cohort table, a collection-times table,
struck-through (amended) text and superscripts."""

from __future__ import annotations

import io


def word_protocol() -> bytes:
    from docx import Document

    d = Document()
    d.add_paragraph("A 10-Day Oral Toxicity Study of EX-77 in Beagle Dogs, Non-GLP")
    d.add_heading("Table of Contents", 1)
    d.add_paragraph("1 Proposed Study Schedule 4")
    d.add_heading("Proposed Study Schedule", 1)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = (
        "Experimental Starting Date:",
        "Phase I: 04 JAN 2027 (Animal Arrival)",
    )
    t.cell(1, 0).text, t.cell(1, 1).text = "Dose Initiation:", "Phase I: 11 JAN 2027"
    d.add_heading("Experimental Design", 1)
    d.add_heading("Phase I: Single Dose Escalation", 2)
    g = d.add_table(rows=4, cols=5)
    for c, h in enumerate(
        ["Group", "Treatment", "Route", "Dose Level (mg/kg)", "Number of Animals"]
    ):
        cell = g.cell(0, c)
        cell.text = h
    run = g.cell(0, 4).paragraphs[0].add_run("a")
    run.font.superscript = True
    for c, h in enumerate(["", "", "", "", "Males"]):
        g.cell(1, c).text = h
    for r, row in enumerate(
        [["1", "EX-77", "IV", "1", "2"], ["2", "EX-77", "PO", "10", "2"]], start=2
    ):
        for c, v in enumerate(row):
            g.cell(r, c).text = v
    d.add_heading("Phase II: 10-Day Repeat Dose", 2)
    g2 = d.add_table(rows=3, cols=4)
    for c, h in enumerate(["Group", "Treatment", "Dose Level (mg/kg)", "Males"]):
        g2.cell(0, c).text = h
    for r, row in enumerate(
        [["3", "Vehicle", "0", "3"], ["4", "EX-77", "30", "3"]], start=1
    ):
        for c, v in enumerate(row):
            g2.cell(r, c).text = v
    d.add_heading("Test System", 1)
    s = d.add_table(rows=2, cols=2)
    s.cell(0, 0).text, s.cell(0, 1).text = "Species", "Canis familiaris (Dog)"
    s.cell(1, 0).text, s.cell(1, 1).text = "Strain/Breed", "Beagle"
    d.add_heading("Mortality Checks", 2)
    d.add_paragraph(
        "All animals will be observed for mortality and moribundity at least twice daily."
    )
    d.add_heading("Food Consumption (Phase II Only)", 2)
    d.add_paragraph("Food consumption will be measured daily for all Phase II animals.")
    d.add_heading("Sample Collection", 2)
    k = d.add_table(rows=2, cols=2)
    k.cell(0, 0).text, k.cell(0, 1).text = (
        "Collection Interval",
        "Day 1: 1, 4 and 24 hours post-dose",
    )
    k.cell(1, 0).text, k.cell(1, 1).text = "Site of Collection", "Cephalic vein"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def memo_pdf() -> bytes:
    """Two pages: a title block, a cohort table, a collection-times table; an amended dose (old value
    struck through) and a footnote mark in superscript."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=letter)

    def text(x, y, s, bold=False, size=10):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x, y, s)

    def grid(x0, y0, widths, heights):
        xs = [x0]
        for w in widths:
            xs.append(xs[-1] + w)
        ys = [y0]
        for h in heights:
            ys.append(ys[-1] - h)
        return xs, ys

    text(
        72,
        740,
        "Pharmacokinetics of EX-12 following a Single IM Dose to Rats",
        bold=True,
    )
    text(72, 700, "Study Design", bold=True)
    xs, ys = grid(72, 690, [150, 80, 70, 120], [20, 30, 30])
    for y in (ys[0], ys[1], ys[3]):
        c.line(xs[0], y, xs[-1], y)
    c.line(xs[0], ys[2], xs[1], ys[2])  # the other cells span both cohort rows
    for x in xs:
        c.line(x, ys[0], x, ys[3])
    for i, h in enumerate(["Cohort / N / Sex", "Test Article", "Dose (mg)", "Vehicle"]):
        text(xs[i] + 3, ys[0] - 14, h, size=9)
    text(xs[0] + 3, ys[1] - 18, "Cohort 1: N=2 male, N=2 female", size=8)
    text(xs[0] + 3, ys[2] - 18, "Cohort 2: N=2 male, N=2 female", size=8)
    text(xs[1] + 3, ys[1] - 18, "EX-12", size=9)
    text(
        xs[2] + 3, ys[1] - 18, "5.0", size=9
    )  # struck through: the amended dose is 2.5
    c.line(xs[2] + 2, ys[1] - 15, xs[2] + 20, ys[1] - 15)
    text(xs[2] + 24, ys[1] - 18, "2.5", size=9)
    text(xs[3] + 3, ys[1] - 18, "Saline", size=9)
    text(72, 580, "Sample Collection", bold=True)
    xs, ys = grid(72, 570, [100, 300], [20, 20, 20])
    for y in ys:
        c.line(xs[0], y, xs[-1], y)
    for x in xs:
        c.line(x, ys[0], x, ys[-1])
    text(xs[0] + 3, ys[0] - 14, "Matrix", size=9)
    text(xs[1] + 3, ys[0] - 14, "Collection Times (postdose)", size=9)
    text(xs[0] + 3, ys[1] - 14, "Plasma", size=9)
    text(xs[1] + 3, ys[1] - 14, "5min, 30min, 2h and 24h (terminal)", size=9)
    text(xs[0] + 3, ys[2] - 14, "Plasma", size=9)
    text(xs[1] + 3, ys[2] - 14, "15min, 1h, 4h and 24h (terminal)", size=9)
    text(72, 480, "Animal Weights", bold=True)
    text(72, 466, "Animals will be weighed on the morning of dose administration.")
    text(72, 440, "Clinical Observations", bold=True)
    text(
        72,
        426,
        "Clinical observations will be conducted prior to dosing and at every blood collection",
    )
    text(72, 412, "timepoint.")
    text(72, 386, "Animals", bold=True)
    text(72, 372, "8 naive SD rats")
    c.setFont("Helvetica", 6)
    c.drawString(
        72 + c.stringWidth("8 naive SD rats", "Helvetica", 10), 376, "a"
    )  # footnote mark
    c.showPage()
    text(72, 740, "Report", bold=True)
    text(72, 726, "A memo-style report will be provided.")
    c.save()
    return out.getvalue()
