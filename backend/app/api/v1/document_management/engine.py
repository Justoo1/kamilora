"""The `.docx` merge engine: read a template's tags, render a context into it.

A port of the Odoo addon's controller and `utils.html_to_subdoc`, with the
parts that only worked by accident made deliberate:

* **HTML fields become real paragraphs.** Odoo inserted a sub-document through
  a plain `{{Field}}` tag. docxtpl then writes the sub-document's paragraphs
  *inside the run that held the tag* — a `<w:p>` inside a `<w:r>`, which Word
  repairs silently and python-docx reads as an empty paragraph (checked
  2026-10-08). The engine rewrites such a tag to docxtpl's `{{p Field}}` form
  when it stands alone in its paragraph, which is what the shipped templates
  do; a tag sharing a paragraph with other text gets the HTML as plain text
  instead, so nothing is lost either way.
* **Tags are read before anything is rendered**, from every XML part of the
  file, so the Templates page can report what a file asks for.
* **A render failure is an error with a reason**, not an HTTP 200 reading
  "Template not found". Jinja's own message is passed through: it names the
  tag, which is what the person fixing the template needs.
* **Text is escaped.** A sponsor called "Smith & Co" broke the XML in Odoo.

Nothing here touches the database.
"""

from __future__ import annotations

import base64
import io
import re
import zipfile
from dataclasses import dataclass, field
from html import unescape as html_unescape

from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm
from docxtpl import DocxTemplate, InlineImage
from htmldocx import HtmlToDocx
from jinja2 import exceptions as jinja_exceptions
from PIL import Image

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

#: Prefix of the plain-text twin an HTML key gets when its tag shares a
#: paragraph with other text (see `_promote_html_tags`).
TEXT_TWIN = "_text_"

#: The Odoo controller placed every signature at 50 × 20 mm.
SIGNATURE_WIDTH_MM = 50
SIGNATURE_HEIGHT_MM = 20

_XML_TAG = re.compile(r"<[^>]+>")
_EXPRESSION = re.compile(r"{{(.*?)}}", re.S)
_STATEMENT = re.compile(r"{%(.*?)%}", re.S)
_PARAGRAPH = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_WORD_PARTS = re.compile(
    r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$"
)
_RUN_TEXT = re.compile(r"(<w:t(?:\s[^>]*)?>)(.*?)(</w:t>)", re.S)
_ANY_TAG = re.compile(r"{{.*?}}|{%.*?%}", re.S)


