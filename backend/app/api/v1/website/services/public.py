"""What the public site reads. No sign-in: everything here is found from
a hostname and shows published content only.

The rules, in one place:

* A hostname that is no site's, or a site that is switched off, is "not
  found" for every route but the ping.
* A site in maintenance mode still answers ``site`` (its name and look, so
  the holding page is its own), and nothing else.
* A page is public when it is published; a post when published; an event
  when published. A hidden block is left out of what is sent.
"""

import math
import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette import status

from api.v1.tenants.accounts import school_shut
from core.config import config

from .. import sources, spam
from ..blocks import media_ids_in
from ..models import (
    NavLocation,
    PageStatus,
    PostKind,
    PostStatus,
    WebDomain,
    WebEvent,
    WebForm,
    WebPage,
    WebPost,
    WebSite,
)
from ..schemas import (
    PublicEvent,
    PublicEventCard,
    PublicEventList,
    PublicNavItem,
    PublicPage,
    PublicPost,
    PublicPostCard,
    PublicPostPage,
    PublicResolve,
    PublicSite,
    PublicSitemap,
    SitemapEntry,
    readable_on,
)
from . import events as event_services
from . import forms as form_services
from . import pages as page_services
from . import posts as post_services
from . import redirects
from . import site as site_services
from .common import (
    company_of,
    media_file_or_none,
    media_map,
    primary_domain,
    user_name,
)

POSTS_PER_PAGE = 12
_HOST = re.compile(r"^[a-z0-9.-]{1,253}$")


def not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")


# ── Whose site is this ────────────────────────────────────────────────────────


def clean_host(raw: str | None) -> str | None:
    """ "WWW.Example.org:443" → "www.example.org"."""
    host = (raw or "").strip().lower().rstrip(".")
    if host.startswith("["):  # an IPv6 literal is never a site's hostname
        return None
    host = host.split(":")[0]
    return host if host and _HOST.match(host) else None


def find_domain(db: Session, host: str | None) -> WebDomain | None:
    host = clean_host(host)
    if host is None:
        return None
    return db.query(WebDomain).filter(WebDomain.hostname == host).first()


def site_for_host(
    db: Session, host: str | None, *, allow_maintenance: bool = False
) -> WebSite:
    """The switched-on site that answers on ``host``, or 404."""
    domain = find_domain(db, host)
    if domain is None or school_shut(db, domain.company_id):
        raise not_found()
    site = db.query(WebSite).filter(WebSite.company_id == domain.company_id).first()
    if site is None or not site.is_published:
        raise not_found()
    if site.maintenance_mode and not allow_maintenance:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The site is being worked on."
        )
    return site


def ping(db: Session, host: str | None) -> dict:
    """Who answers on this hostname: the site's own token, published or
    not, so an address can be checked before the site is switched on."""
    domain = find_domain(db, host)
    if domain is None:
        raise not_found()
    site = db.query(WebSite).filter(WebSite.company_id == domain.company_id).first()
    if site is None:
        raise not_found()
    return {"token": site.ping_token}


# ── The site ──────────────────────────────────────────────────────────────────


def _public_nav(
    db: Session, company_id: UUID, location: NavLocation
) -> list[PublicNavItem]:
    def convert(item) -> PublicNavItem | None:
        # An entry for a page that is not public is left out, with its
        # children: a menu must never lead to "not found".
        if item.page_id is not None and not item.page_is_public:
            return None
        return PublicNavItem(
            label=item.label,
            href=item.href,
            open_in_new_tab=item.open_in_new_tab,
            children=[c for c in map(convert, item.children) if c is not None],
        )

    tree = site_services.nav_tree(db, company_id, location)
    return [item for item in map(convert, tree) if item is not None]


def _has_posts(db: Session, company_id: UUID) -> bool:
    return (
        db.query(WebPost.id)
        .filter(
            WebPost.company_id == company_id, WebPost.status == PostStatus.published
        )
        .first()
        is not None
    )


def _has_events(db: Session, company_id: UUID) -> bool:
    return (
        db.query(WebEvent.id)
        .filter(WebEvent.company_id == company_id, WebEvent.is_published.is_(True))
        .first()
        is not None
    )


