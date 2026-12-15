"""Website — request and response schemas (the API contract).

Text is trimmed and whitespace-only is empty; lengths match the columns
(CB-10). Rich text is cleaned on the way in (``sanitize.clean_html``).
Rules that need the database (an address already taken, a picture that is
not in the library, a home page being taken off the site) are the
service's. The blocks a page is made of are in ``blocks.py``.
"""

import datetime as dt
import re
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from core.validators import FieldValueError, check_date_order, clean_text

from .blocks import MAX_BLOCKS, Block, check_href, check_unique_ids
from .models import (
    ALT_LEN,
    HOST_LEN,
    NAME_LEN,
    PATH_LEN,
    SEO_DESCRIPTION_LEN,
    SEO_TITLE_LEN,
    SLUG_LEN,
    TITLE_LEN,
    URL_LEN,
    DomainKind,
    MediaKind,
    PageStatus,
    PostKind,
    PostStatus,
    SubmissionStatus,
)
from .sanitize import MAX_HTML, clean_html, is_empty_html

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_FIELD_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

#: Addresses the site itself answers on; a page or post can't take them.
RESERVED_SLUGS = frozenset(
    {
        "news", "events", "apply", "api", "site", "sitemap.xml", "robots.txt",
        "favicon.ico", "_next", "uploads", "admin", "login",
    }
)  # fmt: skip

#: Font pairs the site can be set in (heading / body). Served with the app,
#: never fetched from another company's servers.
FONT_PAIRS = ("modern", "classic", "friendly", "elegant")

SOCIAL_NETWORKS = (
    "facebook",
    "instagram",
    "x",
    "youtube",
    "linkedin",
    "tiktok",
    "whatsapp",
)

FIELD_TYPES = (
    "text",
    "long_text",
    "email",
    "phone",
    "number",
    "date",
    "choice",
    "checkbox",
    "consent",
)

MAX_FORM_FIELDS = 30
MAX_NAV_ITEMS = 60


def _clean(value):
    return clean_text(value) if isinstance(value, str) else value


def clean_slug(value: str | None, *, label: str = "Address") -> str | None:
    value = clean_text(value)
    if value is None:
        return None
    value = value.lower().strip("/")
    if not _SLUG.match(value):
        raise ValueError(
            f"{label} can only have lowercase letters, digits and hyphens."
        )
    if value in RESERVED_SLUGS:
        raise ValueError(f"{label} '{value}' is used by the site itself.")
    return value


def slugify(text: str, *, fallback: str = "page") -> str:
    """A slug made from a title: "Our Staff & Board" → "our-staff-board"."""
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    slug = slug[:SLUG_LEN].strip("-")
    if not slug or slug in RESERVED_SLUGS:
        return fallback
    return slug


