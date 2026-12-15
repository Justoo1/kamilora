"""Cleaning what editors and visitors type before it is stored.

Rich text written in the editor is stored as HTML and printed on a public
page as it is, so it is cleaned here, on save, against the same allow-list
the editor can produce (``frontend/lib/rich-text.ts``). The public site is
rendered on the server, where the browser-side cleaner does not run, so
this is the only gate: anything outside the list is dropped, never escaped
into view.
"""

import re

import nh3

#: What the rich-text editor (TipTap StarterKit + tables) can produce.
ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "code", "pre",
    "h2", "h3", "h4", "ul", "ol", "li", "blockquote", "a", "hr",
    "table", "thead", "tbody", "tr", "th", "td",
}  # fmt: skip

ALLOWED_ATTRIBUTES = {
    "a": {"href", "target"},
    "th": {"colspan", "rowspan", "colwidth"},
    "td": {"colspan", "rowspan", "colwidth"},
}

URL_SCHEMES = {"http", "https", "mailto", "tel"}

#: The longest rich text a block, post or event holds, after cleaning.
MAX_HTML = 100_000

_TAG = re.compile(r"<[^>]*>")
_SPACES = re.compile(r"\s+")


def clean_html(value: str | None) -> str:
    """``value`` with everything outside the allow-list removed. Scripts and
    styles go with their content; an unknown tag goes but its text stays."""
    if not value:
        return ""
    cleaned = nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=URL_SCHEMES,
        link_rel="noopener noreferrer",
        strip_comments=True,
    )
    return cleaned.strip()


def html_to_text(value: str | None) -> str:
    """The words of some HTML on one line (excerpts, search, emptiness)."""
    if not value:
        return ""
    text = _TAG.sub(" ", value)
    for entity, char in (
        ("&nbsp;", " "),
        ("&amp;", "&"),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&quot;", '"'),
        ("&#39;", "'"),
    ):
        text = text.replace(entity, char)
    return _SPACES.sub(" ", text).strip()


def is_empty_html(value: str | None) -> bool:
    """No words and no table or rule: an empty editor saves ``<p></p>``."""
    if not value:
        return True
    if re.search(r"<(table|hr)\b", value, re.IGNORECASE):
        return False
    return not html_to_text(value)
