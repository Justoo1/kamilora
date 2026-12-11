"""The merge engine on its own: reading tags out of a file, promoting HTML
tags to paragraph form, escaping, images, and errors with reasons."""

import io

import pytest
from docx import Document

from api.v1.document_management import engine
from api.v1.document_management.domain import contract

from .conftest import SIGNATURE_IMAGE, inline_image_count, make_docx, paragraphs


def test_is_docx_checks_the_bytes_not_the_name():
    assert engine.is_docx(make_docx(["x"]))
    assert not engine.is_docx(b"PK\x03\x04 not really a zip")
    assert not engine.is_docx(b"%PDF-1.4")


def test_read_tags_sees_a_tag_word_split_across_runs():
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("Study {{study_")
    paragraph.add_run("number}} ")
    paragraph.add_run("{% for co in change_orders %}{{co.name}}{% endfor %}")
    buf = io.BytesIO()
    document.save(buf)
    tags = engine.read_tags(buf.getvalue())
    assert tags.expressions == ["study_number", "co.name"]
    assert tags.statements == ["for co in change_orders", "endfor"]


def test_check_tags_knows_loops_patterns_and_modifiers():
    spec = contract.get_discriminator("change_order")
    check = contract.check_tags(
        spec,
        [
            "p study_title",
            "change_order_price19",
            "change_order_price110",
            "co.lines",
            "loop.index",
            "Study_Day(s)",
            "mystery",
        ],
        ["for co in change_orders", "endfor"],
    )
    assert check.known == [
        "study_title",
        "change_order_price19",
        "co.lines",
        "loop.index",
    ]
    # Two-digit indices were Odoo's collision; they are not emitted, so they are unknown.
    assert check.unknown == ["change_order_price110", "mystery"]
    assert check.invalid == ["Study_Day(s)"]
    assert check.ok is False


def test_render_escapes_text_promotes_html_and_places_images():
    template = make_docx(
        [
            "Sponsor {{name}}",
            "{{body}}",
            "Inline: {{body}}",
            "Sig {{sig}}",
            "Gone {{missing}}",
        ]
    )
    out = engine.render(
        template,
        {
            "name": "Smith & Co <Ltd>",
            "body": "<p>One <b>two</b></p><p>Three</p>",
            "sig": SIGNATURE_IMAGE,
        },
        html_keys={"body"},
        image_keys={"sig"},
    )
    text = paragraphs(out)
    assert text[0] == "Sponsor Smith & Co <Ltd>"
    # Alone in its paragraph: real paragraphs. Sharing one: plain text.
    assert text[1:3] == ["One two", "Three"]
    assert text[3] == "Inline: One two Three"
    assert text[4] == "Sig "
    assert text[5] == "Gone "
    assert inline_image_count(out) == 1


def test_an_unreadable_image_renders_blank_rather_than_failing():
    out = engine.render(
        make_docx(["[{{sig}}]"]),
        {"sig": "data:image/png;base64,@@@"},
        image_keys={"sig"},
    )
    assert paragraphs(out) == ["[]"]
    assert inline_image_count(out) == 0


def test_render_errors_name_the_tag():
    with pytest.raises(engine.RenderError, match="Study_Day"):
        engine.render(make_docx(["{{Study_Day(s)}}"]), {})
    with pytest.raises(engine.RenderError, match="does not parse"):
        engine.render(make_docx(["{{Responsible_Party)}}"]), {})
    with pytest.raises(engine.TemplateError):
        engine.render(b"PK\x03\x04junk", {})


def _split_run_docx(pieces_per_paragraph: list[list[str]]) -> bytes:
    """Paragraphs whose text Word would have split into several runs."""
    document = Document()
    for pieces in pieces_per_paragraph:
        paragraph = document.add_paragraph()
        for piece in pieces:
            paragraph.add_run(piece)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def test_a_tag_word_split_across_runs_still_renders():
    """Word breaks `{{Study_Days}}` into `{{Study_` + `Days}}` at will; docxtpl
    renders such a tag blank. Six of the eight shipped deviation templates
    had this. The engine joins the runs before rendering."""
    template = _split_run_docx(
        [
            ["Day {{Study_", "Days}} of ", "{{Study_Number}}"],
            ["{% for t in items %}", "{{t.", "name}};", "{% endfor %}"],
            ["Bold ", "{{one}} and {{t", "wo}}"],
        ]
    )
    out = engine.render(
        template,
        {
            "Study_Days": "3",
            "Study_Number": "S1",
            "items": [{"name": "a"}, {"name": "b"}],
            "one": "1",
            "two": "2",
        },
    )
    assert paragraphs(out) == ["Day 3 of S1", "a;b;", "Bold 1 and 2"]


