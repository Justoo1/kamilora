"""The blocks a page is made of.

A page's content is a list of blocks. Each kind of block has its own
schema here, and a page is only stored once every block passes its own
(``Block`` is a union told apart by ``type``), so nothing malformed can
reach the public site, which prints these fields without checking again.

Conventions the rest of the module relies on:

* A key named ``media_id``, or ending in ``_media_id``, holds the id of a
  ``web_media`` row. ``media_ids_in`` finds them all, so the service can
  check they exist and the API can send the files' addresses alongside.
* A key named ``html`` or ending in ``_html`` is rich text, cleaned here.
* Plain text is trimmed; whitespace only is empty.
* ``href`` is a path on the site ("/admissions"), a place on the page
  ("#fees"), or an http(s), mailto or tel address. Never ``javascript:``.

The frontend mirrors these in ``frontend/lib/website-blocks.ts``; a block
added here needs its form and its component there.
"""

import re
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlparse
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import FieldValueError, clean_text

from .sanitize import MAX_HTML, clean_html, is_empty_html

MAX_BLOCKS = 100

HEADING_LEN = 160
TEXT_LEN = 600
LABEL_LEN = 60
HREF_LEN = 500

_HREF = re.compile(r"^(/|#|https?://|mailto:|tel:)", re.IGNORECASE)
_BLOCK_ID = re.compile(r"^[A-Za-z0-9_-]{6,40}$")
_ANCHOR = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{6,20}$")


def check_href(value: str | None, *, label: str = "Link") -> str | None:
    """A link's address, or None when blank."""
    value = clean_text(value)
    if value is None:
        return None
    if any(ch.isspace() for ch in value) or not _HREF.match(value):
        raise ValueError(
            f"{label} must start with /, #, http://, https://, mailto: or tel:."
        )
    if value.startswith("//"):
        raise ValueError(f"{label} must start with a single /.")
    return value


class _Model(BaseModel):
    """Trims every string; refuses fields the block does not have."""

    model_config = ConfigDict(extra="forbid")

    # A model validator, not a field one: the union tells blocks apart by
    # ``type``, and a field that names the kind can't have its own validator.
    @model_validator(mode="before")
    @classmethod
    def _trim(cls, data):
        if not isinstance(data, dict):
            return data
        return {name: _clean_value(name, value) for name, value in data.items()}


def _clean_value(name: str, value):
    if not isinstance(value, str) or name in {"type", "id"}:
        return value
    if name == "html" or name.endswith("_html"):
        cleaned = clean_html(value)
        if len(cleaned) > MAX_HTML:
            raise FieldValueError(name, "Text is too long.")
        return "" if is_empty_html(cleaned) else cleaned
    # Blank becomes None: a required field then says it is required, an
    # optional one stores nothing.
    return clean_text(value)


Heading = Annotated[str | None, Field(default=None, max_length=HEADING_LEN)]
Text = Annotated[str | None, Field(default=None, max_length=TEXT_LEN)]
Html = Annotated[str, Field(default="")]
MediaId = UUID | None


class Link(_Model):
    label: str = Field(min_length=1, max_length=LABEL_LEN)
    href: str = Field(min_length=1, max_length=HREF_LEN)

    @field_validator("href")
    @classmethod
    def _href(cls, value):
        return check_href(value)


class Section(_Model):
    """How a block sits on the page. Every block has one."""

    #: none = the page's background; tint = a light wash of the brand
    #: colour; brand = the brand colour; dark; image = a picture behind it.
    background: Literal["none", "tint", "brand", "dark", "image"] = "none"
    background_media_id: MediaId = None
    width: Literal["narrow", "normal", "wide"] = "normal"
    spacing: Literal["small", "normal", "large"] = "normal"
    #: Kept in the page but not shown to visitors.
    hidden: bool = False
    #: A name a link can jump to ("#fees").
    anchor: str | None = Field(default=None, max_length=60)

    @field_validator("anchor")
    @classmethod
    def _anchor(cls, value):
        if value is None:
            return None
        value = value.lower()
        if not _ANCHOR.match(value):
            raise ValueError(
                "Anchor can only have lowercase letters, digits and hyphens."
            )
        return value

    @model_validator(mode="after")
    def _image_needs_a_picture(self):
        if self.background == "image" and self.background_media_id is None:
            raise FieldValueError(
                "background_media_id", "Choose a picture for the background."
            )
        if self.background != "image":
            self.background_media_id = None
        return self


class _Block(_Model):
    #: Made by the editor; unique within the page.
    id: str = Field(min_length=6, max_length=40)
    section: Section = Field(default_factory=Section)

    @field_validator("id")
    @classmethod
    def _id(cls, value):
        if not _BLOCK_ID.match(value):
            raise ValueError("Block id is not valid.")
        return value