def public_site(db: Session, site: WebSite, *, preview: bool = False) -> PublicSite:
    """``preview`` is the editor's own look at it: menus and all, whatever
    the maintenance switch says."""
    company = company_of(db, site.company_id)
    theme = site_services.theme_of(site)
    domain = primary_domain(db, site.company_id)
    logo = media_file_or_none(site.logo_media)
    favicon = media_file_or_none(site.favicon_media)
    share = media_file_or_none(site.share_media)
    maintenance = site.maintenance_mode and not preview
    return PublicSite(
        name=site.name,
        tagline=site.tagline,
        primary_host=domain.hostname if domain else None,
        theme=theme,
        on_primary=readable_on(theme.primary),
        on_accent=readable_on(theme.accent),
        logo=logo,
        logo_url=(logo.sizes.get("400") or logo.url) if logo else company.logo,
        favicon_url=(
            (favicon.sizes.get("400") or favicon.url) if favicon else company.favicon
        ),
        contact=site_services.effective_contact(site, company),
        social=dict(site.social or {}),
        footer_text=site.footer_text,
        seo_title=site.seo_title,
        seo_description=site.seo_description,
        share_image_url=share.url if share else None,
        verification_tag=site.verification_tag,
        announcement_text=(
            site.announcement_text
            if site.announcement_active and not maintenance
            else None
        ),
        announcement_link=site.announcement_link if site.announcement_active else None,
        maintenance=maintenance,
        maintenance_message=site.maintenance_message if maintenance else None,
        header_nav=(
            [] if maintenance else _public_nav(db, site.company_id, NavLocation.header)
        ),
        footer_nav=(
            [] if maintenance else _public_nav(db, site.company_id, NavLocation.footer)
        ),
        has_news=_has_posts(db, site.company_id),
        has_events=_has_events(db, site.company_id),
        time_zone=company.timezone or "UTC",
        turnstile_site_key=(
            config.TURNSTILE_SITE_KEY if spam.turnstile_enabled() else None
        ),
    )


# ── Posts and events ──────────────────────────────────────────────────────────


def _published_posts(db: Session, company_id: UUID, kind: str | None = None):
    query = db.query(WebPost).filter(
        WebPost.company_id == company_id, WebPost.status == PostStatus.published
    )
    if kind in {PostKind.news.value, PostKind.announcement.value}:
        query = query.filter(WebPost.kind == PostKind(kind))
    return query.order_by(
        WebPost.is_pinned.desc(), WebPost.published_at.desc(), WebPost.id
    )


def post_card(post: WebPost) -> PublicPostCard:
    return PublicPostCard(
        title=post.title,
        path=post_services.post_path(post),
        kind=post.kind,
        excerpt=post.excerpt,
        is_pinned=post.is_pinned,
        published_at=post.published_at,
        cover=media_file_or_none(post.cover_media),
    )


def latest_posts(
    db: Session, company_id: UUID, *, kind: str | None, count: int
) -> list[PublicPostCard]:
    return [
        post_card(post) for post in _published_posts(db, company_id, kind).limit(count)
    ]


def posts_page(
    db: Session, company_id: UUID, *, kind: str | None, page: int
) -> PublicPostPage:
    query = _published_posts(db, company_id, kind)
    total = query.order_by(None).count()
    pages = max(1, math.ceil(total / POSTS_PER_PAGE))
    page = min(max(page, 1), pages)
    rows = query.offset((page - 1) * POSTS_PER_PAGE).limit(POSTS_PER_PAGE).all()
    return PublicPostPage(
        items=[post_card(post) for post in rows], total=total, page=page, pages=pages
    )


def get_post(db: Session, company_id: UUID, slug: str) -> PublicPost:
    post = (
        db.query(WebPost)
        .filter(
            WebPost.company_id == company_id,
            WebPost.slug == slug.lower(),
            WebPost.status == PostStatus.published,
        )
        .first()
    )
    if post is None:
        raise not_found()
    return PublicPost(
        **post_card(post).model_dump(),
        body=post.body or "",
        seo_description=post.seo_description,
        author=user_name(post.author),
    )


def event_card(event: WebEvent) -> PublicEventCard:
    return PublicEventCard(
        title=event.title,
        path=event_services.event_path(event),
        is_all_day=event.is_all_day,
        start_date=event.start_date,
        end_date=event.end_date,
        start_time=event.start_time,
        end_time=event.end_time,
        location=event.location,
        summary=event.summary,
        cover=media_file_or_none(event.cover_media),
    )