class _In(BaseModel):
    """Request bodies: trim strings, refuse unknown fields."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _trim(cls, value, info):
        name = info.field_name or ""
        if isinstance(value, str) and (name in {"body", "description"}):
            cleaned = clean_html(value)
            if len(cleaned) > MAX_HTML:
                raise ValueError("Text is too long.")
            return "" if is_empty_html(cleaned) else cleaned
        return _clean(value)


class Ref(BaseModel):
    id: UUID
    name: str


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = Field(default_factory=list)


# ── Media ─────────────────────────────────────────────────────────────────────


class MediaFile(BaseModel):
    """A file as the pages use it: where it is and how big."""

    id: UUID
    kind: MediaKind
    url: str
    #: Width in pixels → address of that smaller copy (images).
    sizes: dict[str, str] = Field(default_factory=dict)
    file_name: str
    mime_type: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    alt_text: str | None = None


class MediaItem(MediaFile):
    uploaded_by: Ref | None = None
    created_at: dt.datetime
    #: Where it is used ("Page: Home"); a file in use can't be deleted.
    used_in: list[str] = Field(default_factory=list)


class MediaUpdate(_In):
    alt_text: str | None = Field(default=None, max_length=ALT_LEN)
    file_name: str | None = Field(default=None, min_length=1, max_length=255)


# ── Site ──────────────────────────────────────────────────────────────────────


class Theme(_In):
    primary: str = "#1d4ed8"
    accent: str = "#f59e0b"
    #: Page background and text; kept light-on-dark safe by the contrast check.
    background: str = "#ffffff"
    text: str = "#111827"
    fonts: Literal["modern", "classic", "friendly", "elegant"] = "modern"
    buttons: Literal["rounded", "pill", "square"] = "rounded"
    header: Literal["standard", "centred", "minimal"] = "standard"

    @field_validator("primary", "accent", "background", "text")
    @classmethod
    def _hex(cls, value):
        if not _HEX.match(value or ""):
            raise ValueError("Colour must be a six-digit hex value such as #1d4ed8.")
        return value.lower()

    @model_validator(mode="after")
    def _readable(self):
        if contrast_ratio(self.text, self.background) < 4.5:
            raise FieldValueError(
                "text",
                "Text colour is too close to the background to read. "
                "Choose a darker text or a lighter background.",
            )
        return self


def _luminance(hex_colour: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast between two hex colours (1 = none, 21 = black on white)."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_on(hex_colour: str) -> str:
    """Black or white, whichever reads better on ``hex_colour``."""
    white = contrast_ratio("#ffffff", hex_colour)
    black = contrast_ratio("#000000", hex_colour)
    return "#ffffff" if white >= black else "#000000"


class Contact(_In):
    address: str | None = Field(default=None, max_length=400)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    hours: str | None = Field(default=None, max_length=300)

    @field_validator("email", mode="before")
    @classmethod
    def _blank_email(cls, value):
        return _clean(value)


class SiteCreate(_In):
    name: str | None = Field(default=None, max_length=NAME_LEN)
    #: Start with Home, About, News, Events and Contact already written.
    with_starter_pages: bool = True


class SiteUpdate(_In):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_LEN)
    tagline: str | None = Field(default=None, max_length=200)
    theme: Theme | None = None
    logo_media_id: UUID | None = None
    favicon_media_id: UUID | None = None
    contact: Contact | None = None
    social: dict[str, str | None] | None = None
    footer_text: str | None = Field(default=None, max_length=500)
    seo_title: str | None = Field(default=None, max_length=SEO_TITLE_LEN)
    seo_description: str | None = Field(default=None, max_length=SEO_DESCRIPTION_LEN)
    share_media_id: UUID | None = None
    verification_tag: str | None = Field(default=None, max_length=200)
    announcement_active: bool | None = None
    announcement_text: str | None = Field(default=None, max_length=300)
    announcement_link: str | None = Field(default=None, max_length=URL_LEN)
    maintenance_mode: bool | None = None
    maintenance_message: str | None = Field(default=None, max_length=500)
    submission_retention_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("announcement_link")
    @classmethod
    def _link(cls, value):
        return check_href(value, label="Announcement link")

    @field_validator("verification_tag")
    @classmethod
    def _tag(cls, value):
        if value is not None and not re.match(r"^[A-Za-z0-9_\-=.]+$", value):
            raise ValueError(
                "Verification code can only have letters, digits and - _ = ."
            )
        return value

    @field_validator("social")
    @classmethod
    def _social(cls, value):
        if value is None:
            return None
        cleaned: dict[str, str] = {}
        for network, url in value.items():
            if network not in SOCIAL_NETWORKS:
                raise ValueError(f"'{network}' is not a network the site links to.")
            url = _clean(url)
            if url is None:
                continue
            # Filed under the network's own input, not the whole group.
            if len(url) > URL_LEN:
                raise FieldValueError(
                    f"social.{network}",
                    f"{network.capitalize()} link must be {URL_LEN} characters or fewer.",
                )
            if not re.match(r"^https?://\S+$", url):
                raise FieldValueError(
                    f"social.{network}",
                    f"{network.capitalize()} link must start with http:// or https://.",
                )
            cleaned[network] = url
        return cleaned


class SiteOut(BaseModel):
    id: UUID
    name: str
    tagline: str | None
    is_published: bool
    published_at: dt.datetime | None
    theme: Theme
    logo: MediaFile | None
    favicon: MediaFile | None
    #: What the site shows where no logo was chosen: the company's own.
    company_logo_url: str | None
    contact: Contact
    #: The company's details, shown as the fallback for blank fields.
    company_contact: Contact
    social: dict[str, str]
    footer_text: str | None
    seo_title: str | None
    seo_description: str | None
    share_image: MediaFile | None
    verification_tag: str | None
    announcement_active: bool
    announcement_text: str | None
    announcement_link: str | None
    maintenance_mode: bool
    maintenance_message: str | None
    submission_retention_days: int | None
    #: The address visitors use, when there is one.
    primary_url: str | None
    #: Why the site can't be switched on yet (empty when it can).
    publish_problems: list[str] = Field(default_factory=list)


class SiteState(BaseModel):
    """Whether the company has a site yet, and what to offer if not."""

    exists: bool
    site: SiteOut | None = None
    suggested_name: str
    #: The domain a free address sits under, when the deployment has one.
    base_domain: str | None = None


class PublishSite(_In):
    is_published: bool


# ── Domains ───────────────────────────────────────────────────────────────────


class DomainCreate(_In):
    kind: DomainKind
    #: A label for ``subdomain`` ("stmarys"), a hostname for ``custom``
    #: ("www.stmarys.edu.gh").
    value: str = Field(min_length=1, max_length=HOST_LEN)

    @model_validator(mode="after")
    def _shape(self):
        value = self.value.lower().rstrip(".")
        if self.kind == DomainKind.subdomain:
            if not _LABEL.match(value):
                raise FieldValueError(
                    "value",
                    "Name can only have letters, digits and hyphens, and "
                    "can't start or end with a hyphen.",
                )
        else:
            value = re.sub(r"^https?://", "", value).split("/")[0]
            labels = value.split(".")
            if (
                len(value) > HOST_LEN
                or len(labels) < 2
                or not all(_LABEL.match(part) for part in labels)
                or labels[-1].isdigit()
            ):
                raise FieldValueError("value", "Domain must look like www.example.org.")
        self.value = value
        return self


class DomainOut(BaseModel):
    id: UUID
    hostname: str
    kind: DomainKind
    is_primary: bool
    verified_at: dt.datetime | None
    last_checked_at: dt.datetime | None
    last_check_error: str | None
    url: str


# ── Pages ─────────────────────────────────────────────────────────────────────


class PageCreate(_In):
    title: str = Field(min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, max_length=SLUG_LEN)
    #: Start from one of the ready-made layouts (``starter.PAGE_TEMPLATES``).
    template: str | None = Field(default=None, max_length=40)
    #: Or from a copy of another page.
    copy_of: UUID | None = None

    @field_validator("slug")
    @classmethod
    def _slug(cls, value):
        return clean_slug(value)


class PageUpdate(_In):
    """Settings of a page. Its blocks go through ``PageContent``."""

    title: str | None = Field(default=None, min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, min_length=1, max_length=SLUG_LEN)
    is_home: bool | None = None
    seo_title: str | None = Field(default=None, max_length=SEO_TITLE_LEN)
    seo_description: str | None = Field(default=None, max_length=SEO_DESCRIPTION_LEN)
    share_media_id: UUID | None = None
    no_index: bool | None = None

    @field_validator("slug")
    @classmethod
    def _slug(cls, value):
        return clean_slug(value)


class PageContent(BaseModel):
    """The whole draft of a page, as the editor holds it."""

    content: list[Block] = Field(max_length=MAX_BLOCKS)
    #: ``updated_at`` of the page when the editor loaded it. When someone
    #: else has saved since, the save is refused so nobody's work is lost.
    base_updated_at: dt.datetime | None = None

    @model_validator(mode="after")
    def _ids(self):
        check_unique_ids(self.content)
        return self


class PageListItem(BaseModel):
    id: UUID
    title: str
    slug: str
    path: str
    is_home: bool
    status: PageStatus
    has_unpublished_changes: bool
    block_count: int
    published_at: dt.datetime | None
    updated_at: dt.datetime
    updated_by: Ref | None


class PageOut(PageListItem):
    draft_content: list[dict]
    #: Files and forms the draft points at, by id.
    media: dict[str, MediaFile]
    seo_title: str | None
    seo_description: str | None
    share_image: MediaFile | None
    no_index: bool
    published_by: Ref | None
    version_count: int
    #: The page's public address, when the site has one.
    public_url: str | None


class PageVersionItem(BaseModel):
    id: UUID
    number: int
    title: str
    block_count: int
    published_by: Ref | None
    created_at: dt.datetime


class PageVersionOut(PageVersionItem):
    content: list[dict]
    media: dict[str, MediaFile]


class Reason(_In):
    reason: str = Field(min_length=1, max_length=500)


class PageTemplate(BaseModel):
    key: str
    name: str
    description: str


# ── Navigation ────────────────────────────────────────────────────────────────


class NavItemIn(_In):
    label: str = Field(min_length=1, max_length=60)
    page_id: UUID | None = None
    url: str | None = Field(default=None, max_length=URL_LEN)
    open_in_new_tab: bool = False
    children: list["NavItemIn"] = Field(default_factory=list, max_length=12)

    @field_validator("url")
    @classmethod
    def _url(cls, value):
        return check_href(value, label="Address")

    @model_validator(mode="after")
    def _one_target(self):
        if (self.page_id is None) == (self.url is None):
            raise FieldValueError("url", "Choose a page or type an address, not both.")
        return self


class NavSave(BaseModel):
    """A whole menu, saved in one go (its order is the list's order)."""

    items: list[NavItemIn] = Field(max_length=MAX_NAV_ITEMS)

    @model_validator(mode="after")
    def _one_level(self):
        for item in self.items:
            for child in item.children:
                if child.children:
                    raise FieldValueError("items", "A menu can only go one level deep.")
        return self


class NavItemOut(BaseModel):
    id: UUID
    label: str
    page_id: UUID | None
    page_title: str | None
    #: False when the page it points at is not public: visitors don't see it.
    page_is_public: bool
    url: str | None
    href: str
    open_in_new_tab: bool
    children: list["NavItemOut"] = Field(default_factory=list)


class NavOut(BaseModel):
    header: list[NavItemOut]
    footer: list[NavItemOut]


# ── Redirects ─────────────────────────────────────────────────────────────────


def clean_path(value: str | None, *, label: str = "Address") -> str | None:
    value = clean_text(value)
    if value is None:
        return None
    if not value.startswith("/") or value.startswith("//") or " " in value:
        raise ValueError(f"{label} must start with / and have no spaces.")
    value = value.split("?")[0].split("#")[0].lower()
    return value.rstrip("/") or "/"


class RedirectIn(_In):
    from_path: str = Field(min_length=1, max_length=PATH_LEN)
    to_path: str = Field(min_length=1, max_length=URL_LEN)

    @field_validator("from_path")
    @classmethod
    def _from(cls, value):
        return clean_path(value, label="Old address")

    @field_validator("to_path")
    @classmethod
    def _to(cls, value):
        if re.match(r"^https?://\S+$", value or ""):
            return value
        return clean_path(value, label="New address")

    @model_validator(mode="after")
    def _differs(self):
        if self.from_path == self.to_path:
            raise FieldValueError(
                "to_path", "New address must differ from the old address."
            )
        return self


class RedirectOut(BaseModel):
    id: UUID
    from_path: str
    to_path: str
    is_automatic: bool
    created_at: dt.datetime


# ── Posts ─────────────────────────────────────────────────────────────────────


class PostIn(_In):
    title: str = Field(min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, max_length=SLUG_LEN)
    kind: PostKind = PostKind.news
    excerpt: str | None = Field(default=None, max_length=400)
    body: str = ""
    cover_media_id: UUID | None = None
    is_pinned: bool = False
    seo_description: str | None = Field(default=None, max_length=SEO_DESCRIPTION_LEN)

    @field_validator("slug")
    @classmethod
    def _slug(cls, value):
        return clean_slug(value)


class PostUpdate(_In):
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, min_length=1, max_length=SLUG_LEN)
    kind: PostKind | None = None
    excerpt: str | None = Field(default=None, max_length=400)
    body: str | None = None
    cover_media_id: UUID | None = None
    is_pinned: bool | None = None
    seo_description: str | None = Field(default=None, max_length=SEO_DESCRIPTION_LEN)

    @field_validator("slug")
    @classmethod
    def _slug(cls, value):
        return clean_slug(value)