# ── The blocks ────────────────────────────────────────────────────────────────


class HeroBlock(_Block):
    type: Literal["hero"]
    eyebrow: str | None = Field(default=None, max_length=80)
    heading: str = Field(min_length=1, max_length=HEADING_LEN)
    text: Text
    media_id: MediaId = None
    #: centre = text over the picture; split = text beside it.
    layout: Literal["centre", "left", "split"] = "centre"
    primary: Link | None = None
    secondary: Link | None = None


class RichTextBlock(_Block):
    type: Literal["rich_text"]
    html: Html


class ImageBlock(_Block):
    type: Literal["image"]
    media_id: MediaId = None
    caption: str | None = Field(default=None, max_length=300)
    href: str | None = Field(default=None, max_length=HREF_LEN)
    size: Literal["medium", "large", "full"] = "large"

    @field_validator("href")
    @classmethod
    def _href(cls, value):
        return check_href(value)


class ImageTextBlock(_Block):
    type: Literal["image_text"]
    media_id: MediaId = None
    image_side: Literal["left", "right"] = "left"
    heading: Heading
    html: Html
    button: Link | None = None


class GalleryItem(_Model):
    media_id: UUID
    caption: str | None = Field(default=None, max_length=200)


class GalleryBlock(_Block):
    type: Literal["gallery"]
    heading: Heading
    columns: int = Field(default=3, ge=2, le=4)
    items: list[GalleryItem] = Field(default_factory=list, max_length=60)


class FactItem(_Model):
    value: str = Field(min_length=1, max_length=20)
    label: str = Field(min_length=1, max_length=80)


class FactsBlock(_Block):
    type: Literal["facts"]
    heading: Heading
    items: list[FactItem] = Field(default_factory=list, max_length=8)


class CardItem(_Model):
    title: str = Field(min_length=1, max_length=100)
    text: str | None = Field(default=None, max_length=400)
    media_id: MediaId = None
    href: str | None = Field(default=None, max_length=HREF_LEN)

    @field_validator("href")
    @classmethod
    def _href(cls, value):
        return check_href(value)


class CardsBlock(_Block):
    type: Literal["cards"]
    heading: Heading
    text: Text
    columns: int = Field(default=3, ge=2, le=4)
    items: list[CardItem] = Field(default_factory=list, max_length=12)


class StaffItem(_Model):
    name: str = Field(min_length=1, max_length=120)
    role: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=600)
    media_id: MediaId = None


class StaffBlock(_Block):
    type: Literal["staff"]
    heading: Heading
    text: Text
    items: list[StaffItem] = Field(default_factory=list, max_length=60)


class TestimonialItem(_Model):
    quote: str = Field(min_length=1, max_length=600)
    name: str = Field(min_length=1, max_length=120)
    role: str | None = Field(default=None, max_length=120)
    media_id: MediaId = None


class TestimonialsBlock(_Block):
    type: Literal["testimonials"]
    heading: Heading
    items: list[TestimonialItem] = Field(default_factory=list, max_length=20)


class FaqItem(_Model):
    question: str = Field(min_length=1, max_length=300)
    answer_html: Html


class FaqBlock(_Block):
    type: Literal["faq"]
    heading: Heading
    items: list[FaqItem] = Field(default_factory=list, max_length=40)


class CtaBlock(_Block):
    type: Literal["cta"]
    heading: str = Field(min_length=1, max_length=HEADING_LEN)
    text: Text
    primary: Link | None = None
    secondary: Link | None = None


class ContactBlock(_Block):
    """The site's own contact details (Website → Settings), so they are
    typed once and every page that shows them stays right."""

    type: Literal["contact"]
    heading: Heading
    text: Text
    show_address: bool = True
    show_phone: bool = True
    show_email: bool = True
    show_hours: bool = True
    show_social: bool = False


