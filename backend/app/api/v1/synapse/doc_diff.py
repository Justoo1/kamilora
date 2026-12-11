"""What changed between two saved copies of a Word or Excel file.

Only the words are compared: the text of a Word file, paragraph by paragraph
(body, headers, footers and notes), and the cell contents of an Excel file,
row by row. Formatting, pictures and layout are not.

The result is a list of blocks, one per changed paragraph, cell or row. Each
block is a run of parts marked ``same``, ``removed`` or ``added``; the
versions screen strikes the removed ones through and highlights the added.
"""

import io
import re
import zipfile
from datetime import date, datetime, time
from difflib import SequenceMatcher

from lxml import etree
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

# A copy too big to compare in a request is refused, not half compared.
MAX_PART_BYTES = 40 * 1024 * 1024
MAX_PARAGRAPHS = 20_000
MAX_CELLS = 200_000
# Two paragraphs with less in common than this are shown as one removed and
# one added, not as a word-by-word mix.
_REWRITTEN_BELOW = 0.3

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_WORD_PARTS = (
    (re.compile(r"word/document\.xml"), None),
    (re.compile(r"word/header\d*\.xml"), "Header"),
    (re.compile(r"word/footer\d*\.xml"), "Footer"),
    (re.compile(r"word/footnotes\.xml"), "Footnote"),
    (re.compile(r"word/endnotes\.xml"), "Endnote"),
)
_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")

Part = tuple[str, str]  # (op, text)
Block = dict  # {"label": str | None, "parts": list[{"op", "text"}]}


class Unreadable(Exception):
    """One of the two copies can't be read, or is too big to compare."""


def changes(old: bytes, new: bytes, ext: str) -> list[Block]:
    """Every change from ``old`` to ``new``, in document order."""
    try:
        if ext == "docx":
            return _word_changes(old, new)
        if ext == "xlsx":
            return _sheet_changes(old, new)
    except Unreadable:
        raise
    except Exception as exc:  # a damaged file fails in many different ways
        raise Unreadable(str(exc)) from exc
    raise Unreadable(f"Can't compare .{ext} files")


def _block(label: str | None, parts: list[Part]) -> Block:
    merged: list[Part] = []
    for op, text in parts:
        if not text:
            continue
        if merged and merged[-1][0] == op:
            merged[-1] = (op, merged[-1][1] + text)
        else:
            merged.append((op, text))
    return {"label": label, "parts": [{"op": op, "text": text} for op, text in merged]}


# ── Word ──────────────────────────────────────────────────────────────────────


def _word_changes(old: bytes, new: bytes) -> list[Block]:
    before, after = _word_text(old), _word_text(new)
    blocks: list[Block] = []
    for label in dict.fromkeys([*after, *before]):  # body first, then the rest
        blocks += _paragraph_blocks(before.get(label, []), after.get(label, []), label)
    return blocks


def _word_text(data: bytes) -> dict[str | None, list[str]]:
    """The paragraphs of each part of the file, keyed by the part's label."""
    out: dict[str | None, list[str]] = {}
    total = 0
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(archive.namelist())
        for pattern, label in _WORD_PARTS:
            for name in names:
                if not pattern.fullmatch(name):
                    continue
                if archive.getinfo(name).file_size > MAX_PART_BYTES:
                    raise Unreadable("The file is too big to compare")
                paragraphs: list[str] = []
                _collect(etree.fromstring(archive.read(name), parser), paragraphs, None)
                kept = [p for p in paragraphs if p.strip()]
                total += len(kept)
                if total > MAX_PARAGRAPHS:
                    raise Unreadable("The file is too big to compare")
                out.setdefault(label, []).extend(kept)
    if None not in out:
        raise Unreadable("Not a Word file")
    return out


def _collect(element, paragraphs: list[str], current: list[str] | None) -> None:
    """Walk the file in reading order, closing a paragraph's text when it ends.

    Text tracked as deleted (``w:delText``) is left out, so the text is what
    the page reads with every tracked change accepted.
    """
    tag = element.tag
    if tag == _FALLBACK:  # a second copy of a text box, for older readers
        return
    if tag == _W + "p":
        text: list[str] = []
        for child in element:
            _collect(child, paragraphs, text)
        paragraphs.append("".join(text))
        return
    if current is not None:
        if tag == _W + "t":
            current.append(element.text or "")
        elif tag == _W + "tab":
            current.append("\t")
        elif tag in (_W + "br", _W + "cr"):
            current.append("\n")
    for child in element:
        _collect(child, paragraphs, current)


def _paragraph_blocks(old: list[str], new: list[str], label: str | None) -> list[Block]:
    blocks: list[Block] = []
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for before, after in _pair_paragraphs(old[i1:i2], new[j1:j2]):
            if before is None:
                blocks.append(_block(label, [("added", after)]))
            elif after is None:
                blocks.append(_block(label, [("removed", before)]))
            else:
                blocks.append(_block(label, _word_parts(before, after)))
    return blocks