def test_a_mapped_tag_renders_its_field_even_split_across_runs():
    """The Variables panel maps a tag as the check reads it; the engine finds
    it after healing, keeps a docxtpl modifier, and blanks a tag mapped to
    nothing."""
    template = _split_run_docx(
        [
            ["Day {{Study_", "Day(s)}} of ", "{{Num}}", "{{ junk }}"],
            ["{%p for t in ", "rows %}"],
            ["{{t.name}}"],
            ["{%p endfor %}"],
        ]
    )
    out = engine.render(
        template,
        {"Study_Days": "3", "Study_Number": "S1", "items": [{"name": "a"}]},
        tag_map={
            "Study_Day(s)": "Study_Days",
            "Num": "Study_Number",
            "junk": "",
            "rows": "items",
        },
    )
    assert paragraphs(out) == ["Day 3 of S1", "a"]


def test_a_snippet_is_the_sentence_around_a_tag_cut_at_word_breaks():
    long_before = "This Change Order to Work Order is between the Sponsor named here "
    long_after = (
        " and Brightway Science, LLC, entered into under the Agreement dated today."
    )
    template = _split_run_docx(
        [
            ["Smith & Co for {{Fax", "_No}} only."],
            [long_before + "{{Client_Name}}" + long_after],
        ]
    )
    snippets = engine.tag_snippets(template, ["Fax_No", "Client_Name", "absent"])
    # Alone in its paragraph (a table cell): the label before it gives it sense.
    cell = _split_run_docx([["Study Number:"], ["{{StudyNumber}}"]])
    assert engine.tag_snippets(cell, ["StudyNumber"]) == {
        "StudyNumber": "Study Number: {{StudyNumber}}"
    }
    # A later use with words of its own is preferred.
    later = _split_run_docx(
        [["Label"], ["{{StudyNumber}}"], ["Study {{StudyNumber}} is due today."]]
    )
    assert engine.tag_snippets(later, ["StudyNumber"]) == {
        "StudyNumber": "Study {{StudyNumber}} is due today."
    }
    # Joined across runs, and "&" as written, not as XML.
    assert snippets["Fax_No"] == "Smith & Co for {{Fax_No}} only."
    client = snippets["Client_Name"]
    assert client.startswith("…") and client.endswith("…")
    assert "{{Client_Name}}" in client
    assert len(client) < len(long_before + long_after)
    assert " Sponsor named here {{Client_Name}} and Brightway" in client
    assert "absent" not in snippets


def test_healing_moves_characters_without_changing_the_text():
    template = _split_run_docx([["Keep ", "{{a", "}} exactly ", "{{ b }}"]])
    healed = engine.heal_split_tags(template)
    assert paragraphs(healed) == ["Keep {{a}} exactly {{ b }}"]
    assert engine.heal_split_tags(healed) == healed


def _docx_without_list_styles(lines: list[str]) -> bytes:
    """A template like the company's: no "List Bullet" / "List Number" styles,
    which the HTML converter asks for by name."""
    from docx.oxml.ns import qn

    document = Document()
    styles = document.styles.element
    for style in list(styles.findall(qn("w:style"))):
        name = style.find(qn("w:name"))
        if name is not None and name.get(qn("w:val")) in ("List Bullet", "List Number"):
            styles.remove(style)
    for line in lines:
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def test_lists_render_in_a_template_without_list_styles():
    """Found rendering the real Study-SOP template (2026-10-08): the bullet
    list in Impact Assessment made the converter fail half way, and the
    plain-text fallback was added after the half-written part, so the text
    printed twice and the list was lost."""
    template = _docx_without_list_styles(["Before", "{{body}}", "After"])
    out = engine.render(
        template,
        {
            "body": "<p>None on the samples.</p><ul><li>Logged</li><li>Re-<b>checked</b></li></ul><ol><li>First</li><li>Second</li></ol>"
        },
        html_keys={"body"},
    )
    assert paragraphs(out) == [
        "Before",
        "None on the samples.",
        "• Logged",
        "• Re-checked",
        "1. First",
        "2. Second",
        "After",
    ]


def test_a_failed_conversion_leaves_only_the_plain_text(monkeypatch):
    """Whatever the converter wrote before failing is thrown away; the field
    prints once, as text."""
    from htmldocx import HtmlToDocx

    def half_then_fail(self, html, document):
        document.add_paragraph("half written")
        raise ValueError("converter gave up")

    monkeypatch.setattr(HtmlToDocx, "add_html_to_document", half_then_fail)
    out = engine.render(
        make_docx(["{{body}}"]), {"body": "<p>One</p><p>Two</p>"}, html_keys={"body"}
    )
    assert paragraphs(out) == ["One Two"]