class PostPublish(_In):
    """Publish now (no time), or at ``publish_at`` (a time still to come)."""

    publish_at: dt.datetime | None = None

    @field_validator("publish_at")
    @classmethod
    def _aware(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Publish time must include a time zone.")
        return value


class PostListItem(BaseModel):
    id: UUID
    title: str
    slug: str
    path: str
    kind: PostKind
    excerpt: str | None
    is_pinned: bool
    status: PostStatus
    publish_at: dt.datetime | None
    published_at: dt.datetime | None
    author: Ref | None
    cover: MediaFile | None
    updated_at: dt.datetime


class PostOut(PostListItem):
    body: str
    seo_description: str | None
    public_url: str | None


# ── Events ────────────────────────────────────────────────────────────────────


class _EventFields(_In):
    @field_validator("start_time", "end_time", check_fields=False)
    @classmethod
    def _time(cls, value):
        if value is not None and not _TIME.match(value):
            raise ValueError("Time must be like 09:30.")
        return value

    @field_validator("slug", check_fields=False)
    @classmethod
    def _slug(cls, value):
        return clean_slug(value)


class EventIn(_EventFields):
    title: str = Field(min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, max_length=SLUG_LEN)
    is_all_day: bool = True
    start_date: dt.date
    end_date: dt.date | None = None
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=400)
    description: str = ""
    cover_media_id: UUID | None = None
    is_published: bool = False

    @model_validator(mode="after")
    def _times(self):
        check_event_times(
            self.is_all_day, self.start_date, self.end_date,
            self.start_time, self.end_time,
        )  # fmt: skip
        if self.is_all_day:
            self.start_time = self.end_time = None
        return self