class MapBlock(_Block):
    type: Literal["map"]
    heading: Heading
    #: Shown under the map and used as its title for screen readers.
    label: str | None = Field(default=None, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    zoom: int = Field(default=15, ge=3, le=18)


class VideoBlock(_Block):
    """A YouTube or Vimeo film. The editor pastes the address; what is
    stored is the provider and the film's id, so the page can only ever
    frame those two sites."""

    type: Literal["video"]
    heading: Heading
    url: str = Field(min_length=1, max_length=HREF_LEN)
    provider: Literal["youtube", "vimeo"] | None = None
    video_id: str | None = Field(default=None, max_length=20)
    caption: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _parse(self):
        found = parse_video_url(self.url)
        if found is None:
            raise FieldValueError(
                "url", "Video address must be a YouTube or Vimeo link."
            )
        self.provider, self.video_id = found
        return self


class DownloadItem(_Model):
    media_id: UUID
    title: str = Field(min_length=1, max_length=150)
    text: str | None = Field(default=None, max_length=300)


class DownloadsBlock(_Block):
    type: Literal["downloads"]
    heading: Heading
    text: Text
    items: list[DownloadItem] = Field(default_factory=list, max_length=30)


class FormBlock(_Block):
    type: Literal["form"]
    heading: Heading
    text: Text
    form_id: UUID | None = None


class NewsBlock(_Block):
    type: Literal["news"]
    heading: Heading
    kind: Literal["all", "news", "announcement"] = "all"
    count: int = Field(default=3, ge=1, le=12)
    show_all_link: bool = True


class EventsBlock(_Block):
    type: Literal["events"]
    heading: Heading
    count: int = Field(default=4, ge=1, le=12)
    show_all_link: bool = True


class SourceBlock(_Block):
    """Content another app supplies (a school's term dates, an "apply now"
    panel). ``source`` names it; the service checks it is registered."""

    type: Literal["source"]
    source: str = Field(min_length=1, max_length=60, pattern=r"^[a-z_]+\.[a-z_]+$")
    heading: Heading
    text: Text


class SpacerBlock(_Block):
    type: Literal["spacer"]
    size: Literal["small", "medium", "large"] = "medium"
    line: bool = False


Block = Annotated[
    HeroBlock
    | RichTextBlock
    | ImageBlock
    | ImageTextBlock
    | GalleryBlock
    | FactsBlock
    | CardsBlock
    | StaffBlock
    | TestimonialsBlock
    | FaqBlock
    | CtaBlock
    | ContactBlock
    | MapBlock
    | VideoBlock
    | DownloadsBlock
    | FormBlock
    | NewsBlock
    | EventsBlock
    | SourceBlock
    | SpacerBlock,
    Field(discriminator="type"),
]

#: What each block is called in messages and the audit trail.
BLOCK_LABELS = {
    "hero": "Hero",
    "rich_text": "Text",
    "image": "Image",
    "image_text": "Image and text",
    "gallery": "Gallery",
    "facts": "Facts",
    "cards": "Cards",
    "staff": "Staff",
    "testimonials": "Testimonials",
    "faq": "Questions and answers",
    "cta": "Call to action",
    "contact": "Contact details",
    "map": "Map",
    "video": "Video",
    "downloads": "Downloads",
    "form": "Form",
    "news": "Latest news",
    "events": "Upcoming events",
    "source": "Live content",
    "spacer": "Spacer",
}


# ── Helpers ───────────────────────────────────────────────────────────────────


def parse_video_url(url: str) -> tuple[str, str] | None:
    """(provider, id) for a YouTube or Vimeo address, else None."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    parts = [p for p in parsed.path.split("/") if p]
    video_id: str | None = None
    provider: str | None = None
    if host == "youtu.be" and parts:
        provider, video_id = "youtube", parts[0]
    elif host in {"youtube.com", "youtube-nocookie.com"}:
        provider = "youtube"
        if parts[:1] == ["watch"]:
            video_id = (parse_qs(parsed.query).get("v") or [None])[0]
        elif len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            video_id = parts[1]
    elif host in {"vimeo.com", "player.vimeo.com"}:
        provider = "vimeo"
        digits = [p for p in parts if p.isdigit()]
        video_id = digits[0] if digits else None
    if provider is None or video_id is None or not _VIDEO_ID.match(video_id):
        return None
    return provider, video_id


def dump_blocks(blocks: list) -> list[dict]:
    """Validated blocks as the plain JSON that is stored."""
    return [block.model_dump(mode="json") for block in blocks]


def check_unique_ids(blocks: list) -> None:
    seen: set[str] = set()
    for block in blocks:
        if block.id in seen:
            raise FieldValueError("content", "Two blocks have the same id.")
        seen.add(block.id)


def _walk(value, found: set[str], key: str | None, wanted) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _walk(v, found, k, wanted)
    elif isinstance(value, list):
        for item in value:
            _walk(item, found, key, wanted)
    elif isinstance(value, str) and key is not None and wanted(key):
        found.add(value)


def media_ids_in(content) -> set[str]:
    """Every media id a list of stored blocks points at."""
    found: set[str] = set()
    _walk(content, found, None, lambda k: k == "media_id" or k.endswith("_media_id"))
    return found


def form_ids_in(content) -> set[str]:
    found: set[str] = set()
    _walk(content, found, None, lambda k: k == "form_id")
    return found


def sources_in(content) -> set[str]:
    return {
        block["source"]
        for block in content or []
        if isinstance(block, dict) and block.get("type") == "source"
    }


def block_types_in(content) -> list[str]:
    return [b.get("type", "") for b in content or [] if isinstance(b, dict)]
