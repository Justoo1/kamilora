"""Block schemas, the HTML cleaner, tokens and helpers, without the API."""

import typing

import pytest
from pydantic import TypeAdapter, ValidationError

from api.v1.website import spam
from api.v1.website.blocks import BLOCK_LABELS, Block, media_ids_in, parse_video_url
from api.v1.website.sanitize import clean_html, html_to_text, is_empty_html
from api.v1.website.schemas import Theme, contrast_ratio, readable_on, slugify

BLOCKS = TypeAdapter(list[Block])


def _kind(model) -> str:
    return typing.get_args(model.model_fields["type"].annotation)[0]


def test_every_block_type_has_a_label():
    union = typing.get_args(typing.get_args(Block)[0])
    assert {_kind(model) for model in union} == set(BLOCK_LABELS)


def test_clean_html_keeps_the_editors_tags_only():
    dirty = (
        '<h2 style="color:red">Title</h2><p class="x">A <strong>b</strong> '
        '<a href="https://x.example" onclick="y()">link</a>'
        "<img src=x onerror=1><script>bad()</script><style>p{}</style></p>"
        '<!-- note --><table><tr><td colspan="2">c</td></tr></table>'
    )
    clean = clean_html(dirty)
    assert "<h2>Title</h2>" in clean and "<strong>b</strong>" in clean
    assert 'href="https://x.example"' in clean
    assert 'rel="noopener noreferrer"' in clean
    assert 'colspan="2"' in clean
    for gone in ("style", "class", "onclick", "<img", "script", "bad()", "note"):
        assert gone not in clean, gone
    assert "javascript" not in clean_html('<a href="javascript:alert(1)">x</a>')
    assert "data:" not in clean_html('<a href="data:text/html,x">x</a>')


def test_empty_and_text_helpers():
    assert is_empty_html("<p></p>")
    assert is_empty_html("<p> &nbsp; </p>")
    assert is_empty_html(None)
    assert not is_empty_html("<hr>")
    assert not is_empty_html("<p>a</p>")
    assert html_to_text("<p>Tom &amp; <b>Ama</b></p><p>x</p>") == "Tom & Ama x"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3", ("youtube", "dQw4w9WgXcQ")),
        ("https://youtu.be/dQw4w9WgXcQ", ("youtube", "dQw4w9WgXcQ")),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", ("youtube", "dQw4w9WgXcQ")),
        ("https://vimeo.com/123456789", ("vimeo", "123456789")),
        ("https://player.vimeo.com/video/123456789", ("vimeo", "123456789")),
        ("https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ", None),
        ("javascript:alert(1)", None),
        ('https://www.youtube.com/watch?v="><script>', None),
        ("https://example.org/video.mp4", None),
    ],
)
def test_parse_video_url(url, expected):
    assert parse_video_url(url) == expected


def test_media_ids_are_found_wherever_they_sit():
    content = [
        {"type": "hero", "media_id": "a", "section": {"background_media_id": "b"}},
        {"type": "gallery", "items": [{"media_id": "c"}, {"media_id": None}]},
        {"type": "form", "form_id": "not-media"},
    ]
    assert media_ids_in(content) == {"a", "b", "c"}
    assert media_ids_in(None) == set()


@pytest.mark.parametrize(
    "bad",
    [
        {
            "id": "abcdef12",
            "type": "facts",
            "items": [{"value": "1", "label": "x"}] * 9,
        },
        {"id": "bad id!", "type": "spacer"},
        {"id": "abcdef12", "type": "hero", "heading": "x" * 161},
        {"id": "abcdef12", "type": "spacer", "section": {"anchor": "Has Space"}},
        {"id": "abcdef12", "type": "image", "href": "//evil.example"},
    ],
)
def test_limits_hold(bad):
    with pytest.raises(ValidationError):
        BLOCKS.validate_python([bad])


def test_theme_contrast_and_slugs():
    assert round(contrast_ratio("#000000", "#ffffff")) == 21
    assert readable_on("#0f766e") == "#ffffff"
    assert readable_on("#fde047") == "#000000"
    with pytest.raises(ValidationError):
        Theme(text="#cccccc", background="#ffffff")
    assert slugify("  Our Staff & Board! ") == "our-staff-board"
    assert slugify("News") == "page"
    assert slugify("???", fallback="post") == "post"


def test_form_tokens():
    token = spam.issue_token("form-1", at=1000)
    assert spam.token_age("form-1", token, at=1060) == 60
    assert spam.token_age("form-2", token, at=1060) is None
    assert spam.token_age("form-1", token, at=999) is None
    assert spam.token_age("form-1", token + "0", at=1060) is None
    assert spam.token_age("form-1", "garbage", at=1060) is None
    one_link = ["hello http://a.example"]
    assert spam.spam_reason(trap="", age_seconds=30, texts=one_link) is None


def test_bots_are_recognised():
    from api.v1.website.services.site import looks_like_a_bot

    assert looks_like_a_bot(None)
    assert looks_like_a_bot("curl/8.4.0")
    assert looks_like_a_bot(
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    )
    assert not looks_like_a_bot(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
    )