class EventUpdate(_EventFields):
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_LEN)
    slug: str | None = Field(default=None, min_length=1, max_length=SLUG_LEN)
    is_all_day: bool | None = None
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=400)
    description: str | None = None
    cover_media_id: UUID | None = None
    is_published: bool | None = None


def check_event_times(is_all_day, start_date, end_date, start_time, end_time) -> None:
    """The date and time rules of an event, on the merged values."""
    check_date_order(
        start_date, end_date, start_label="Start date", end_label="End date",
        end_field="end_date",
    )  # fmt: skip
    if is_all_day:
        return
    if start_time is None:
        raise FieldValueError("start_time", "Start time is required.")
    same_day = end_date is None or end_date == start_date
    if end_time is not None and same_day and end_time <= start_time:
        raise FieldValueError("end_time", "End time must be after Start time.")


class EventListItem(BaseModel):
    id: UUID
    title: str
    slug: str
    path: str
    is_all_day: bool
    start_date: dt.date
    end_date: dt.date | None
    start_time: str | None
    end_time: str | None
    location: str | None
    summary: str | None
    is_published: bool
    is_past: bool
    cover: MediaFile | None
    updated_at: dt.datetime


class EventOut(EventListItem):
    description: str
    public_url: str | None


# ── Forms ─────────────────────────────────────────────────────────────────────


