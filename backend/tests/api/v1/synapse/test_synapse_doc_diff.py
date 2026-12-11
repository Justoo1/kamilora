"""What changed between two copies of a Word or Excel file (synapse/doc_diff.py)."""

import io
import zipfile
from xml.sax.saxutils import escape

import pytest
from openpyxl import Workbook

from api.v1.synapse import doc_diff

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _p(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def word(*paragraphs: str, header: str | None = None, body: str | None = None) -> bytes:
    """A Word file with these paragraphs (``body`` = the raw XML instead)."""
    inner = body if body is not None else "".join(_p(p) for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{W}" xmlns:mc="{MC}"><w:body>{inner}</w:body></w:document>',
        )
        if header is not None:
            zf.writestr(
                "word/header1.xml", f'<w:hdr xmlns:w="{W}">{_p(header)}</w:hdr>'
            )
    return out.getvalue()


def sheet(rows: list[list], title: str = "Weights", extra: dict | None = None) -> bytes:
    workbook = Workbook()
    first = workbook.active
    first.title = title
    for row in rows:
        first.append(row)
    for name, more in (extra or {}).items():
        other = workbook.create_sheet(name)
        for row in more:
            other.append(row)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _parts(block) -> list[tuple[str, str]]:
    return [(p["op"], p["text"]) for p in block["parts"]]


def test_an_edited_paragraph_shows_the_words_that_changed():
    old = word("Protocol 12", "Dose is 5 mg per animal.", "Signed by QA.")
    new = word("Protocol 12", "Dose is 10 mg per animal.", "Signed by QA.")
    (block,) = doc_diff.changes(old, new, "docx")
    assert block["label"] is None
    assert _parts(block) == [
        ("same", "Dose is "),
        ("removed", "5"),
        ("added", "10"),
        ("same", " mg per animal."),
    ]


def test_added_and_removed_paragraphs():
    old = word("One", "Two", "Three")
    new = word("One", "Three", "Four")
    blocks = doc_diff.changes(old, new, "docx")
    assert [_parts(b) for b in blocks] == [
        [("removed", "Two")],
        [("added", "Four")],
    ]


def test_a_rewritten_paragraph_is_one_removed_and_one_added():
    old = word("The animals were weighed on Monday morning.")
    new = word("Refer to SOP 14 for the cleaning schedule")
    (block,) = doc_diff.changes(old, new, "docx")
    assert _parts(block) == [
        ("removed", "The animals were weighed on Monday morning."),
        ("added", "Refer to SOP 14 for the cleaning schedule"),
    ]


def test_an_edit_next_to_a_new_paragraph_is_matched_to_the_right_one():
    old = word("Intro", "Animals are weighed every Monday morning.", "End")
    new = word(
        "Intro",
        "A new opening remark that was not there before.",
        "Animals are weighed every Tuesday morning.",
        "End",
    )
    blocks = [_parts(b) for b in doc_diff.changes(old, new, "docx")]
    assert blocks == [
        [("added", "A new opening remark that was not there before.")],
        [
            ("same", "Animals are weighed every "),
            ("removed", "Monday"),
            ("added", "Tuesday"),
            ("same", " morning."),
        ],
    ]


def test_no_text_change_gives_nothing():
    assert doc_diff.changes(word("Same"), word("Same"), "docx") == []


def test_a_header_change_says_where_it_is():
    old = word("Body", header="Draft 1")
    new = word("Body", header="Draft 2")
    (block,) = doc_diff.changes(old, new, "docx")
    assert block["label"] == "Header"
    assert ("removed", "1") in _parts(block)
    assert ("added", "2") in _parts(block)


def test_tables_tabs_tracked_deletions_and_text_box_copies():
    old = word(body=_p("Before"))
    new = word(
        body=(
            # A table cell is read as a paragraph.
            f"<w:tbl><w:tr><w:tc>{_p('In a cell')}</w:tc></w:tr></w:tbl>"
            # Text tracked as deleted is not part of the text.
            "<w:p><w:r><w:t>Kept</w:t><w:tab/></w:r>"
            "<w:del><w:r><w:delText>gone</w:delText></w:r></w:del>"
            "<w:ins><w:r><w:t>new</w:t></w:r></w:ins></w:p>"
            # A text box is stored twice; the fallback copy is skipped.
            f"<w:p><mc:AlternateContent><mc:Choice>{_p('Boxed')}</mc:Choice>"
            f"<mc:Fallback>{_p('Boxed')}</mc:Fallback></mc:AlternateContent></w:p>"
        )
    )
    added = [
        text
        for block in doc_diff.changes(old, new, "docx")
        for op, text in _parts(block)
        if op == "added"
    ]
    assert added == ["In a cell", "Kept\tnew", "Boxed"]


def test_a_changed_cell():
    old = sheet([["Animal", "Weight"], ["A1", 250], ["A2", 262.5]])
    new = sheet([["Animal", "Weight"], ["A1", 255], ["A2", 262.5]])
    (block,) = doc_diff.changes(old, new, "xlsx")
    assert block["label"] == "Weights · B2"
    assert _parts(block) == [("removed", "250"), ("added", "255")]


def test_a_row_added_in_the_middle_is_one_change():
    old = sheet([["Animal", "Weight"], ["A1", 250], ["A3", 270]])
    new = sheet([["Animal", "Weight"], ["A1", 250], ["A2", 262], ["A3", 270]])
    (block,) = doc_diff.changes(old, new, "xlsx")
    assert block["label"] == "Weights · row 3 added"
    assert _parts(block) == [("added", "A2 | 262")]


def test_a_removed_row_a_formula_and_a_filled_blank():
    old = sheet([["A1", 250, None], ["A2", 262, None], ["Total", "=SUM(B1:B2)", None]])
    new = sheet([["A1", 250, "ok"], ["Total", "=SUM(B1:B1)", None]])
    # Every row changed, so rows are told apart by their first cell.
    blocks = [(b["label"], _parts(b)) for b in doc_diff.changes(old, new, "xlsx")]
    assert blocks == [
        ("Weights · C1", [("added", "ok")]),
        ("Weights · row 2 removed", [("removed", "A2 | 262")]),
        ("Weights · B2", [("removed", "=SUM(B1:B2)"), ("added", "=SUM(B1:B1)")]),
    ]


def test_a_retyped_cell_above_a_new_row_is_one_changed_cell():
    old = sheet([["Notes"], ["Checked by QA"]])
    new = sheet([["Notes"], ["Checked by the study director"], [412]])
    blocks = [(b["label"], _parts(b)) for b in doc_diff.changes(old, new, "xlsx")]
    assert blocks == [
        (
            "Weights · A2",
            [("removed", "Checked by QA"), ("added", "Checked by the study director")],
        ),
        ("Weights · row 3 added", [("added", "412")]),
    ]


def test_sheets_added_and_removed():
    old = sheet([["x"]], extra={"Old notes": [["a"]]})
    new = sheet([["x"]], extra={"Summary": [["b"]]})
    blocks = [(b["label"], _parts(b)) for b in doc_diff.changes(old, new, "xlsx")]
    assert blocks == [
        ("Sheet added", [("added", "Summary")]),
        ("Sheet removed", [("removed", "Old notes")]),
    ]


def test_a_file_that_cannot_be_read_is_refused():
    with pytest.raises(doc_diff.Unreadable):
        doc_diff.changes(b"not a zip", word("x"), "docx")
    with pytest.raises(doc_diff.Unreadable):
        doc_diff.changes(sheet([["x"]]), b"not a zip", "xlsx")
    with pytest.raises(doc_diff.Unreadable):
        doc_diff.changes(word("x"), word("y"), "pptx")


def test_a_file_too_big_to_compare_is_refused(monkeypatch):
    monkeypatch.setattr(doc_diff, "MAX_PARAGRAPHS", 2)
    with pytest.raises(doc_diff.Unreadable):
        doc_diff.changes(word("a"), word("a", "b", "c"), "docx")
    monkeypatch.setattr(doc_diff, "MAX_CELLS", 2)
    with pytest.raises(doc_diff.Unreadable):
        doc_diff.changes(sheet([["a"]]), sheet([["a", "b", "c"]]), "xlsx")