def _published_events(db: Session, company_id: UUID):
    return db.query(WebEvent).filter(
        WebEvent.company_id == company_id, WebEvent.is_published.is_(True)
    )


def upcoming_events(
    db: Session, company_id: UUID, *, count: int
) -> list[PublicEventCard]:
    from core.validators import company_today

    today = company_today(db, company_id)
    rows = (
        _published_events(db, company_id)
        .filter(event_services.ends_on_or_after(today))
        .order_by(WebEvent.start_date, WebEvent.start_time.nulls_first(), WebEvent.id)
        .limit(count)
        .all()
    )
    return [event_card(event) for event in rows]


def events_list(db: Session, company_id: UUID) -> PublicEventList:
    from core.validators import company_today

    today = company_today(db, company_id)
    past = (
        _published_events(db, company_id)
        .filter(~event_services.ends_on_or_after(today))
        .order_by(WebEvent.start_date.desc(), WebEvent.id)
        .limit(12)
        .all()
    )
    return PublicEventList(
        upcoming=upcoming_events(db, company_id, count=100),
        past=[event_card(event) for event in past],
    )


def get_event(db: Session, company_id: UUID, slug: str) -> PublicEvent:
    event = (
        _published_events(db, company_id).filter(WebEvent.slug == slug.lower()).first()
    )
    if event is None:
        raise not_found()
    return PublicEvent(
        **event_card(event).model_dump(), description=event.description or ""
    )


# ── Pages ─────────────────────────────────────────────────────────────────────


def live_content(db: Session, company_id: UUID, content: list[dict]) -> dict:
    """What a page's blocks need beyond their own fields, by block id."""
    forms: dict[str, object] = {}
    news: dict[str, list] = {}
    events: dict[str, list] = {}
    source_data: dict[str, dict] = {}
    form_rows: dict[str, WebForm] = {}
    wanted_forms = {b.get("form_id") for b in content if b.get("type") == "form"}
    wanted_forms.discard(None)
    if wanted_forms:
        from sqlalchemy import String, cast

        form_rows = {
            str(row.id): row
            for row in db.query(WebForm).filter(
                WebForm.company_id == company_id,
                WebForm.is_active.is_(True),
                cast(WebForm.id, String).in_(wanted_forms),
            )
        }
    for block in content:
        kind, block_id = block.get("type"), block.get("id")
        if kind == "form" and block.get("form_id") in form_rows:
            forms[block_id] = form_services.public_form(form_rows[block["form_id"]])
        elif kind == "news":
            wanted = None if block.get("kind") == "all" else block.get("kind")
            news[block_id] = latest_posts(
                db, company_id, kind=wanted, count=block.get("count", 3)
            )
        elif kind == "events":
            events[block_id] = upcoming_events(
                db, company_id, count=block.get("count", 4)
            )
        elif kind == "source":
            data = sources.fetch_source(db, company_id, block.get("source", ""))
            if data is not None:
                source_data[block_id] = data
    return {"forms": forms, "news": news, "events": events, "sources": source_data}


def build_page(
    db: Session, page: WebPage, content: list[dict], *, include_hidden: bool = False
) -> PublicPage:
    shown = [
        block
        for block in content
        if include_hidden or not (block.get("section") or {}).get("hidden")
    ]
    share = media_file_or_none(page.share_media)
    return PublicPage(
        title=page.title,
        path=page_services.page_path(page),
        is_home=page.is_home,
        content=shown,
        media=media_map(db, page.company_id, media_ids_in(shown)),
        **live_content(db, page.company_id, shown),
        seo_title=page.seo_title,
        seo_description=page.seo_description,
        share_image_url=share.url if share else None,
        no_index=page.no_index,
        updated_at=page.published_at or page.updated_at,
    )


def clean_request_path(raw: str | None) -> str:
    path = (raw or "/").split("?")[0].split("#")[0].strip().lower()
    if not path.startswith("/"):
        path = "/" + path
    path = re.sub(r"/{2,}", "/", path)
    return path.rstrip("/") or "/"


def _public_pages(db: Session, company_id: UUID):
    return db.query(WebPage).filter(
        WebPage.company_id == company_id,
        WebPage.status == PageStatus.published,
        WebPage.published_content.isnot(None),
    )


