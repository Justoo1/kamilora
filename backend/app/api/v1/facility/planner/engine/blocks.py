"""A study design as blocks: paragraphs and tables (full grids, merges known).

Every source becomes the same canonical HTML first, so a design reads the
same whichever way it arrived:

* a Word file (.docx) - read straight from its XML, so merged cells
  (gridSpan / vMerge) are kept;
* a sales order's rich text (HTML, often with rowspan/colspan);
* plain text (tab-separated lines become a table; v1 stored designs so).

``parse_html`` then gives the blocks the reader works on. v1 flattened tables
to tab-separated text and had to guess merged headers back; v2 never does.
"""

from __future__ import annotations

import html as _html
import io
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# A Word file is a zip: a small upload can unpack to gigabytes (a "zip bomb"). The
# document body of a long study design is a few megabytes, so refuse anything far past it.
MAX_DOCX_XML_BYTES = 50 * 1024 * 1024


class DocumentTooLarge(ValueError):
    """The upload unpacks or runs past what a study design or protocol can be."""


_WS = re.compile(r"[ \t    ​]+")


def clean(s: str) -> str:
    return _WS.sub(" ", s.replace("\r", "")).strip()


# ── Blocks ──────────────────────────────────────────────────────────────────


@dataclass
class Cell:
    lines: list[str]
    row: int  # origin row/col of the (possibly merged) cell
    col: int
    rowspan: int = 1
    colspan: int = 1
    bold: bool = False

    @property
    def text(self) -> str:
        return " ".join(x for x in self.lines if x)


@dataclass
class Table:
    grid: list[list[Cell | None]]
    index: int = 0  # position among the document's blocks

    @property
    def nrows(self) -> int:
        return len(self.grid)

    @property
    def ncols(self) -> int:
        return max((len(r) for r in self.grid), default=0)

    def at(self, r: int, c: int) -> Cell | None:
        row = self.grid[r]
        return row[c] if c < len(row) else None

    def text(self, r: int, c: int) -> str:
        cell = self.at(r, c)
        return cell.text if cell else ""

    def row_texts(self, r: int) -> list[str]:
        return [self.text(r, c) for c in range(self.ncols)]


@dataclass
class Para:
    text: str
    lead_bold: str = ""  # bold text at the start (a heading such as "PROTOCOL:")
    list_item: bool = False
    index: int = 0


Block = Para | Table


@dataclass
class Document:
    blocks: list[Block] = field(default_factory=list)

    @property
    def tables(self) -> list[Table]:
        return [b for b in self.blocks if isinstance(b, Table)]

    @property
    def paras(self) -> list[Para]:
        return [b for b in self.blocks if isinstance(b, Para)]


# ── Word → canonical HTML ───────────────────────────────────────────────────


def _run_text(r: ET.Element) -> str:
    out = []
    for el in r:
        tag = el.tag
        if tag == W + "t":
            out.append(el.text or "")
        elif tag == W + "tab":
            out.append(" ")
        elif tag in (W + "br", W + "cr"):
            out.append("\n")
        elif tag == W + "sym":
            ch = el.get(W + "char") or ""
            try:
                code = int(ch, 16)
                # Symbol-font private-use chars map to ASCII (e.g. F02A -> "*").
                out.append(chr(code - 0xF000) if code >= 0xF000 else chr(code))
            except ValueError:
                pass
        elif tag == W + "noBreakHyphen":
            out.append("-")
    return "".join(out)


def _is_bold(r: ET.Element) -> bool:
    rpr = r.find(W + "rPr")
    if rpr is None:
        return False
    b = rpr.find(W + "b")
    return b is not None and b.get(W + "val", "true") not in ("0", "false")


def _para_html(p: ET.Element) -> str:
    parts: list[str] = []
    for r in p.iter(W + "r"):
        t = _run_text(r)
        if not t:
            continue
        esc = _html.escape(t).replace("\n", "<br>")
        parts.append(f"<strong>{esc}</strong>" if _is_bold(r) and t.strip() else esc)
    html = "".join(parts).replace("</strong><strong>", "")
    is_list = p.find(f"{W}pPr/{W}numPr") is not None
    return f"<li>{html}</li>" if is_list else f"<p>{html}</p>"