class FormField(_In):
    #: What the answer is stored under; made from the label when blank.
    key: str | None = Field(default=None, max_length=40)
    label: str = Field(min_length=1, max_length=120)
    type: Literal[
        "text", "long_text", "email", "phone", "number", "date", "choice",
        "checkbox", "consent",
    ]  # fmt: skip
    required: bool = False
    help_text: str | None = Field(default=None, max_length=200)
    placeholder: str | None = Field(default=None, max_length=100)
    #: The answers offered by a ``choice`` field.
    options: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("key")
    @classmethod
    def _key(cls, value):
        if value is not None and not _FIELD_KEY.match(value):
            raise ValueError(
                "Key can only have lowercase letters, digits and underscores."
            )
        return value

    @field_validator("options")
    @classmethod
    def _options(cls, value):
        cleaned: list[str] = []
        for option in value:
            option = _clean(option)
            if option is None:
                continue
            if len(option) > 100:
                raise ValueError("Each option must be 100 characters or fewer.")
            if option.lower() in {o.lower() for o in cleaned}:
                raise ValueError(f"Option '{option}' is listed twice.")
            cleaned.append(option)
        return cleaned

    @model_validator(mode="after")
    def _shape(self):
        if self.type == "choice" and len(self.options) < 2:
            raise FieldValueError("options", "A choice needs at least two options.")
        if self.type != "choice":
            self.options = []
        if self.type == "consent":
            # A consent box that need not be ticked is not consent.
            self.required = True
        return self