def _pair_paragraphs(gone: list[str], come: list[str]) -> list[tuple]:
    """Which removed paragraph became which added one: ``(old, new)`` pairs,
    with None on one side for a paragraph that was only removed or only added."""
    if len(gone) == len(come) or len(gone) * len(come) > 2500:
        paired = min(len(gone), len(come))
        return [
            *zip(gone[:paired], come[:paired], strict=True),
            *((text, None) for text in gone[paired:]),
            *((None, text) for text in come[paired:]),
        ]
    pairs: list[tuple] = []
    start = 0
    for text in gone:
        match = next(
            (k for k in range(start, len(come)) if _likeness(text, come[k]) >= 0.5),
            None,
        )
        if match is None:
            pairs.append((text, None))
            continue
        pairs += [(None, added) for added in come[start:match]]
        pairs.append((text, come[match]))
        start = match + 1
    return pairs + [(None, added) for added in come[start:]]


def _likeness(before: str, after: str) -> float:
    """How much of two paragraphs' wording is shared, 0 to 1. Spaces don't count."""
    old = [t for t in _TOKEN.findall(before) if not t.isspace()]
    new = [t for t in _TOKEN.findall(after) if not t.isspace()]
    return SequenceMatcher(None, old, new, autojunk=False).ratio()


def _word_parts(before: str, after: str) -> list[Part]:
    """One edited paragraph, word by word."""
    if _likeness(before, after) < _REWRITTEN_BELOW:
        return [("removed", before), ("added", after)]
    old, new = _TOKEN.findall(before), _TOKEN.findall(after)
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    parts: list[Part] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            parts.append(("same", "".join(old[i1:i2])))
            continue
        parts.append(("removed", "".join(old[i1:i2])))
        parts.append(("added", "".join(new[j1:j2])))
    return parts


# ── Excel ─────────────────────────────────────────────────────────────────────


def _sheet_changes(old: bytes, new: bytes) -> list[Block]:
    before, after = _sheets(old), _sheets(new)
    blocks: list[Block] = []
    for name in after:
        if name not in before:
            blocks.append(_block("Sheet added", [("added", name)]))
            continue
        blocks += _row_blocks(name, before[name], after[name])
    blocks += [
        _block("Sheet removed", [("removed", name)])
        for name in before
        if name not in after
    ]
    return blocks


def _sheets(data: bytes) -> dict[str, list[tuple[int, dict[int, str]]]]:
    """Each sheet as its rows that hold anything: ``(row number, {column: text})``.

    A formula is compared as written (``=SUM(A1:A3)``), not by its result.
    """
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    try:
        out: dict[str, list[tuple[int, dict[int, str]]]] = {}
        seen = 0
        for sheet in workbook.worksheets:
            rows: list[tuple[int, dict[int, str]]] = []
            for number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                cells = {
                    column: _shown(value)
                    for column, value in enumerate(row, start=1)
                    if value is not None and value != ""
                }
                if not cells:
                    continue
                seen += len(cells)
                if seen > MAX_CELLS:
                    raise Unreadable("The file is too big to compare")
                rows.append((number, cells))
            out[sheet.title] = rows
        return out
    finally:
        workbook.close()


def _shown(value) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date | time):
        return value.isoformat()
    return str(value)


def _row_blocks(
    sheet: str,
    old: list[tuple[int, dict[int, str]]],
    new: list[tuple[int, dict[int, str]]],
) -> list[Block]:
    """Rows are lined up first, so a row added in the middle shows as one
    added row and not as a change to every row below it."""
    blocks: list[Block] = []
    matcher = SequenceMatcher(
        None,
        [tuple(sorted(cells.items())) for _, cells in old],
        [tuple(sorted(cells.items())) for _, cells in new],
        autojunk=False,
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for before, after in _pair_rows(old[i1:i2], new[j1:j2]):
            if before is None:
                number, cells = after
                label = f"{sheet} · row {number} added"
                blocks.append(_block(label, [("added", _row_text(cells))]))
            elif after is None:
                number, cells = before
                label = f"{sheet} · row {number} removed"
                blocks.append(_block(label, [("removed", _row_text(cells))]))
            else:
                (_, was_cells), (number, now_cells) = before, after
                for column in sorted({*was_cells, *now_cells}):
                    was, now = was_cells.get(column, ""), now_cells.get(column, "")
                    if was != now:
                        label = f"{sheet} · {get_column_letter(column)}{number}"
                        blocks.append(_block(label, [("removed", was), ("added", now)]))
    return blocks


def _pair_rows(gone: list, come: list) -> list[tuple]:
    """Which changed row is which, going by each row's first filled cell (the
    animal number, the item name): ``(old, new)`` pairs, None on one side for
    a row that was only removed or only added."""

    def first(row) -> str:
        cells = row[1]
        return cells[min(cells)]

    pairs: list[tuple] = []
    matcher = SequenceMatcher(
        None, [first(r) for r in gone], [first(r) for r in come], autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        before, after = gone[i1:i2], come[j1:j2]
        if tag == "equal" or len(before) == len(after):
            pairs += zip(before, after, strict=True)
            continue
        # Nothing to tell them apart by: a row still at the same row number
        # is the same row, edited.
        same_place = {row[0]: row for row in after}
        for row in before:
            pairs.append((row, same_place.pop(row[0], None)))
        pairs += [(None, row) for row in after if row[0] in same_place]
    return pairs


def _row_text(cells: dict[int, str]) -> str:
    return " | ".join(cells[column] for column in sorted(cells))
