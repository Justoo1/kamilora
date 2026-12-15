"""Website — ORM models (tables ``web_*``).

A page's content is one JSONB list of blocks, kept twice: the draft an
editor is working on and the copy the public sees. A page is saved whole
(the editor sends the full list), every block is validated against its own
schema before it is stored (``blocks.py``), and publishing copies draft to
published and keeps a numbered snapshot, so an earlier version can be
looked at and brought back. Rows per block would buy nothing: a block is
never read or changed by itself.

``web_domains`` is the one table here that is looked up without a company:
the public site asks "whose is this hostname?", so a hostname is unique
across the deployment, not per company.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import BaseModel

# Column lengths, shared with the schemas (CB-10).
NAME_LEN = 120
TITLE_LEN = 200
SLUG_LEN = 120
PATH_LEN = 300
URL_LEN = 500
HOST_LEN = 253
SEO_TITLE_LEN = 70
SEO_DESCRIPTION_LEN = 200
ALT_LEN = 300


class PageStatus(str, enum.Enum):
    draft = "draft"  # never published, or taken off the site
    published = "published"


class PostKind(str, enum.Enum):
    news = "news"
    announcement = "announcement"


class PostStatus(str, enum.Enum):
    draft = "draft"
    scheduled = "scheduled"
    published = "published"


class MediaKind(str, enum.Enum):
    image = "image"
    document = "document"


class DomainKind(str, enum.Enum):
    subdomain = "subdomain"  # a label under the deployment's SITE_BASE_DOMAIN
    custom = "custom"  # the company's own domain


class NavLocation(str, enum.Enum):
    header = "header"
    footer = "footer"


class SubmissionStatus(str, enum.Enum):
    new = "new"
    read = "read"
    replied = "replied"
    spam = "spam"
    archived = "archived"


def _enum(py_enum, name):
    return Enum(py_enum, name=name, native_enum=True)


class WebSite(BaseModel):
    """The company's site: one row per company."""

    __tablename__ = "web_sites"
    __chatter_model__ = "web_sites"

    name = Column(String(NAME_LEN), nullable=False)
    tagline = Column(String(200), nullable=True)
    #: Nothing is public until the site is switched on, whatever the pages say.
    is_published = Column(Boolean, nullable=False, server_default="false")
    published_at = Column(DateTime(timezone=True), nullable=True)
    #: Colours, font pair, button and header style (``schemas.Theme``).
    theme = Column(JSONB, nullable=False, server_default="{}")
    #: Blank = the company's own logo / favicon.
    logo_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    favicon_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    #: Address, phone, email, opening hours (``schemas.Contact``). A blank
    #: field falls back to the company's.
    contact = Column(JSONB, nullable=False, server_default="{}")
    #: {"facebook": url, ...} (``schemas.SOCIAL_NETWORKS``).
    social = Column(JSONB, nullable=False, server_default="{}")
    footer_text = Column(String(500), nullable=True)
    seo_title = Column(String(SEO_TITLE_LEN), nullable=True)
    seo_description = Column(String(SEO_DESCRIPTION_LEN), nullable=True)
    share_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    #: The content of a search console's "site verification" meta tag.
    verification_tag = Column(String(200), nullable=True)
    announcement_active = Column(Boolean, nullable=False, server_default="false")
    announcement_text = Column(String(300), nullable=True)
    announcement_link = Column(String(URL_LEN), nullable=True)
    maintenance_mode = Column(Boolean, nullable=False, server_default="false")
    maintenance_message = Column(String(500), nullable=True)
    #: Days a visitor's submission is kept; NULL = until someone deletes it.
    submission_retention_days = Column(Integer, nullable=True)
    #: What ``/website/public/ping`` answers on this company's hostnames, so
    #: "Check" can tell a hostname really reaches this site.
    ping_token = Column(String(64), nullable=False)

    logo_media = relationship("WebMedia", foreign_keys=[logo_media_id])
    favicon_media = relationship("WebMedia", foreign_keys=[favicon_media_id])
    share_media = relationship("WebMedia", foreign_keys=[share_media_id])

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_web_sites_company"),
        CheckConstraint(
            "submission_retention_days IS NULL OR "
            "(submission_retention_days >= 1 AND submission_retention_days <= 3650)",
            name="ck_web_sites_retention",
        ),
    )