def resolve(db: Session, company_id: UUID, raw_path: str | None) -> PublicResolve:
    """What is at a path: a page, a redirect, or nothing."""
    path = clean_request_path(raw_path)
    pages = _public_pages(db, company_id)
    if path == "/":
        page = pages.filter(WebPage.is_home.is_(True)).first()
    elif path.count("/") == 1:
        page = pages.filter(WebPage.slug == path[1:]).first()
        if page is not None and page.is_home:
            # The home page lives at "/": its named address leads there.
            return PublicResolve(kind="redirect", location="/")
    else:
        page = None
    if page is not None:
        return PublicResolve(
            kind="page", page=build_page(db, page, page.published_content or [])
        )
    redirect = redirects.find(db, company_id, path)
    if redirect is not None:
        return PublicResolve(kind="redirect", location=redirect.to_path)
    return PublicResolve(kind="not_found")


def is_known_path(db: Session, company_id: UUID, raw_path: str | None) -> str | None:
    """The cleaned path when something public is there (so visits to made-up
    addresses are not counted), else None."""
    path = clean_request_path(raw_path)
    if path in {"/news", "/events"}:
        return path
    parts = path.strip("/").split("/")
    if len(parts) == 2 and parts[0] == "news":
        found = (
            db.query(WebPost.id)
            .filter(
                WebPost.company_id == company_id,
                WebPost.slug == parts[1],
                WebPost.status == PostStatus.published,
            )
            .first()
        )
        return path if found else None
    if len(parts) == 2 and parts[0] == "events":
        found = (
            _published_events(db, company_id)
            .filter(WebEvent.slug == parts[1])
            .with_entities(WebEvent.id)
            .first()
        )
        return path if found else None
    pages = _public_pages(db, company_id).with_entities(WebPage.id)
    if path == "/":
        return path if pages.filter(WebPage.is_home.is_(True)).first() else None
    if len(parts) == 1:
        found = pages.filter(
            WebPage.slug == parts[0], WebPage.is_home.is_(False)
        ).first()
        return path if found else None
    return None


# ── Sitemap ───────────────────────────────────────────────────────────────────


def sitemap(db: Session, site: WebSite) -> PublicSitemap:
    company_id = site.company_id
    domain = primary_domain(db, company_id)
    entries: list[SitemapEntry] = []
    for page in _public_pages(db, company_id).filter(WebPage.no_index.is_(False)):
        entries.append(
            SitemapEntry(
                path=page_services.page_path(page),
                updated_at=page.published_at or page.updated_at,
            )
        )
    newest = (
        db.query(func.max(WebPost.published_at))
        .filter(
            WebPost.company_id == company_id, WebPost.status == PostStatus.published
        )
        .scalar()
    )
    if newest is not None:
        entries.append(SitemapEntry(path="/news", updated_at=newest))
    for post in _published_posts(db, company_id).limit(2000):
        entries.append(
            SitemapEntry(
                path=post_services.post_path(post),
                updated_at=post.updated_at or post.published_at,
            )
        )
    events = _published_events(db, company_id).order_by(WebEvent.start_date.desc())
    first = True
    for event in events.limit(2000):
        if first:
            entries.append(SitemapEntry(path="/events", updated_at=event.updated_at))
            first = False
        entries.append(
            SitemapEntry(
                path=event_services.event_path(event), updated_at=event.updated_at
            )
        )
    entries.sort(key=lambda entry: (entry.path != "/", entry.path))
    return PublicSitemap(
        primary_host=domain.hostname if domain else None, entries=entries
    )


# ── For the editor ────────────────────────────────────────────────────────────


def preview_data(db: Session, company_id: UUID) -> dict:
    """What the editor's live preview needs to draw any block as the public
    would see it: the site's look and menus, and the live content blocks
    pull in (news, events, forms, other apps' content), whether or not the
    site is switched on."""
    site = db.query(WebSite).filter(WebSite.company_id == company_id).first()
    if site is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Create the website first.")
    forms = (
        db.query(WebForm)
        .filter(WebForm.company_id == company_id, WebForm.is_active.is_(True))
        .all()
    )
    return {
        "site": public_site(db, site, preview=True),
        "news": latest_posts(db, company_id, kind=None, count=12),
        "events": upcoming_events(db, company_id, count=12),
        "forms": {str(form.id): form_services.public_form(form) for form in forms},
        "sources": {
            source.key: data
            for source in sources.available_sources(db, company_id)
            if (data := sources.fetch_source(db, company_id, source.key)) is not None
        },
    }
