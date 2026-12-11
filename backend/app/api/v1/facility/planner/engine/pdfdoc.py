"""PDF → canonical HTML (owner, 2026-11-23: protocols arrive as signed PDFs).

Uses pdfplumber when it is installed (tables kept as grids, bold lines as headings); otherwise
falls back to plain text through pypdf. What comes out is the same canonical HTML a Word file
gives, so the same reader reads it:

* running page headers and footers (text repeated on most pages) are dropped, as are
  table-of-contents lines (dot leaders);
* a bold short line is a heading: written as "<strong>Heading:</strong>" so the reader's
  sections pick it up; leading section numbers ("8.2.1") are dropped;
* lines are joined into paragraphs; a bullet starts a new one;
* a two-column table whose first column is a short label ("Collection Interval", "Number of
  Animals") becomes "Label: value" paragraphs in the current section; lines in a cell that sit
  apart become separate items ("; ");
* any other table is kept as a grid (merged cells as colspan / rowspan); a table inside another
  table's cell is written out after that row.
"""

from __future__ import annotations

import html
import io
import re
from collections import Counter

BULLET = re.compile(r"^\s*[•●▪◦\-–]\s+")
NUMBERED = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+(?=[A-Za-z(])")
DOTS = re.compile(r"\.{6,}\s*\d+\s*$")
PAGE_NO = re.compile(
    r"\bpage\s+\d+(\s+of\s+\d+)?\b", re.I
)  # "Page 3 of 40": a running header or footer
ITEM_GAP = 15.0  # points between lines in a cell that start a new item
PARA_GAP = 16.0  # points between lines that start a new paragraph
TITLE_PAGE_LINES = 40  # a first page with more lines than this is content, not a cover


def _esc(s: str) -> str:
    return html.escape(s, quote=False)


def _norm(s: str) -> str:
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", s)).strip().lower()


def _bold(line: dict) -> bool:
    chars = [c for c in line.get("chars", []) if c["text"].strip()]
    return bool(chars) and all("bold" in c.get("fontname", "").lower() for c in chars)


def _clean_page(page):
    """The page without struck-through text (an amendment's removals) and without superscript
    footnote marks ("Controlᵈ", "Animalsᵃ,ᵇ"), which would otherwise run into the words."""
    chars = page.chars
    if not chars:
        return page
    # Thin horizontal strokes: struck-through text has one across the middle of its characters.
    strokes = [
        (o["x0"], o["x1"], (o["top"] + o["bottom"]) / 2)
        for o in page.lines + page.rects
        if abs(o["bottom"] - o["top"]) <= 1.5 and o["x1"] - o["x0"] > 2
    ]
    drop: set[tuple] = set()
    prev = None  # the last character kept
    last_x1 = None  # where the previous character (kept or not) ends
    for c in chars:
        gap_from = last_x1 if last_x1 is not None else (prev["x1"] if prev else 0)
        last_x1 = c["x1"]
        key = (round(c["x0"], 2), round(c["top"], 2), c["text"])
        h = c["bottom"] - c["top"]
        mid = (c["x0"] + c["x1"]) / 2
        if c["text"].strip() and any(
            x0 <= mid <= x1 and c["top"] + 0.3 * h <= y <= c["bottom"] - 0.25 * h
            for x0, x1, y in strokes
        ):
            drop.add(key)
            continue
        if (
            prev is not None
            and c["text"].strip()
            and prev["text"].strip()
            and c.get("size", 0) <= 0.75 * prev.get("size", 0)
            and c["bottom"] < prev["bottom"] - 0.2 * (prev["bottom"] - prev["top"])
            and -1.0 <= c["x0"] - gap_from < 3
        ):
            drop.add(key)
            continue  # stays "prev": a mark of several characters ("a,b") is dropped whole
        prev = c
    if not drop:
        return page
    return page.filter(
        lambda o: o.get("object_type") != "char"
        or (round(o["x0"], 2), round(o["top"], 2), o["text"]) not in drop
    )


def _first_word_width(line: dict) -> float:
    """Width of the line's first word (PDFs often have no space characters: a gap ends a word)."""
    x1 = None
    for c in line.get("chars") or []:
        if c["text"].isspace():
            if x1 is not None:
                break
            continue
        if x1 is not None and c["x0"] - x1 > 0.2 * (c.get("size") or 10):
            break
        x1 = c["x1"]
    return (x1 - line["x0"]) if x1 is not None else 0.0


def _inside(inner: tuple, outer: tuple, pad: float = 1.0) -> bool:
    return (
        inner[0] >= outer[0] - pad
        and inner[1] >= outer[1] - pad
        and inner[2] <= outer[2] + pad
        and inner[3] <= outer[3] + pad
    )


def _cell_text(page, bbox: tuple | None) -> str:
    """A cell's text: wrapped lines joined with spaces, lines set apart joined with '; '."""
    if not bbox:
        return ""
    try:
        lines = page.crop(bbox).extract_text_lines()
    except ValueError:
        return ""
    parts: list[str] = []
    last_bottom = None
    for ln in lines:
        t = ln["text"].strip()
        if not t:
            continue
        if (
            parts
            and last_bottom is not None
            and ln["top"] - last_bottom < ITEM_GAP - 11
        ):
            parts[-1] = parts[-1] + " " + t
        else:
            parts.append(t)
        last_bottom = ln["bottom"]
    return "; ".join(parts)


def _grid_html(rows: list[list[str | None]]) -> str:
    """Rows from pdfplumber (None = covered by a merged cell) → a table with colspan / rowspan."""
    n = max((len(r) for r in rows), default=0)
    rows = [list(r) + [None] * (n - len(r)) for r in rows]
    span: dict[tuple[int, int], list[int]] = {}  # (r, c) -> [rowspan, colspan]
    owner: dict[tuple[int, int], tuple[int, int]] = {}
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v is not None:
                span[(r, c)] = [1, 1]
                owner[(r, c)] = (r, c)
                continue
            if c > 0 and (r, c - 1) in owner and owner[(r, c - 1)][0] == r:
                o = owner[(r, c - 1)]
                span[o][1] += 1
                owner[(r, c)] = o
            elif r > 0 and (r - 1, c) in owner:
                o = owner[(r - 1, c)]
                if o[1] == c:
                    span[o][0] += 1
                owner[(r, c)] = o
            else:
                span[(r, c)] = [1, 1]
                owner[(r, c)] = (r, c)
                rows[r][c] = ""
    out = ["<table>"]
    for r, row in enumerate(rows):
        cells = []
        for c, v in enumerate(row):
            if (r, c) not in span:
                continue
            rs, cs = span[(r, c)]
            attrs = (f' rowspan="{rs}"' if rs > 1 else "") + (
                f' colspan="{cs}"' if cs > 1 else ""
            )
            text = re.sub(
                r"(\w)\n([a-z)]{1,3})(?=\s|$)", r"\1\2", v or ""
            )  # "Female\ns", "Concentrat\nion"
            text = re.sub(r"\s*\n\s*", " ", text).strip()
            cells.append(f"<td{attrs}>{_esc(text)}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _cell_clean(text: str) -> str:
    text = re.sub(
        r"(\w)\n([a-z)]{1,3})(?=\s|$)", r"\1\2", text or ""
    )  # "Female\ns", "Concentrat\nion"
    return re.sub(r"\s*\n\s*", " ", text).strip()


def _table_grid(page, table) -> str:
    """A table from its cells' positions, so a cell merged downwards is a rowspan and one merged
    across is a colspan (the text-only grid can't tell the two apart)."""
    cells = [c for c in table.cells if c]
    if not cells:
        return _grid_html(table.extract())

    def edges(vals: list[float]) -> list[float]:
        out: list[float] = []
        for v in sorted(vals):
            if not out or v - out[-1] > 1.5:
                out.append(v)
        return out

    xs = edges([c[0] for c in cells] + [c[2] for c in cells])
    ys = edges([c[1] for c in cells] + [c[3] for c in cells])

    def at(vals: list[float], v: float) -> int:
        return min(range(len(vals)), key=lambda i: abs(vals[i] - v))

    # Each cell's text as pdfplumber lays it out (by cell box).
    texts: dict[tuple, str] = {}
    for row, values in zip(table.rows, table.extract(), strict=False):
        for box, value in zip(row.cells, values, strict=False):
            if box is not None:
                texts[tuple(round(v, 1) for v in box)] = value or ""
    placed: dict[tuple[int, int], tuple[int, int, str]] = {}
    for c in cells:
        c0, c1, r0, r1 = at(xs, c[0]), at(xs, c[2]), at(ys, c[1]), at(ys, c[3])
        if c1 <= c0 or r1 <= r0:
            continue
        placed[(r0, c0)] = (
            r1 - r0,
            c1 - c0,
            _cell_clean(texts.get(tuple(round(v, 1) for v in c), "")),
        )
    out = ["<table>"]
    for r in range(len(ys) - 1):
        row = []
        for c in range(len(xs) - 1):
            if (r, c) in placed:
                rs, cs, text = placed[(r, c)]
                attrs = (f' rowspan="{rs}"' if rs > 1 else "") + (
                    f' colspan="{cs}"' if cs > 1 else ""
                )
                row.append(f"<td{attrs}>{_esc(text)}</td>")
        if row:
            out.append("<tr>" + "".join(row) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _is_kv(rows: list[list[str | None]]) -> bool:
    if not rows or any(len(r) != 2 for r in rows):
        return False
    labels = [(r[0] or "").strip() for r in rows]
    if len(set(x.lower() for x in labels if x)) < len([x for x in labels if x]):
        return False  # a label used twice ("Plasma", "Plasma"): rows of a table, not labels
    return sum(1 for x in labels if x and len(x.split()) <= 6) >= max(1, len(rows) - 1)


# Parsing is CPU-bound and runs in a request: a design or protocol is tens of pages, so a
# PDF far past this is refused rather than tying up a worker.
MAX_PDF_PAGES = 300


def _check_pages(n: int) -> None:
    from .blocks import DocumentTooLarge

    if n > MAX_PDF_PAGES:
        raise DocumentTooLarge(
            f"This PDF has {n} pages; a study design or protocol can have at most {MAX_PDF_PAGES}."
        )


def pdf_to_html(data: bytes) -> str:
    try:
        import pdfplumber
    except ImportError:
        return _pypdf_html(data)

    out: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        _check_pages(len(pdf.pages))
        pages = [_clean_page(p) for p in pdf.pages]
        page_lines = []
        counts: Counter[str] = Counter()
        for p in pages:
            lines = p.extract_text_lines(return_chars=True)
            page_lines.append(lines)
            counts.update({_norm(ln["text"]) for ln in lines})
        repeated = {
            k for k, v in counts.items() if len(pages) >= 3 and v >= 0.6 * len(pages)
        }
        # Page-number lines are running headers/footers even in a one- or two-page file.
        repeated |= {
            _norm(ln["text"])
            for lines in page_lines
            for ln in lines
            if PAGE_NO.search(ln["text"]) and len(ln["text"].split()) <= 15
        }

        # A title page (a protocol's cover: few lines, no tables) gives only the study title:
        # its longest block of lines. A short amendment starting on page 1 is read in full.
        tops = (
            [ln for ln in page_lines[0] if _norm(ln["text"]) not in repeated]
            if pages
            else []
        )
        title_page = (
            len(pages) > 2
            and len(tops) <= TITLE_PAGE_LINES
            and not pages[0].find_tables()
        )
        if title_page:
            best, block, last = "", [], None
            for ln in tops:
                if last is not None and ln["top"] - last > PARA_GAP:
                    best = max(best, " ".join(block), key=len)
                    block = []
                block.append(ln["text"].strip())
                last = ln["bottom"]
            best = max(best, " ".join(block), key=len) if block else best
            if best:
                out.append(f"<p>{_esc(best)}</p>")

        para: list[str] = []
        last_bottom: float | None = None

        def flush() -> None:
            nonlocal para
            if para:
                out.append(f"<p>{_esc(' '.join(para))}</p>")
                para = []

        for pi, p in enumerate(pages):
            if pi == 0 and title_page:
                continue
            tables = p.find_tables()
            boxes = [t.bbox for t in tables]
            outer = [
                t
                for t in tables
                if not any(t is not o and _inside(t.bbox, o.bbox) for o in tables)
            ]
            items = [
                (ln["top"], 0, ln)
                for ln in page_lines[pi]
                if not any(
                    _inside((ln["x0"], ln["top"], ln["x1"], ln["bottom"]), b)
                    for b in boxes
                )
            ]
            items += [(t.bbox[1], 1, t) for t in outer]
            items.sort(key=lambda x: (x[0], x[1]))
            last_bottom = None
            last_x1: float | None = None
            # A line ends its paragraph when the next line's first word would have fitted after it:
            # text that wraps fills the line. (Lists of timepoints and "LABEL: value" lines are
            # often set one per line, with no extra space between them.)
            right = max((ln["x1"] for ln in page_lines[pi]), default=0)
            for _, kind, obj in items:
                if kind == 1:
                    flush()
                    _table(
                        out,
                        p,
                        obj,
                        [
                            t
                            for t in tables
                            if t is not obj and _inside(t.bbox, obj.bbox)
                        ],
                    )
                    last_bottom, last_x1 = obj.bbox[3], None
                    continue
                text = obj["text"].strip()
                if not text or _norm(text) in repeated or DOTS.search(text):
                    continue
                if (
                    _bold(obj)
                    and len(text.split()) <= 12
                    and not text.endswith(".")
                    and not text[:1].islower()
                    and not re.search(r"[.;]\s", NUMBERED.sub("", text))
                ):  # bold body text (an amendment's additions) isn't a heading
                    flush()
                    head = NUMBERED.sub("", text).strip().rstrip(":")
                    out.append(f"<p><strong>{_esc(head)}:</strong></p>")
                    last_bottom, last_x1 = obj["bottom"], None
                    continue
                gap = (obj["top"] - last_bottom) if last_bottom is not None else 0
                ended = (
                    last_x1 is not None and last_x1 + _first_word_width(obj) + 4 < right
                )
                if BULLET.match(text) or gap > PARA_GAP or ended:
                    flush()
                para.append(BULLET.sub("", text) if BULLET.match(text) else text)
                last_bottom = obj["bottom"]
                last_x1 = obj["x1"]
            flush()
    return "\n".join(out)


def _table(out: list[str], page, table, inner: list) -> None:
    rows = table.extract()
    if _is_kv(rows):
        for row in table.rows:
            cells = row.cells
            label = _cell_text(page, cells[0]) if cells and cells[0] else ""
            vbox = cells[1] if len(cells) > 1 else None
            nested = [t for t in inner if vbox and _inside(t.bbox, vbox)]
            if nested:
                if label:
                    out.append(f"<p>{_esc(label)}: see the table below.</p>")
                for t in nested:
                    out.append(_table_grid(page, t))
                # Lines in the cell outside the nested table (legends, footnotes).
                rest = []
                for ln in page.crop(vbox).extract_text_lines():
                    if not any(
                        _inside((ln["x0"], ln["top"], ln["x1"], ln["bottom"]), t.bbox)
                        for t in nested
                    ):
                        rest.append(ln["text"].strip())
                rest = [
                    r
                    for r in rest
                    if r and not r.lower().startswith(("days", "time post", "group"))
                ]
                if rest:
                    out.append(f"<p>{_esc(' '.join(rest))}</p>")
                continue
            value = _cell_text(page, vbox)
            if label and value:
                out.append(f"<p>{_esc(label)}: {_esc(value)}</p>")
            elif value:
                out.append(f"<p>{_esc(value)}</p>")
        return
    out.append(_table_grid(page, table))


def _pypdf_html(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    _check_pages(len(reader.pages))
    text = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    from .blocks import text_to_html

    return text_to_html(text)