def _rewrite_parts(data: bytes, transform) -> bytes:
    """Re-zip `data` with `transform(xml)` applied to the body, headers and
    footers; every other part is copied byte for byte."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in source.infolist():
            content = source.read(item.filename)
            if _WORD_PARTS.match(item.filename):
                content = transform(content.decode("utf-8")).encode("utf-8")
            out.writestr(item, content)
    return out_buf.getvalue()


def _heal_paragraph(paragraph: str) -> str:
    """Join a tag Word split across runs into the run where it starts.

    Word breaks text into runs on spell-check marks, formatting changes and
    its own whims, so a typed `{{Study_Days}}` often sits in the XML as
    `{{Study_` + `Days}}`. docxtpl only sees a tag that is whole within one
    run and renders a split one as literal text or blank. The characters are
    moved, never changed: the paragraph's text reads the same before and
    after, and the first run's formatting carries the tag.
    """
    segments = list(_RUN_TEXT.finditer(paragraph))
    if len(segments) < 2:
        return paragraph
    texts = [m.group(2) for m in segments]
    full = "".join(texts)
    spans = [m.span() for m in _ANY_TAG.finditer(full)]
    if not spans:
        return paragraph
    changed = False
    # Last tag first: a merge only moves characters between the runs the tag
    # touches, so the offsets of every earlier tag stay valid.
    for start, end in reversed(spans):
        starts = []
        position = 0
        for text in texts:
            starts.append(position)
            position += len(text)
        first = max(i for i, s in enumerate(starts) if s <= start)
        last = max(i for i, s in enumerate(starts) if s < end)
        if first == last:
            continue
        head = texts[first][: start - starts[first]]
        tail = texts[last][end - starts[last] :]
        texts[first] = head + full[start:end] + tail
        for i in range(first + 1, last + 1):
            texts[i] = ""
        changed = True
    if not changed:
        return paragraph
    out = []
    cursor = 0
    for match, text in zip(segments, texts, strict=True):
        out.append(paragraph[cursor : match.start()])
        opening = match.group(1)
        # A run that now starts or ends with a space must say so, or Word
        # drops the space.
        if "xml:space" not in opening and text != text.strip():
            opening = opening[:-1] + ' xml:space="preserve">'
        out.append(opening + text + match.group(3))
        cursor = match.end()
    out.append(paragraph[cursor:])
    return "".join(out)


def heal_split_tags(data: bytes) -> bytes:
    """`data` with every run-split tag re-joined (see `_heal_paragraph`)."""
    return _rewrite_parts(
        data, lambda xml: _PARAGRAPH.sub(lambda m: _heal_paragraph(m.group(0)), xml)
    )


class TemplateError(Exception):
    """A template this engine cannot use, with the reason in words."""


class RenderError(Exception):
    """The template parsed but a render failed — the message names the tag."""


@dataclass
class TemplateTags:
    expressions: list[str] = field(default_factory=list)
    statements: list[str] = field(default_factory=list)


def _word_parts(archive: zipfile.ZipFile) -> list[str]:
    return [name for name in archive.namelist() if _WORD_PARTS.match(name)]


def is_docx(data: bytes) -> bool:
    """A `.docx` is a zip holding `word/document.xml` — checked on the bytes,
    never on the name or the declared content type."""
    if data[:4] != b"PK\x03\x04":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return "word/document.xml" in archive.namelist()
    except zipfile.BadZipFile:
        return False


def read_tags(data: bytes) -> TemplateTags:
    """Every `{{ }}` and `{% %}` in the body, headers and footers.

    Word splits text across runs freely; the regexes run over the part's text
    with the XML tags stripped, so a tag Word split into three runs still
    reads as one. (docxtpl itself needs each tag in one run to render it — a
    tag that reads here but renders blank is that case, and the fix is to
    retype the tag in Word in one go.)
    """
    tags = TemplateTags()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in _word_parts(archive):
            text = _XML_TAG.sub(
                "", archive.read(name).decode("utf-8", errors="replace")
            )
            tags.expressions.extend(m.strip() for m in _EXPRESSION.findall(text))
            tags.statements.extend(m.strip() for m in _STATEMENT.findall(text))
    return tags


#: How much of the sentence either side of a tag `tag_snippets` keeps.
SNIPPET_REACH = 60


def tag_snippets(data: bytes, tags: list[str]) -> dict[str, str]:
    """{tag: the text around its first use in the file}, so whoever maps a
    variable sees the sentence it sits in (Nii, 2026-10-17: make resolving a
    template easy for people who wrote it but are not technical).

    A tag is found as a `{{ tag }}` or as the list of a `{% for … in tag %}`.
    The text is the paragraph's, cut to about `SNIPPET_REACH` characters
    either side at a word break, with "…" where it was cut. A tag alone in
    its paragraph (a table cell, often) gets the end of the paragraph before
    it, usually the cell's label, unless a later use has words of its own.
    """
    wanted = {
        tag: re.compile(
            r"{{\s*(?:(?:p|r|tr|tc)\s+)?"
            + re.escape(tag)
            + r"\s*}}|{%-?\s*(?:(?:p|r|tr|tc)\s+)?for\s+[^%]*?\s+in\s+"
            + re.escape(tag)
            + r"(?=[\s%|-])[^%]*%}"
        )
        for tag in tags
    }
    found: dict[str, str] = {}
    alone: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in _word_parts(archive):
            xml = archive.read(name).decode("utf-8", errors="replace")
            before = ""
            for paragraph in _PARAGRAPH.findall(xml):
                text = _XML_TAG.sub("", paragraph)
                words = _ANY_TAG.sub("", text).strip()
                for tag, pattern in wanted.items():
                    if tag in found:
                        continue
                    match = pattern.search(text)
                    if not match:
                        continue
                    if words:
                        found[tag] = _cut_around(text, match.start(), match.end())
                    elif tag not in alone:
                        lead = before[-SNIPPET_REACH:]
                        if len(lead) < len(before):
                            space = lead.find(" ")
                            lead = "…" + (lead[space + 1 :] if space != -1 else lead)
                        alone[tag] = " ".join(
                            html_unescape(f"{lead} {text.strip()}").split()
                        )
                if words:
                    before = text
                if len(found) == len(wanted):
                    return found
    return {**alone, **found}


def _cut_around(text: str, start: int, end: int) -> str:
    left = max(0, start - SNIPPET_REACH)
    right = min(len(text), end + SNIPPET_REACH)
    if left > 0:
        space = text.find(" ", left, start)
        left = space + 1 if space != -1 else left
    if right < len(text):
        space = text.rfind(" ", end, right)
        right = space if space != -1 else right
    snippet = " ".join(html_unescape(text[left:right]).split())
    return ("…" if left > 0 else "") + snippet + ("…" if right < len(text) else "")


# ── Rendering ─────────────────────────────────────────────────────────────


def apply_tag_map(data: bytes, tag_map: dict[str, str]) -> bytes:
    """Point each mapped tag at the field it was mapped to.

    `tag_map` is {tag as `read_tags` reads it: key, or "" to print nothing}
    (the template form's Variables panel). `{{ tag }}` becomes `{{ key }}`,
    keeping a docxtpl modifier, or disappears; a loop's source,
    `{% for x in tag %}`, becomes the key, or an empty list. The tags must
    be whole within their runs (`heal_split_tags` first); the stored file is
    never changed.
    """
    if not tag_map:
        return data
    rules = []
    for tag, key in tag_map.items():
        escaped = re.escape(tag)
        rules.append(
            (
                re.compile(r"{{(\s*(?:(?:p|r|tr|tc)\s+)?)" + escaped + r"(\s*)}}"),
                (lambda m, key=key: "{{" + m.group(1) + key + m.group(2) + "}}")
                if key
                else "",
            )
        )
        rules.append(
            (
                re.compile(
                    r"({%-?\s*(?:(?:p|r|tr|tc)\s+)?for\s+[^%]*?\s+in\s+)"
                    + escaped
                    + r"(?=[\s%|-])"
                ),
                lambda m, key=key: m.group(1) + (key or "[]"),
            )
        )

    def transform(xml: str) -> str:
        for pattern, replacement in rules:
            xml = pattern.sub(replacement, xml)
        return xml

    return _rewrite_parts(data, transform)


def _promote_html_tags(data: bytes, html_keys: set[str]) -> tuple[bytes, set[str]]:
    """Rewrite `{{Key}}` to `{{p Key}}` where the tag is alone in its paragraph.

    Returns the rewritten file and the keys that were promoted; the rest are
    rendered as plain text by the caller.
    """
    if not html_keys:
        return data, set()
    promoted: set[str] = set()
    tags = {key: re.compile(r"{{\s*" + re.escape(key) + r"\s*}}") for key in html_keys}

    def rewrite(match: re.Match) -> str:
        paragraph = match.group(0)
        inner = _XML_TAG.sub("", paragraph).strip()
        for key, tag in tags.items():
            if not tag.search(paragraph):
                continue
            if tag.fullmatch(inner):
                promoted.add(key)
                return tag.sub("{{p " + key + "}}", paragraph)
            # Shares the paragraph with other text: the same key may be a
            # sub-document elsewhere in the file, so this occurrence reads
            # the plain-text twin instead.
            paragraph = tag.sub("{{" + TEXT_TWIN + key + "}}", paragraph)
        return paragraph

    rewritten = _rewrite_parts(data, lambda xml: _PARAGRAPH.sub(rewrite, xml))
    return rewritten, promoted


#: The paragraph styles htmldocx asks for, by name, for each list kind.
_LIST_STYLES = {"ul": "List Bullet", "ol": "List Number"}


def _lists_as_paragraphs(html: str, kinds: set[str]) -> str:
    """Rewrite `<ul>`/`<ol>` of the given kinds as `<p>• item</p>` /
    `<p>1. item</p>`, keeping the items' inline markup.

    htmldocx writes a list item as a paragraph in the "List Bullet" or "List
    Number" style and fails outright when the template has no such style —
    and the company's templates have neither (found on the real Study-SOP
    template, 2026-10-08). A typed bullet reads the same on paper and needs
    no style.
    """
    soup = BeautifulSoup(html, "html.parser")
    # Reversed document order: an inner list is rewritten before the item
    # that holds it.
    for listing in reversed(soup.find_all(list(kinds))):
        paragraphs = []
        items = listing.find_all("li", recursive=False)
        for number, item in enumerate(items, start=1):
            paragraph = soup.new_tag("p")
            paragraph.append("• " if listing.name == "ul" else f"{number}. ")
            for child in list(item.contents):
                paragraph.append(child.extract())
            paragraphs.append(paragraph)
        for paragraph in reversed(paragraphs):
            listing.insert_after(paragraph)
        listing.decompose()
    return str(soup)


def _html_to_subdoc(template: DocxTemplate, html: str, template_bytes: bytes):
    """An HTML field as a sub-document that inherits the template's styles.

    Based on the template's own bytes with the body emptied (Odoo's trick),
    because a sub-document built from a blank `Document()` carries style ids
    the template does not have, and Word reports the merged file as damaged.
    """
    base = Document(io.BytesIO(template_bytes))
    body = base.element.body

    def empty_body() -> None:
        for child in list(body):
            if child.tag != qn("w:sectPr"):
                body.remove(child)

    empty_body()
    style_names = {style.name for style in base.styles}
    missing = {kind for kind, name in _LIST_STYLES.items() if name not in style_names}
    if missing:
        html = _lists_as_paragraphs(html, missing)
    # Curly braces inside the HTML would otherwise be read as tags.
    html = html.replace("{", "&#123;").replace("}", "&#125;")
    try:
        HtmlToDocx().add_html_to_document(html, base)
    except Exception:  # noqa: BLE001 - any markup htmldocx chokes on falls back to text
        # Throw away whatever the converter wrote before it gave up, or the
        # field prints twice: half as paragraphs, then again as text.
        empty_body()
        base.add_paragraph(html_to_text(html))
    buf = io.BytesIO()
    base.save(buf)
    buf.seek(0)
    return template.new_subdoc(buf)


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    text = BeautifulSoup(html, "html.parser").get_text(separator=" ")
    return " ".join(text.split())


def _image_bytes(value: str | bytes | None) -> bytes | None:
    """A drawn signature arrives as a `data:image/png;base64,…` URL (the
    signature pad's format) or as raw bytes."""
    if not value:
        return None
    if isinstance(value, bytes):
        return value
    payload = value.split(",", 1)[1] if value.startswith("data:") else value
    try:
        data = base64.b64decode(payload, validate=True)
    except (ValueError, TypeError):
        return None
    # python-docx only recognises an image when it is placed, which is in
    # the middle of the render; check it here so a bad one blanks its slot
    # instead of failing the whole document.
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception:  # noqa: BLE001 - not an image, whatever Pillow objects to
        return None
    return data


def render(
    template_bytes: bytes,
    context: dict,
    *,
    html_keys: set[str] | frozenset[str] = frozenset(),
    image_keys: set[str] | frozenset[str] = frozenset(),
    tag_map: dict[str, str] | None = None,
) -> bytes:
    """Fill `template_bytes` with `context` and return the finished `.docx`.

    `html_keys` name context values that are HTML; `image_keys` name values
    that are images (base64 data URLs or bytes). Everything else is text and
    is escaped. A missing key renders blank, as it did in Odoo. `tag_map`
    is the template's variable mapping (`apply_tag_map`).
    """
    if not is_docx(template_bytes):
        raise TemplateError("The template is not a Word .docx document.")
    try:
        healed = heal_split_tags(template_bytes)
        if tag_map:
            healed = apply_tag_map(healed, tag_map)
        prepared, promoted = _promote_html_tags(healed, set(html_keys))
        template = DocxTemplate(io.BytesIO(prepared))
    except Exception as exc:  # noqa: BLE001 - a corrupt file, whatever the cause
        raise TemplateError(f"The template could not be opened: {exc}") from exc

    filled = dict(context)
    for key in html_keys:
        html = filled.get(key) or ""
        filled[TEXT_TWIN + key] = html_to_text(html)
        if key in promoted:
            filled[key] = _html_to_subdoc(template, html, prepared)
        else:
            filled[key] = filled[TEXT_TWIN + key]
    for key in image_keys:
        data = _image_bytes(filled.get(key))
        if data is None:
            filled[key] = ""
            continue
        try:
            filled[key] = InlineImage(
                template,
                io.BytesIO(data),
                width=Mm(SIGNATURE_WIDTH_MM),
                height=Mm(SIGNATURE_HEIGHT_MM),
            )
        except Exception:  # noqa: BLE001 - an unreadable image is not worth failing the document
            filled[key] = ""

    try:
        template.render(filled, autoescape=True)
    except jinja_exceptions.TemplateSyntaxError as exc:
        raise RenderError(
            f"The template has a tag that does not parse: {exc.message}"
        ) from exc
    except jinja_exceptions.UndefinedError as exc:
        raise RenderError(
            f"The template uses a tag the export cannot fill: {exc.message}"
        ) from exc
    except jinja_exceptions.TemplateError as exc:
        raise RenderError(f"The template could not be rendered: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - docxtpl and python-docx raise their own
        raise RenderError(f"The template could not be rendered: {exc}") from exc

    out = io.BytesIO()
    template.save(out)
    return out.getvalue()