def _check_fields(fields: list[FormField]) -> list[FormField]:
    if not fields:
        # A form with nothing to fill in can never be sent.
        raise FieldValueError("fields", "Add at least one question.")
    # Keys the saved questions already hold are theirs: a new question with
    # the same label, wherever it sits in the list, takes the next free one.
    given: set[str] = set()
    for field in fields:
        if field.key is not None:
            if field.key in given:
                raise FieldValueError(
                    "fields", f"Two questions have the key '{field.key}'."
                )
            given.add(field.key)
    keys: set[str] = set(given)
    for field in fields:
        if field.key is None:
            base = re.sub(r"[^a-z0-9]+", "_", field.label.lower()).strip("_")[:36]
            if not base or not base[0].isalpha():
                base = f"field_{base}".strip("_")[:36]
            key, n = base, 2
            while key in keys:
                key, n = f"{base}_{n}", n + 1
            field.key = key
            keys.add(key)
    return fields


def _check_emails(value: list[str]) -> list[str]:
    cleaned: list[str] = []
    for email in value:
        email = (email or "").strip().lower()
        if not email:
            continue
        if len(email) > 254 or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError(f"'{email}' is not an email address.")
        if email not in cleaned:
            cleaned.append(email)
    return cleaned


class FormIn(_In):
    name: str = Field(min_length=1, max_length=NAME_LEN)
    fields: list[FormField] = Field(default_factory=list, max_length=MAX_FORM_FIELDS)
    submit_label: str = Field(default="Send", min_length=1, max_length=40)
    success_message: str = Field(
        default="Thank you. We have received your message.",
        min_length=1,
        max_length=500,
    )
    notify_emails: list[str] = Field(default_factory=list, max_length=10)
    is_active: bool = True

    @field_validator("fields")
    @classmethod
    def _fields(cls, value):
        return _check_fields(value)

    @field_validator("notify_emails")
    @classmethod
    def _emails(cls, value):
        return _check_emails(value)


class FormUpdate(_In):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_LEN)
    fields: list[FormField] | None = Field(default=None, max_length=MAX_FORM_FIELDS)
    submit_label: str | None = Field(default=None, min_length=1, max_length=40)
    success_message: str | None = Field(default=None, min_length=1, max_length=500)
    notify_emails: list[str] | None = Field(default=None, max_length=10)
    is_active: bool | None = None

    @field_validator("fields")
    @classmethod
    def _fields(cls, value):
        return _check_fields(value) if value is not None else None

    @field_validator("notify_emails")
    @classmethod
    def _emails(cls, value):
        return _check_emails(value) if value is not None else None


class FormListItem(BaseModel):
    id: UUID
    name: str
    is_active: bool
    field_count: int
    submission_count: int
    new_count: int
    #: Pages whose draft or public copy shows this form.
    used_on: list[str]
    updated_at: dt.datetime


class FormOut(FormListItem):
    fields: list[FormField]
    submit_label: str
    success_message: str
    notify_emails: list[str]


class Answer(BaseModel):
    key: str
    label: str
    type: str
    value: str | bool | None


class SubmissionListItem(BaseModel):
    id: UUID
    form: Ref
    submitter_name: str | None
    submitter_email: str | None
    #: The first words of what they wrote.
    preview: str
    status: SubmissionStatus
    spam_reason: str | None
    created_at: dt.datetime


class SubmissionOut(SubmissionListItem):
    answers: list[Answer]
    notes: str | None
    page_path: str | None
    handled_by: Ref | None
    updated_at: dt.datetime


class SubmissionUpdate(_In):
    status: SubmissionStatus | None = None
    notes: str | None = Field(default=None, max_length=4000)


class BulkStatus(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)
    status: SubmissionStatus


class BulkStatusResult(BaseModel):
    updated: int


# ── Dashboard ─────────────────────────────────────────────────────────────────


class ViewsDay(BaseModel):
    day: dt.date
    views: int


class TopPage(BaseModel):
    path: str
    title: str | None
    views: int


class Dashboard(BaseModel):
    exists: bool
    is_published: bool
    maintenance_mode: bool
    primary_url: str | None
    pages: int
    published_pages: int
    unpublished_changes: int
    posts: int
    scheduled_posts: int
    upcoming_events: int
    new_submissions: int
    #: The last 30 days, oldest first, a zero for a day with no visits.
    views: list[ViewsDay]
    views_30_days: int
    views_previous_30_days: int
    top_pages: list[TopPage]
    recent_submissions: list[SubmissionListItem]
    #: What still stands between this site and being ready (plain sentences).
    to_do: list[str]


