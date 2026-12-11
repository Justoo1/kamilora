"""Paragraphs → sections ("HEADING: text" plus the paragraphs that follow it
without a heading), labels ("Study Design", "Sample Collection") and
footnotes (paragraphs under a table starting with *, ·, •, -)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .blocks import Document, Para, Table

HEAD = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /&\-()'.,]{1,60}?)\s*:\s*(.*)$", re.S)
FOOT = re.compile(r"^\s*([*†‡·•\-]|\*\s*=)\s*")
NOT_HEADINGS = re.compile(
    r"^(?:group|groups|day|days|note|e\.g|i\.e|n|total|\d)\b", re.I
)


@dataclass
class Section:
    heading: str
    text: str
    index: int  # block index of the heading paragraph
    paras: list[str] = field(default_factory=list)


@dataclass
class Layout:
    title: str = ""
    labels: dict[int, str] = field(default_factory=dict)  # table block index -> caption
    footnotes: dict[int, list[str]] = field(
        default_factory=dict
    )  # table block index -> footnotes
    sections: list[Section] = field(default_factory=list)
    loose: list[Para] = field(default_factory=list)  # paragraphs not in any section


def heading_of(p: Para) -> tuple[str, str] | None:
    """(heading, rest) when the paragraph starts with a section heading."""
    text = p.text
    lb = p.lead_bold.strip()
    if lb and len(lb) <= 70:
        after = text[len(lb) :] if text.startswith(lb) else None
        if lb.endswith(":") or (after is not None and after.lstrip().startswith(":")):
            h = lb.rstrip(": ")
            rest = text[len(lb) :].lstrip().lstrip(":").strip()
            if h and not NOT_HEADINGS.match(h):
                return h, rest
    m = HEAD.match(text)
    if not m:
        return None
    h, rest = m.group(1).strip(), m.group(2).strip()
    words = h.split()
    if NOT_HEADINGS.match(h) or len(words) > 6:
        return None
    upper = sum(1 for ch in h if ch.isupper()) >= max(
        2, int(0.6 * sum(1 for ch in h if ch.isalpha()))
    )
    if upper or len(words) <= 4 or lb:
        return h, rest
    return None


def is_label(p: Para) -> bool:
    t = p.text.strip()
    return (
        len(t.split()) <= 4 and not t.endswith((".", ":")) and not re.search(r"\d", t)
    )


def layout(doc: Document) -> Layout:
    out = Layout()
    blocks = doc.blocks
    current: Section | None = None
    last_table: Table | None = None
    for i, b in enumerate(blocks):
        if isinstance(b, Table):
            last_table = b
            current = None
            # A short label just before the table is its caption.
            if i > 0 and isinstance(blocks[i - 1], Para) and is_label(blocks[i - 1]):
                out.labels[b.index] = blocks[i - 1].text.strip()
            continue
        p = b
        if not out.title:
            if p.text.strip().lower() in (
                "description",
                "study description",
                "study design",
                "design",
            ):
                continue
            if heading_of(p) is None or len(p.text) < 120:
                out.title = p.text.strip()
                continue
        h = heading_of(p)
        if h:
            current = Section(h[0], h[1], i, [h[1]] if h[1] else [])
            out.sections.append(current)
            continue
        if (
            last_table is not None
            and current is None
            and (FOOT.match(p.text) or p.list_item)
        ):
            out.footnotes.setdefault(last_table.index, []).append(p.text.strip())
            continue
        if is_label(p) and i + 1 < len(blocks) and isinstance(blocks[i + 1], Table):
            continue  # caption, recorded with the table
        if current is not None:
            current.paras.append(p.text.strip())
            current.text = (current.text + "\n" + p.text.strip()).strip()
        else:
            out.loose.append(p)
    return out


def sentences(text: str) -> list[str]:
    """Sentences; "; and" / ";" also split ("Group 1: ...; and Groups 2-5: ...")."""
    t = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    parts = re.split(
        r"(?<=[.;])\s+(?=[A-Z(])|;\s*(?:and\s+)?(?=groups?\b)", t, flags=re.I
    )
    return [p.strip(" ;") for p in parts if p and p.strip(" ;.")]