class WebDomain(BaseModel):
    """A hostname the site answers on."""

    __tablename__ = "web_domains"

    #: Lowercase, no port, no trailing dot.
    hostname = Column(String(HOST_LEN), nullable=False)
    kind = Column(_enum(DomainKind, "web_domain_kind"), nullable=False)
    #: The address the site is known by; the others redirect to it.
    is_primary = Column(Boolean, nullable=False, server_default="false")
    #: When "Check" last found this site answering on the hostname.
    verified_at = Column(DateTime(timezone=True), nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    last_check_error = Column(String(300), nullable=True)

    __table_args__ = (
        # Across the deployment, not per company: the public lookup has only
        # the hostname to go on.
        UniqueConstraint("hostname", name="uq_web_domains_hostname"),
        Index(
            "uq_web_domains_primary",
            "company_id",
            unique=True,
            postgresql_where=text("is_primary"),
            sqlite_where=text("is_primary"),
        ),
    )


class WebMedia(BaseModel):
    """An image or a document in the site's library."""

    __tablename__ = "web_media"

    kind = Column(_enum(MediaKind, "web_media_kind"), nullable=False)
    storage_backend = Column(String(10), nullable=False)
    storage_key = Column(String(500), nullable=False)
    #: Smaller copies of an image: {"1600": key, "800": key, "400": key}.
    #: A width the original is narrower than is left out.
    renditions = Column(JSONB, nullable=False, server_default="{}")
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    #: What the picture shows, for people who can't see it.
    alt_text = Column(String(ALT_LEN), nullable=True)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    uploaded_by = relationship("User", lazy="joined")

    __table_args__ = (Index("ix_web_media_company_kind", "company_id", "kind"),)


class WebPage(Chattered, BaseModel):
    """A page of the site."""

    __tablename__ = "web_pages"
    __chatter_model__ = "web_pages"

    title = Column(String(TITLE_LEN), nullable=False)
    #: One path segment, lowercase: the page is at ``/<slug>``. The home
    #: page keeps a slug too (it is what the page is at if it stops being
    #: home) but is served at ``/``.
    slug = Column(String(SLUG_LEN), nullable=False)
    is_home = Column(Boolean, nullable=False, server_default="false")
    status = Column(
        _enum(PageStatus, "web_page_status"),
        nullable=False,
        server_default=PageStatus.draft.value,
    )
    #: What the editor is working on: a list of blocks (``blocks.py``).
    draft_content = Column(JSONB, nullable=False, server_default="[]")
    #: What the public sees; NULL until first published.
    published_content = Column(JSONB, nullable=True)
    #: The draft differs from what is public.
    has_unpublished_changes = Column(Boolean, nullable=False, server_default="true")
    published_at = Column(DateTime(timezone=True), nullable=True)
    published_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    seo_title = Column(String(SEO_TITLE_LEN), nullable=True)
    seo_description = Column(String(SEO_DESCRIPTION_LEN), nullable=True)
    share_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    #: Ask search engines to leave the page out.
    no_index = Column(Boolean, nullable=False, server_default="false")

    published_by = relationship("User", foreign_keys=[published_by_id])
    updated_by = relationship("User", foreign_keys=[updated_by_id])
    share_media = relationship("WebMedia", foreign_keys=[share_media_id])
    versions = relationship(
        "WebPageVersion",
        back_populates="page",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("uq_web_pages_slug", "company_id", "slug", unique=True),
        Index(
            "uq_web_pages_home",
            "company_id",
            unique=True,
            postgresql_where=text("is_home"),
            sqlite_where=text("is_home"),
        ),
    )


register_chatter_model(WebPage, app_name="website", title_field="title", label="Page")
register_chatter_model(WebSite, app_name="website", title_field="name", label="Website")


class WebPageVersion(BaseModel):
    """What a page said each time it was published."""

    __tablename__ = "web_page_versions"

    page_id = Column(
        UUID(as_uuid=True),
        ForeignKey("web_pages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    number = Column(Integer, nullable=False)
    title = Column(String(TITLE_LEN), nullable=False)
    content = Column(JSONB, nullable=False)
    published_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    page = relationship("WebPage", back_populates="versions")
    published_by = relationship("User", lazy="joined")

    __table_args__ = (
        UniqueConstraint("page_id", "number", name="uq_web_page_versions_number"),
    )


class WebRedirect(BaseModel):
    """An old address that sends visitors to a new one."""

    __tablename__ = "web_redirects"

    #: A path on the site, starting with "/", lowercase, no trailing slash.
    from_path = Column(String(PATH_LEN), nullable=False)
    #: A path on the site or a full http(s) address.
    to_path = Column(String(URL_LEN), nullable=False)
    #: Added by the system when a published page or post changed address.
    is_automatic = Column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        Index("uq_web_redirects_from", "company_id", "from_path", unique=True),
    )


class WebNavItem(BaseModel):
    """An entry in the site's header or footer menu."""

    __tablename__ = "web_nav_items"

    location = Column(_enum(NavLocation, "web_nav_location"), nullable=False)
    label = Column(String(60), nullable=False)
    #: One of the two: a page of the site, or an address.
    page_id = Column(
        UUID(as_uuid=True), ForeignKey("web_pages.id", ondelete="CASCADE"), index=True
    )
    url = Column(String(URL_LEN), nullable=True)
    #: One level only: a child's parent has no parent.
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("web_nav_items.id", ondelete="CASCADE"),
        index=True,
    )
    position = Column(Integer, nullable=False, server_default="0")
    open_in_new_tab = Column(Boolean, nullable=False, server_default="false")

    page = relationship("WebPage", lazy="joined")

    __table_args__ = (
        CheckConstraint(
            "(page_id IS NOT NULL AND url IS NULL) OR "
            "(page_id IS NULL AND url IS NOT NULL)",
            name="ck_web_nav_items_target",
        ),
    )


class WebPost(Chattered, BaseModel):
    """A news item or an announcement."""

    __tablename__ = "web_posts"
    __chatter_model__ = "web_posts"

    title = Column(String(TITLE_LEN), nullable=False)
    #: The post is at ``/news/<slug>``.
    slug = Column(String(SLUG_LEN), nullable=False)
    kind = Column(
        _enum(PostKind, "web_post_kind"),
        nullable=False,
        server_default=PostKind.news.value,
    )
    excerpt = Column(String(400), nullable=True)
    #: Rich text, cleaned on save (``sanitize.clean_html``).
    body = Column(Text, nullable=False, server_default="")
    cover_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    #: Stays at the top of the list.
    is_pinned = Column(Boolean, nullable=False, server_default="false")
    status = Column(
        _enum(PostStatus, "web_post_status"),
        nullable=False,
        server_default=PostStatus.draft.value,
    )
    #: Scheduled: when it goes public.
    publish_at = Column(DateTime(timezone=True), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    seo_description = Column(String(SEO_DESCRIPTION_LEN), nullable=True)

    cover_media = relationship("WebMedia", lazy="joined")
    author = relationship("User", lazy="joined")

    __table_args__ = (
        Index("uq_web_posts_slug", "company_id", "slug", unique=True),
        Index("ix_web_posts_company_status", "company_id", "status", "published_at"),
    )


register_chatter_model(WebPost, app_name="website", title_field="title", label="Post")


class WebEvent(Chattered, BaseModel):
    """Something on the site's calendar."""

    __tablename__ = "web_events"
    __chatter_model__ = "web_events"

    title = Column(String(TITLE_LEN), nullable=False)
    #: The event is at ``/events/<slug>``.
    slug = Column(String(SLUG_LEN), nullable=False)
    #: An all-day event keeps dates only; a timed one a time on the start
    #: and, when it has an end, on the end (company time zone).
    is_all_day = Column(Boolean, nullable=False, server_default="true")
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)
    #: "HH:MM", timed events only.
    start_time = Column(String(5), nullable=True)
    end_time = Column(String(5), nullable=True)
    location = Column(String(200), nullable=True)
    summary = Column(String(400), nullable=True)
    #: Rich text, cleaned on save.
    description = Column(Text, nullable=False, server_default="")
    cover_media_id = Column(
        UUID(as_uuid=True), ForeignKey("web_media.id", ondelete="SET NULL")
    )
    is_published = Column(Boolean, nullable=False, server_default="false")

    cover_media = relationship("WebMedia", lazy="joined")

    __table_args__ = (
        Index("uq_web_events_slug", "company_id", "slug", unique=True),
        Index("ix_web_events_company_start", "company_id", "start_date"),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="ck_web_events_dates"
        ),
    )