# ── Public ────────────────────────────────────────────────────────────────────


class PublicNavItem(BaseModel):
    label: str
    href: str
    open_in_new_tab: bool = False
    children: list["PublicNavItem"] = Field(default_factory=list)


class PublicSite(BaseModel):
    """What every page of the public site needs: its name, look and menus."""

    name: str
    tagline: str | None
    #: The address the site is known by; a request on another hostname is
    #: redirected to it.
    primary_host: str | None
    theme: Theme
    #: Colours worked out from the theme, so every page prints them alike.
    on_primary: str
    on_accent: str
    logo: MediaFile | None
    logo_url: str | None
    favicon_url: str | None
    contact: Contact
    social: dict[str, str]
    footer_text: str | None
    seo_title: str | None
    seo_description: str | None
    share_image_url: str | None
    verification_tag: str | None
    announcement_text: str | None
    announcement_link: str | None
    maintenance: bool
    maintenance_message: str | None
    header_nav: list[PublicNavItem]
    footer_nav: list[PublicNavItem]
    #: Whether there is anything to list at /news and /events.
    has_news: bool
    has_events: bool
    time_zone: str
    #: Key for the visitor check on forms, when the deployment has one.
    turnstile_site_key: str | None


class PublicPostCard(BaseModel):
    title: str
    path: str
    kind: PostKind
    excerpt: str | None
    is_pinned: bool
    published_at: dt.datetime
    cover: MediaFile | None


class PublicPost(PublicPostCard):
    body: str
    seo_description: str | None
    author: str | None


class PublicEventCard(BaseModel):
    title: str
    path: str
    is_all_day: bool
    start_date: dt.date
    end_date: dt.date | None
    start_time: str | None
    end_time: str | None
    location: str | None
    summary: str | None
    cover: MediaFile | None


class PublicEvent(PublicEventCard):
    description: str


class PublicForm(BaseModel):
    id: UUID
    fields: list[FormField]
    submit_label: str
    #: Sent back with the answers: proves the form was really opened, and
    #: when (``spam.issue_token``).
    token: str


class PublicPage(BaseModel):
    title: str
    path: str
    is_home: bool
    content: list[dict]
    media: dict[str, MediaFile]
    #: The live content the page's blocks ask for, by block id: forms,
    #: latest news, upcoming events, and what other apps supply.
    forms: dict[str, PublicForm]
    news: dict[str, list[PublicPostCard]]
    events: dict[str, list[PublicEventCard]]
    sources: dict[str, dict]
    seo_title: str | None
    seo_description: str | None
    share_image_url: str | None
    no_index: bool
    updated_at: dt.datetime


class PublicResolve(BaseModel):
    """What is at a path of the site."""

    kind: Literal["page", "redirect", "not_found"]
    page: PublicPage | None = None
    #: Where to send the visitor (a path or a full address).
    location: str | None = None


class PublicPostPage(BaseModel):
    items: list[PublicPostCard]
    total: int
    page: int
    pages: int


class PublicEventList(BaseModel):
    upcoming: list[PublicEventCard]
    past: list[PublicEventCard]


class PublicSubmit(BaseModel):
    """A visitor's answers. Deliberately loose: unknown keys are dropped and
    the service checks each answer against the form's own questions."""

    answers: dict[str, str | bool | None] = Field(default_factory=dict)
    token: str = Field(min_length=1, max_length=400)
    #: The trap field: people never see it, programs fill it in.
    website: str | None = Field(default=None, max_length=500)
    turnstile_token: str | None = Field(default=None, max_length=4000)
    page_path: str | None = Field(default=None, max_length=PATH_LEN)

    @field_validator("answers")
    @classmethod
    def _bounded(cls, value):
        if len(value) > MAX_FORM_FIELDS * 2:
            raise ValueError("Too many answers.")
        return value


class PublicSubmitResult(BaseModel):
    message: str


class SitemapEntry(BaseModel):
    path: str
    updated_at: dt.datetime


class PublicSitemap(BaseModel):
    primary_host: str | None
    entries: list[SitemapEntry]


class PublicView(BaseModel):
    path: str = Field(min_length=1, max_length=PATH_LEN)


NavItemIn.model_rebuild()
NavItemOut.model_rebuild()
PublicNavItem.model_rebuild()
