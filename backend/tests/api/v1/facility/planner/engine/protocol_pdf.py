"""Draws the synthetic protocol (tests/synthetic/p1_protocol.html) as a PDF laid out like a real
one: a cover page, a running header on every page, bold numbered headings and ruled tables.
Made at test time with reportlab, so no PDF file is kept in the repository."""

from __future__ import annotations

import io
from html.parser import HTMLParser
from pathlib import Path

SOURCE = Path(__file__).parent / "synthetic" / "p1_protocol.html"


class _Blocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[tuple] = []  # ("p", text, bold) | ("table", rows)
        self._text: list[str] | None = None
        self._bold = False
        self._rows: list[list[tuple[str, int, int]]] | None = None
        self._cell: tuple[list[str], int, int] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._rows = []
        elif tag == "tr" and self._rows is not None:
            self._rows.append([])
        elif tag == "td":
            self._cell = ([], int(a.get("rowspan", 1)), int(a.get("colspan", 1)))
        elif tag == "p":
            self._text, self._bold = [], False
        elif tag == "strong":
            self._bold = True

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None:
            self._rows[-1].append(
                ("".join(self._cell[0]).strip(), self._cell[1], self._cell[2])
            )
            self._cell = None
        elif tag == "table":
            self.out.append(("table", self._rows))
            self._rows = None
        elif tag == "p" and self._text is not None:
            self.out.append(("p", "".join(self._text).strip(), self._bold))
            self._text = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell[0].append(data)
        elif self._text is not None:
            self._text.append(data)


def protocol_pdf(source: Path = SOURCE, cover: bool = True) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    p = _Blocks()
    p.feed(source.read_text())
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=13)
    head = ParagraphStyle(
        "h", fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=8
    )
    cell = ParagraphStyle("t", fontName="Helvetica", fontSize=8, leading=10)
    cover_style = ParagraphStyle(
        "c", fontName="Helvetica-Bold", fontSize=14, leading=18, alignment=1
    )
    story: list = []
    blocks = p.out
    title = blocks[0][1]
    if cover:
        story += [
            Spacer(1, 200),
            Paragraph("STUDY PROTOCOL", cover_style),
            Spacer(1, 30),
            Paragraph(title, cover_style),
            Spacer(1, 30),
            Paragraph("Example Test Facility Study No. EX-0001", body),
            PageBreak(),
        ]
    else:
        story.append(Paragraph(title, body))
    n = 0
    for b in blocks[1:]:
        if b[0] == "p":
            if b[2]:
                n += 1
                story.append(Paragraph(f"{n}. {b[1].rstrip(':')}", head))
            else:
                story.append(Paragraph(b[1], body))
            continue
        rows = b[1]
        width = max(sum(c[2] for c in r) for r in rows)
        grid = [[""] * width for _ in rows]
        taken = [[False] * width for _ in rows]
        spans = []
        for ri, r in enumerate(rows):
            ci = 0
            for text, rs, cs in r:
                while taken[ri][ci]:
                    ci += 1
                grid[ri][ci] = Paragraph(text, cell)
                for dr in range(rs):
                    for dc in range(cs):
                        taken[ri + dr][ci + dc] = True
                if rs > 1 or cs > 1:
                    spans.append(("SPAN", (ci, ri), (ci + cs - 1, ri + rs - 1)))
                ci += cs
        t = Table(grid, colWidths=[468 / width] * width if width > 2 else [150, 318])
        t.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                    ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
                    *spans,
                ]
            )
        )
        story += [Spacer(1, 4), t, Spacer(1, 4)]

    def header(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(
            72, 760, f"Example Test Facility    Study No. EX-0001    Page {doc.page}"
        )

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, topMargin=90).build(
        story, onFirstPage=header, onLaterPages=header
    )
    return out.getvalue()