register_chatter_model(WebEvent, app_name="website", title_field="title", label="Event")


class WebForm(Chattered, BaseModel):
    """A form visitors fill in on the site."""

    __tablename__ = "web_forms"
    __chatter_model__ = "web_forms"

    name = Column(String(NAME_LEN), nullable=False)
    #: The questions, in order (``schemas.FormField``).
    fields = Column(JSONB, nullable=False, server_default="[]")
    submit_label = Column(String(40), nullable=False, server_default="Send")
    success_message = Column(
        String(500),
        nullable=False,
        server_default="Thank you. We have received your message.",
    )
    #: Addresses told about each new submission (when the email kind is on).
    notify_emails = Column(JSONB, nullable=False, server_default="[]")
    #: A form that is switched off takes nothing and is not shown.
    is_active = Column(Boolean, nullable=False, server_default="true")

    __table_args__ = (
        Index("uq_web_forms_name", "company_id", text("lower(name)"), unique=True),
    )


register_chatter_model(WebForm, app_name="website", title_field="name", label="Form")


class WebFormSubmission(BaseModel):
    """What one visitor sent through a form."""

    __tablename__ = "web_form_submissions"

    form_id = Column(
        UUID(as_uuid=True),
        ForeignKey("web_forms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: The answers as sent, with the question each answered:
    #: [{"key": ..., "label": ..., "type": ..., "value": ...}]. Kept with the
    #: labels so a later change to the form doesn't rewrite old submissions.
    data = Column(JSONB, nullable=False)
    #: Lifted out of ``data`` for the list and its search: the first name-
    #: like text answer and the first email answer.
    submitter_name = Column(String(200), nullable=True)
    submitter_email = Column(String(254), nullable=True)
    #: Every answer as one lowercase string, for search.
    search_text = Column(Text, nullable=False, server_default="")
    status = Column(
        _enum(SubmissionStatus, "web_submission_status"),
        nullable=False,
        server_default=SubmissionStatus.new.value,
    )
    #: Why the spam checks filed it as spam (they never refuse outright).
    spam_reason = Column(String(100), nullable=True)
    #: Staff's own notes about it.
    notes = Column(Text, nullable=True)
    #: The page it was sent from.
    page_path = Column(String(PATH_LEN), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(300), nullable=True)
    handled_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    form = relationship("WebForm", lazy="joined")
    handled_by = relationship("User", lazy="joined")

    __table_args__ = (
        Index(
            "ix_web_form_submissions_company_status",
            "company_id",
            "status",
            "created_at",
        ),
    )


class WebPageView(BaseModel):
    """How many times a path was opened on a day. No visitor is recorded."""

    __tablename__ = "web_page_views"

    day = Column(Date, nullable=False)
    path = Column(String(PATH_LEN), nullable=False)
    views = Column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        UniqueConstraint("company_id", "day", "path", name="uq_web_page_views_day"),
    )


register_constraint_message(
    "uq_web_domains_hostname", "This address is already used by a website."
)
register_constraint_message(
    "uq_web_pages_slug", "Another page already has this address."
)
register_constraint_message(
    "uq_web_posts_slug", "Another post already has this address."
)
register_constraint_message(
    "uq_web_events_slug", "Another event already has this address."
)
register_constraint_message(
    "uq_web_forms_name", "A form with this name already exists."
)
register_constraint_message(
    "uq_web_redirects_from", "A redirect from this address already exists."
)