def _table_html(tbl: ET.Element) -> str:
    # Pass 1: cells with their grid column and span; vMerge restart/continue.
    rows: list[list[dict]] = []
    for tr in tbl.findall(W + "tr"):
        col = 0
        cells = []
        trpr = tr.find(W + "trPr")
        if trpr is not None:
            before = trpr.find(W + "gridBefore")
            if before is not None:
                col += int(before.get(W + "val", "0"))
        for tc in tr.findall(W + "tc"):
            tcpr = tc.find(W + "tcPr")
            span, vm = 1, None
            if tcpr is not None:
                gs = tcpr.find(W + "gridSpan")
                if gs is not None:
                    span = int(gs.get(W + "val", "1"))
                v = tcpr.find(W + "vMerge")
                if v is not None:
                    vm = v.get(W + "val", "continue")
            paras = [_para_html(p) for p in tc.findall(W + "p")]
            cells.append(
                {
                    "col": col,
                    "span": span,
                    "vm": vm,
                    "html": "".join(paras),
                    "rowspan": 1,
                }
            )
            col += span
        rows.append(cells)
    # Pass 2: a vMerge restart (or plain) cell spans the continues below it.
    for ri, cells in enumerate(rows):
        for c in cells:
            if c["vm"] == "restart" or (c["vm"] is None):
                n = 1
                for rj in range(ri + 1, len(rows)):
                    below = next((x for x in rows[rj] if x["col"] == c["col"]), None)
                    if below is not None and below["vm"] == "continue":
                        n += 1
                    else:
                        break
                c["rowspan"] = n
    out = ["<table>"]
    for cells in rows:
        out.append("<tr>")
        for c in cells:
            if c["vm"] == "continue":
                continue
            attrs = ""
            if c["span"] > 1:
                attrs += f' colspan="{c["span"]}"'
            if c["rowspan"] > 1:
                attrs += f' rowspan="{c["rowspan"]}"'
            out.append(f"<td{attrs}>{c['html']}</td>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


HEADING_STYLE = re.compile(r"^heading\s?\d$", re.I)
TOC_STYLE = re.compile(r"^(toc|tableofcontents|contents)\s?\d*$", re.I)


def _style(p: ET.Element) -> str:
    st = p.find(f"{W}pPr/{W}pStyle")
    return st.get(W + "val", "") if st is not None else ""


def docx_to_html(data: bytes, headings: bool = False) -> str:
    """``headings``: paragraphs in a Word heading style become "<strong>Heading:</strong>" (as a
    bold heading line in a PDF does), and table-of-contents lines are left out. Used for
    protocols, whose headings are styles rather than "HEADING:" text."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.getinfo("word/document.xml").file_size > MAX_DOCX_XML_BYTES:
            raise DocumentTooLarge(
                "This Word file is too large to read as a study design."
            )
        root = ET.fromstring(z.read("word/document.xml"))
    if headings:  # protocols: footnote marks set as superscript ("Animalsᵃ") would run into the words
        for parent in root.iter():
            for r in list(parent.findall(W + "r")):
                va = r.find(f"{W}rPr/{W}vertAlign")
                if va is not None and va.get(W + "val") == "superscript":
                    parent.remove(r)
    body = root.find(W + "body")
    out: list[str] = []
    for child in body if body is not None else []:
        if child.tag == W + "p":
            style = _style(child) if headings else ""
            if style and TOC_STYLE.match(style):
                continue
            if style and HEADING_STYLE.match(style):
                text = (
                    "".join(_run_text(r) for r in child.iter(W + "r"))
                    .strip()
                    .rstrip(":")
                )
                if text:
                    out.append(f"<p><strong>{_html.escape(text)}:</strong></p>")
                continue
            out.append(_para_html(child))
        elif child.tag == W + "tbl":
            out.append(_table_html(child))
    return "".join(out)


def text_to_html(text: str) -> str:
    """Plain text: runs of tab-separated lines become a table."""
    out: list[str] = []
    rows: list[list[str]] = []

    def flush():
        if rows:
            out.append("<table>")
            for r in rows:
                out.append(
                    "<tr>" + "".join(f"<td>{_html.escape(c)}</td>" for c in r) + "</tr>"
                )
            out.append("</table>")
            rows.clear()

    for line in text.replace("\r", "").split("\n"):
        if "\t" in line:
            rows.append([c.strip() for c in line.split("\t")])
            continue
        flush()
        if line.strip():
            out.append(f"<p>{_html.escape(line.strip())}</p>")
    flush()
    return "".join(out)


def looks_like_html(text: str) -> bool:
    return bool(re.search(r"<(p|table|tr|td|div|br|strong|li)\b", text, re.I)) or bool(
        re.search(r"&lt;(p|table|tr|td)\b", text, re.I)
    )


def to_canonical_html(content: bytes | str, filename: str = "") -> str:
    name = filename.lower()
    if isinstance(content, bytes):
        if name.endswith(".docx") or content[:2] == b"PK":
            return docx_to_html(content)
        if name.endswith(".pdf") or content[:5] == b"%PDF-":
            from .pdfdoc import pdf_to_html

            return pdf_to_html(content)
        content = content.decode("utf-8", errors="replace")
    if looks_like_html(content):
        if "&lt;" in content and "<" not in content.replace("&lt;", ""):
            content = _html.unescape(content)
        return content
    return text_to_html(content)


# ── HTML → blocks ───────────────────────────────────────────────────────────


class _Parser(HTMLParser):
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.tables: list[dict] = []  # stack (nested tables flatten into the cell)
        self.buf: list[str] = []
        self.bold_depth = 0
        self.lead_bold: list[str] = []
        self.lead_open = True
        self.in_li = False

    # paragraph text outside tables
    def _flush_para(self) -> None:
        text = "".join(self.buf)
        for i, line in enumerate(text.split("\n")):
            t = clean(line)
            if t:
                lb = clean("".join(self.lead_bold)) if i == 0 else ""
                self.blocks.append(Para(t, lead_bold=lb, list_item=self.in_li))
        self.buf, self.lead_bold, self.lead_open = [], [], True

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            if self.tables:
                return
            if not self.tables:
                self._flush_para()
            self.tables.append({"rows": [], "row": None, "cell": None})
        elif self.tables:
            t = self.tables[-1]
            if tag == "tr":
                t["row"] = []
                t["rows"].append(t["row"])
            elif tag in ("td", "th"):
                t["cell"] = {
                    "lines": [""],
                    "rowspan": max(1, int(a.get("rowspan") or 1)),
                    "colspan": max(1, int(a.get("colspan") or 1)),
                    "bold": tag == "th",
                }
                if t["row"] is None:
                    t["row"] = []
                    t["rows"].append(t["row"])
                t["row"].append(t["cell"])
            elif tag in ("p", "br", "div", "li") and t["cell"] is not None:
                if t["cell"]["lines"][-1].strip():
                    t["cell"]["lines"].append("")
            elif tag in ("strong", "b") and t["cell"] is not None:
                t["cell"]["bold"] = True
        else:
            if tag in self.BLOCK:
                self._flush_para()
                self.in_li = tag == "li"
            elif tag == "br":
                self.buf.append("\n")
                self.lead_open = False
            elif tag in ("strong", "b"):
                self.bold_depth += 1

    def handle_endtag(self, tag):
        if tag == "table" and self.tables:
            t = self.tables.pop()
            self.blocks.append(_build_table(t["rows"]))
        elif self.tables:
            if tag in ("td", "th"):
                self.tables[-1]["cell"] = None
        else:
            if tag in self.BLOCK:
                self._flush_para()
                self.in_li = False
            elif tag in ("strong", "b"):
                self.bold_depth = max(0, self.bold_depth - 1)

    def handle_data(self, data):
        if self.tables:
            cell = self.tables[-1]["cell"]
            if cell is not None:
                cell["lines"][-1] += data
            return
        if self.bold_depth and self.lead_open:
            self.lead_bold.append(data)
        elif data.strip():
            self.lead_open = False
        self.buf.append(data)

    def close(self):
        super().close()
        self._flush_para()


def _build_table(rows: list[list[dict]]) -> Table:
    grid: list[list[Cell | None]] = []
    for r, cells in enumerate(rows):
        while len(grid) <= r:
            grid.append([])
        c = 0
        for spec in cells:
            while c < len(grid[r]) and grid[r][c] is not None:
                c += 1
            cell = Cell(
                lines=[clean(x) for x in spec["lines"] if clean(x)],
                row=r,
                col=c,
                rowspan=spec["rowspan"],
                colspan=spec["colspan"],
                bold=spec["bold"],
            )
            for dr in range(spec["rowspan"]):
                rr = r + dr
                while len(grid) <= rr:
                    grid.append([])
                for dc in range(spec["colspan"]):
                    cc = c + dc
                    while len(grid[rr]) <= cc:
                        grid[rr].append(None)
                    grid[rr][cc] = cell
            c += spec["colspan"]
    # A rowspan reaching past the last row would add empty rows: drop them.
    grid = [row for row in grid if any(x is not None for x in row)]
    width = max((len(r) for r in grid), default=0)
    for row in grid:
        row.extend([None] * (width - len(row)))
    return Table(grid)


def parse_html(html: str) -> Document:
    p = _Parser()
    p.feed(html)
    p.close()
    for i, b in enumerate(p.blocks):
        b.index = i
    return Document(p.blocks)


def read_document(content: bytes | str, filename: str = "") -> tuple[str, Document]:
    """(canonical HTML, blocks)."""
    html = to_canonical_html(content, filename)
    return html, parse_html(html)


def plain_text(doc: Document) -> str:
    """Readable text: tables as tab-separated rows (merged cells once)."""
    out: list[str] = []
    for b in doc.blocks:
        if isinstance(b, Para):
            out.append(("• " if b.list_item else "") + b.text)
        else:
            for r in range(b.nrows):
                seen, cells = set(), []
                for c in range(b.ncols):
                    cell = b.at(r, c)
                    if cell is None or id(cell) in seen:
                        continue
                    seen.add(id(cell))
                    cells.append(" / ".join(cell.lines) if cell.row == r else "")
                out.append("\t".join(cells))
            out.append("")
    return "\n".join(out).strip()
