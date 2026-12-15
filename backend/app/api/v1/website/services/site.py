"""The site itself: its settings and look, switching it on, the hostnames
it answers on, its menus, and the dashboard's counts."""

import secrets
from datetime import timedelta
from uuid import UUID

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.config import config
from core.db import safe_commit, safe_flush
from core.loggers import logger
from core.validators import company_today, field_error

from ..models import (
    DomainKind,
    NavLocation,
    PageStatus,
    PostStatus,
    SubmissionStatus,
    WebDomain,
    WebEvent,
    WebFormSubmission,
    WebNavItem,
    WebPage,
    WebPageView,
    WebPost,
    WebSite,
)
from ..schemas import (
    Contact,
    Dashboard,
    DomainCreate,
    DomainOut,
    NavItemIn,
    NavItemOut,
    NavOut,
    NavSave,
    SiteCreate,
    SiteOut,
    SiteState,
    SiteUpdate,
    Theme,
    TopPage,
    ViewsDay,
)
from . import events as event_services
from . import forms as form_services
from . import pages as page_services
from .common import (
    changes_text,
    company_of,
    conflict,
    find_site,
    host_url,
    media_file_or_none,
    not_found,
    note,
    now,
    primary_domain,
    require_media,
    require_site,
    site_note,
    site_url,
)

#: Labels a company can't take as a free address: they read as the
#: platform's own, or are used by it.
RESERVED_LABELS = frozenset(
    {
        "www", "app", "api", "admin", "mail", "smtp", "ftp", "ns1", "ns2",
        "static", "assets", "cdn", "status", "support", "help", "login",
        "auth", "editor", "staging", "test", "dev", "demo", "sites", "site",
        "kamilora", "dashboard", "billing", "docs", "blog",
    }
)  # fmt: skip


# ── Reading ───────────────────────────────────────────────────────────────────


def theme_of(site: WebSite) -> Theme:
    try:
        return Theme(**(site.theme or {}))
    except ValueError:
        return Theme()


def company_contact(company: Company) -> Contact:
    address = ", ".join(
        part
        for part in (
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        )
        if part
    )
    email = company.email if company.email and "@" in company.email else None
    try:
        return Contact(address=address or None, phone=company.phone, email=email)
    except ValueError:
        return Contact(address=address or None, phone=company.phone)


def effective_contact(site: WebSite, company: Company) -> Contact:
    """The site's contact details, each blank one filled from the company."""
    own = site.contact or {}
    fallback = company_contact(company).model_dump()
    merged = {key: own.get(key) or fallback.get(key) for key in fallback}
    try:
        return Contact(**merged)
    except ValueError:
        return Contact(**{**merged, "email": None})


def publish_problems(db: Session, site: WebSite) -> list[str]:
    """Why the site can't be switched on yet."""
    problems = []
    home = (
        db.query(WebPage)
        .filter(WebPage.company_id == site.company_id, WebPage.is_home.is_(True))
        .first()
    )
    if home is None:
        problems.append("Add a home page.")
    elif not page_services.is_public(home):
        problems.append(f"Publish the home page ('{home.title}').")
    if primary_domain(db, site.company_id) is None:
        problems.append("Add an address for the site (Settings → Addresses).")
    return problems


def site_out(db: Session, site: WebSite) -> SiteOut:
    company = company_of(db, site.company_id)
    own_contact = site.contact or {}
    try:
        contact = Contact(**own_contact)
    except ValueError:
        contact = Contact()
    return SiteOut(
        id=site.id,
        name=site.name,
        tagline=site.tagline,
        is_published=site.is_published,
        published_at=site.published_at,
        theme=theme_of(site),
        logo=media_file_or_none(site.logo_media),
        favicon=media_file_or_none(site.favicon_media),
        company_logo_url=company.logo,
        contact=contact,
        company_contact=company_contact(company),
        social=dict(site.social or {}),
        footer_text=site.footer_text,
        seo_title=site.seo_title,
        seo_description=site.seo_description,
        share_image=media_file_or_none(site.share_media),
        verification_tag=site.verification_tag,
        announcement_active=site.announcement_active,
        announcement_text=site.announcement_text,
        announcement_link=site.announcement_link,
        maintenance_mode=site.maintenance_mode,
        maintenance_message=site.maintenance_message,
        submission_retention_days=site.submission_retention_days,
        primary_url=site_url(db, site.company_id),
        publish_problems=publish_problems(db, site),
    )


def site_state(db: Session, company_id: UUID) -> SiteState:
    site = find_site(db, company_id)
    company = company_of(db, company_id)
    return SiteState(
        exists=site is not None,
        site=site_out(db, site) if site is not None else None,
        suggested_name=company.company_name,
        base_domain=config.SITE_BASE_DOMAIN or None,
    )


# ── Creating and changing ─────────────────────────────────────────────────────


def create_site(
    db: Session, data: SiteCreate, *, company_id: UUID, actor_id: UUID
) -> SiteOut:
    if find_site(db, company_id) is not None:
        raise conflict("This company already has a website.")
    company = company_of(db, company_id)
    theme = Theme()
    primary = (company.primary_color or "").lower()
    if len(primary) == 7 and primary.startswith("#"):
        try:
            theme = Theme(primary=primary)
        except ValueError:
            theme = Theme()
    site = WebSite(
        company_id=company_id,
        name=(data.name or company.company_name)[:120],
        tagline=(company.tagline or "")[:200] or None,
        theme=theme.model_dump(),
        ping_token=secrets.token_hex(24),
    )
    db.add(site)
    safe_flush(db)
    if data.with_starter_pages:
        from .starter import seed_starter_site

        made = seed_starter_site(db, site, actor_id=actor_id)
        for res_model, res_id in made:
            note(
                db, res_model=res_model, res_id=res_id, company_id=company_id,
                actor_id=actor_id, body="Written as part of the starter site.",
            )  # fmt: skip
    safe_commit(db)
    db.refresh(site)
    return site_out(db, site)


_SETTING_LABELS = {
    "name": "Site name",
    "tagline": "Tagline",
    "theme": "colours and fonts",
    "logo_media_id": "logo",
    "favicon_media_id": "browser icon",
    "contact": "contact details",
    "social": "social links",
    "footer_text": "Footer text",
    "seo_title": "Search title",
    "seo_description": "Search description",
    "share_media_id": "picture for shared links",
    "verification_tag": "Verification code",
    "announcement_active": "Announcement bar",
    "announcement_text": "Announcement text",
    "announcement_link": "Announcement link",
    "maintenance_mode": "Maintenance mode",
    "maintenance_message": "Maintenance message",
    "submission_retention_days": "Days to keep messages",
}
#: Whole objects and file ids: the entry says they changed, not every value.
_SETTINGS_NOT_SPELLED_OUT = frozenset(
    {
        "theme",
        "logo_media_id",
        "favicon_media_id",
        "contact",
        "social",
        "share_media_id",
    }
)


def update_site(db: Session, data: SiteUpdate, *, company_id: UUID) -> SiteOut:
    site = require_site(db, company_id)
    values = data.model_dump(exclude_unset=True)
    if "name" in values and values["name"] is None:
        raise field_error("name", "Site name is required.")
    for field in ("announcement_active", "maintenance_mode"):
        if field in values and values[field] is None:
            raise field_error(field, "Choose on or off.")
    for field in ("logo_media_id", "favicon_media_id", "share_media_id"):
        if field in values:
            require_media(db, company_id, values[field], field=field)
    if "theme" in values:
        values["theme"] = (
            data.theme.model_dump() if data.theme else Theme().model_dump()
        )
    if "contact" in values:
        values["contact"] = (
            data.contact.model_dump(exclude_none=True) if data.contact else {}
        )
    if "social" in values:
        values["social"] = values["social"] or {}
    changes: list[tuple[str, object, object]] = []
    also: list[str] = []
    for field, value in values.items():
        old = getattr(site, field)
        if old != value:
            label = _SETTING_LABELS.get(field, field)
            if field in _SETTINGS_NOT_SPELLED_OUT:
                also.append(label)
            else:
                changes.append((label, old, value))
        setattr(site, field, value)
    if site.announcement_active and not site.announcement_text:
        raise field_error(
            "announcement_text", "Announcement text is required while the bar is on."
        )
    if changes or also:
        parts = [changes_text(changes)] if changes else []
        if also:
            parts.append("Changed: " + ", ".join(also))
        site_note(db, company_id, "Site settings changed. " + ". ".join(parts) + ".")
    else:
        safe_commit(db)
    db.refresh(site)
    return site_out(db, site)


def set_published(db: Session, published: bool, *, company_id: UUID) -> SiteOut:
    site = require_site(db, company_id)
    if published and not site.is_published:
        problems = publish_problems(db, site)
        if problems:
            raise conflict("The site can't be switched on yet. " + " ".join(problems))
        site.is_published = True
        site.published_at = now()
        site_note(db, company_id, "Site switched on: visitors can see it.")
    elif not published and site.is_published:
        site.is_published = False
        site_note(db, company_id, "Site switched off: visitors can no longer see it.")
    else:
        safe_commit(db)
    db.refresh(site)
    return site_out(db, site)


# ── Addresses ─────────────────────────────────────────────────────────────────


def domain_out(row: WebDomain) -> DomainOut:
    return DomainOut(
        id=row.id,
        hostname=row.hostname,
        kind=row.kind,
        is_primary=row.is_primary,
        verified_at=row.verified_at,
        last_checked_at=row.last_checked_at,
        last_check_error=row.last_check_error,
        url=host_url(row.hostname),
    )


def list_domains(db: Session, company_id: UUID) -> list[DomainOut]:
    rows = (
        db.query(WebDomain)
        .filter(WebDomain.company_id == company_id)
        .order_by(WebDomain.is_primary.desc(), WebDomain.created_at, WebDomain.id)
        .all()
    )
    return [domain_out(row) for row in rows]


def _app_hosts() -> set[str]:
    """Hostnames the app itself is served on: never a site's."""
    from urllib.parse import urlparse

    hosts = {"localhost", "127.0.0.1"}
    for url in [config.FRONTEND_URL, *(config.ALLOWED_ORIGINS or [])]:
        host = urlparse(url if "//" in url else f"//{url}").hostname
        if host:
            hosts.add(host.lower())
    return hosts


def add_domain(db: Session, data: DomainCreate, *, company_id: UUID) -> DomainOut:
    require_site(db, company_id)
    if data.kind == DomainKind.subdomain:
        if not config.SITE_BASE_DOMAIN:
            raise field_error(
                "value",
                "Free addresses are not set up on this installation. Use your own domain.",
            )
        if data.value in RESERVED_LABELS:
            raise field_error(
                "value", f"'{data.value}' is reserved. Choose another name."
            )
        hostname = f"{data.value}.{config.SITE_BASE_DOMAIN}"
    else:
        hostname = data.value
        base = config.SITE_BASE_DOMAIN
        if base and (hostname == base or hostname.endswith(f".{base}")):
            raise field_error(
                "value",
                f"Addresses under {base} are free addresses: add one as a free "
                "address instead.",
            )
    if hostname in _app_hosts():
        raise field_error("value", f"{hostname} is the address of the app itself.")
    holder = db.query(WebDomain).filter(WebDomain.hostname == hostname).first()
    if holder is not None:
        mine = holder.company_id == company_id
        raise field_error(
            "value",
            f"{hostname} is already one of this site's addresses."
            if mine
            else f"{hostname} is already used by another website.",
        )
    first = primary_domain(db, company_id) is None
    row = WebDomain(
        company_id=company_id, hostname=hostname, kind=data.kind, is_primary=first
    )
    db.add(row)
    safe_flush(db)
    site_note(db, company_id, f"Address added: {hostname}.")
    db.refresh(row)
    return domain_out(row)


def _get_domain(db: Session, domain_id: UUID, company_id: UUID) -> WebDomain:
    row = (
        db.query(WebDomain)
        .filter(WebDomain.id == domain_id, WebDomain.company_id == company_id)
        .first()
    )
    if row is None:
        raise not_found("Address")
    return row


def make_primary(db: Session, domain_id: UUID, *, company_id: UUID) -> list[DomainOut]:
    row = _get_domain(db, domain_id, company_id)
    if not row.is_primary:
        db.query(WebDomain).filter(
            WebDomain.company_id == company_id, WebDomain.is_primary.is_(True)
        ).update({"is_primary": False}, synchronize_session=False)
        safe_flush(db)
        row.is_primary = True
        site_note(db, company_id, f"Main address changed to {row.hostname}.")
    return list_domains(db, company_id)


def delete_domain(db: Session, domain_id: UUID, *, company_id: UUID) -> list[DomainOut]:
    row = _get_domain(db, domain_id, company_id)
    others = (
        db.query(WebDomain)
        .filter(WebDomain.company_id == company_id, WebDomain.id != row.id)
        .order_by(WebDomain.created_at, WebDomain.id)
        .all()
    )
    site = find_site(db, company_id)
    if not others and site is not None and site.is_published:
        raise conflict(
            "This is the site's only address and the site is switched on. "
            "Add another address or switch the site off first."
        )
    was_primary = row.is_primary
    hostname = row.hostname
    db.delete(row)
    safe_flush(db)
    body = f"Address removed: {hostname}."
    if was_primary and others:
        others[0].is_primary = True
        body += f" The main address is now {others[0].hostname}."
    site_note(db, company_id, body)
    return list_domains(db, company_id)


def check_domain(db: Session, domain_id: UUID, *, company_id: UUID) -> DomainOut:
    """Ask the hostname who answers on it. This site answers with its own
    token (``/website/public/ping``), so a match means DNS, the front door
    and this stack are all wired up for the hostname."""
    row = _get_domain(db, domain_id, company_id)
    site = require_site(db, company_id)
    url = f"{host_url(row.hostname)}/api/website/public/ping"
    error: str | None = None
    try:
        response = httpx.get(url, timeout=8, follow_redirects=True)
        if response.status_code != 200:
            error = f"The address answered with an error ({response.status_code})."
        elif response.json().get("token") != site.ping_token:
            error = "The address reaches a different website, not this one."
    except httpx.ConnectError:
        error = (
            "Nothing answered at this address. Check that its DNS record "
            "points at this service."
        )
    except httpx.TimeoutException:
        error = "The address took too long to answer."
    except (httpx.HTTPError, ValueError):
        logger.info("website: domain check failed for %s", row.hostname, exc_info=True)
        error = "The address did not answer the way this service does."
    row.last_checked_at = now()
    row.last_check_error = error
    row.verified_at = now() if error is None else None
    safe_commit(db)
    db.refresh(row)
    return domain_out(row)


# ── Menus ─────────────────────────────────────────────────────────────────────


def _nav_out(item: WebNavItem, children: list[WebNavItem]) -> NavItemOut:
    page = item.page
    return NavItemOut(
        id=item.id,
        label=item.label,
        page_id=item.page_id,
        page_title=page.title if page else None,
        # An item that is a plain address has no page to be public or not.
        page_is_public=page_services.is_public(page) if page else item.page_id is None,
        url=item.url,
        href=page_services.page_path(page) if page else (item.url or "/"),
        open_in_new_tab=item.open_in_new_tab,
        children=[_nav_out(child, []) for child in children],
    )


def nav_tree(db: Session, company_id: UUID, location: NavLocation) -> list[NavItemOut]:
    rows = (
        db.query(WebNavItem)
        .filter(WebNavItem.company_id == company_id, WebNavItem.location == location)
        .order_by(WebNavItem.position, WebNavItem.created_at, WebNavItem.id)
        .all()
    )
    children: dict[UUID, list[WebNavItem]] = {}
    for row in rows:
        if row.parent_id is not None:
            children.setdefault(row.parent_id, []).append(row)
    return [
        _nav_out(row, children.get(row.id, [])) for row in rows if row.parent_id is None
    ]


def get_nav(db: Session, company_id: UUID) -> NavOut:
    return NavOut(
        header=nav_tree(db, company_id, NavLocation.header),
        footer=nav_tree(db, company_id, NavLocation.footer),
    )


def save_nav(
    db: Session, location: NavLocation, data: NavSave, *, company_id: UUID
) -> NavOut:
    """Replace one menu with the list sent."""
    require_site(db, company_id)
    wanted = {
        item.page_id
        for top in data.items
        for item in (top, *top.children)
        if item.page_id is not None
    }
    if wanted:
        found = {
            row[0]
            for row in db.query(WebPage.id).filter(
                WebPage.company_id == company_id, WebPage.id.in_(wanted)
            )
        }
        if wanted - found:
            raise field_error("items", "A page in this menu no longer exists.")
    if location == NavLocation.footer and any(top.children for top in data.items):
        raise field_error(
            "items", "The footer menu is a single list, with no sub-menus."
        )

    db.query(WebNavItem).filter(
        WebNavItem.company_id == company_id, WebNavItem.location == location
    ).delete(synchronize_session=False)
    safe_flush(db)

    def add(item: NavItemIn, position: int, parent_id: UUID | None) -> WebNavItem:
        row = WebNavItem(
            company_id=company_id,
            location=location,
            label=item.label,
            page_id=item.page_id,
            url=item.url,
            parent_id=parent_id,
            position=position,
            open_in_new_tab=item.open_in_new_tab,
        )
        db.add(row)
        safe_flush(db)
        return row

    for position, top in enumerate(data.items):
        parent = add(top, position, None)
        for child_position, child in enumerate(top.children):
            add(child, child_position, parent.id)
    labels = [top.label for top in data.items]
    name = "Footer menu" if location == NavLocation.footer else "Header menu"
    site_note(
        db,
        company_id,
        f"{name} saved: {', '.join(labels)}." if labels else f"{name} emptied.",
    )
    return get_nav(db, company_id)


# ── Visits ────────────────────────────────────────────────────────────────────

_BOT_WORDS = (
    "bot", "crawl", "spider", "slurp", "preview", "monitor", "curl", "wget",
    "python", "headless", "lighthouse", "scan", "fetch", "http",
)  # fmt: skip


def looks_like_a_bot(user_agent: str | None) -> bool:
    agent = (user_agent or "").lower()
    if len(agent) < 20:
        return True
    # "http" catches the many libraries that name themselves by a URL;
    # browsers do not.
    return any(word in agent for word in _BOT_WORDS)


def record_view(db: Session, company_id: UUID, path: str) -> None:
    """Count one opening of ``path`` today. Nothing about the visitor is
    kept: no address, no cookie, only the day's number."""
    from sqlalchemy.dialects.postgresql import insert

    today = company_today(db, company_id)
    statement = (
        insert(WebPageView)
        .values(company_id=company_id, day=today, path=path[:300], views=1)
        .on_conflict_do_update(
            constraint="uq_web_page_views_day",
            set_={"views": WebPageView.views + 1},
        )
    )
    db.execute(statement)
    safe_commit(db)


# ── Dashboard ─────────────────────────────────────────────────────────────────


def dashboard(db: Session, company_id: UUID) -> Dashboard:
    site = find_site(db, company_id)
    today = company_today(db, company_id)

    def count(model, *conditions) -> int:
        return (
            db.query(func.count(model.id))
            .filter(model.company_id == company_id, *conditions)
            .scalar()
            or 0
        )

    since = today - timedelta(days=29)
    by_day = dict(
        db.query(WebPageView.day, func.sum(WebPageView.views))
        .filter(WebPageView.company_id == company_id, WebPageView.day >= since)
        .group_by(WebPageView.day)
        .all()
    )
    views = [
        ViewsDay(
            day=since + timedelta(days=n),
            views=int(by_day.get(since + timedelta(days=n), 0)),
        )
        for n in range(30)
    ]
    previous = (
        db.query(func.coalesce(func.sum(WebPageView.views), 0))
        .filter(
            WebPageView.company_id == company_id,
            WebPageView.day >= since - timedelta(days=30),
            WebPageView.day < since,
        )
        .scalar()
    )
    top = (
        db.query(WebPageView.path, func.sum(WebPageView.views).label("total"))
        .filter(WebPageView.company_id == company_id, WebPageView.day >= since)
        .group_by(WebPageView.path)
        .order_by(func.sum(WebPageView.views).desc(), WebPageView.path)
        .limit(8)
        .all()
    )
    titles = {
        page_services.page_path(page): page.title
        for page in db.query(WebPage).filter(WebPage.company_id == company_id)
    }
    recent = (
        form_services.submissions_query(db, company_id=company_id, box="inbox")
        .limit(5)
        .all()
    )

    to_do: list[str] = []
    if site is not None:
        if not site.is_published:
            to_do.extend(publish_problems(db, site))
            if not to_do:
                to_do.append("Everything is ready: switch the site on.")
        if site.maintenance_mode:
            to_do.append(
                "The site is in maintenance mode: visitors see a holding page."
            )
        unverified = (
            db.query(WebDomain)
            .filter(WebDomain.company_id == company_id, WebDomain.verified_at.is_(None))
            .count()
        )
        if unverified:
            to_do.append(
                "Check the site's address works (Settings → Addresses → Check)."
            )

    return Dashboard(
        exists=site is not None,
        is_published=bool(site and site.is_published),
        maintenance_mode=bool(site and site.maintenance_mode),
        primary_url=site_url(db, company_id) if site else None,
        pages=count(WebPage),
        published_pages=count(WebPage, WebPage.status == PageStatus.published),
        unpublished_changes=count(
            WebPage,
            WebPage.status == PageStatus.published,
            WebPage.has_unpublished_changes.is_(True),
        ),
        posts=count(WebPost, WebPost.status == PostStatus.published),
        scheduled_posts=count(WebPost, WebPost.status == PostStatus.scheduled),
        upcoming_events=count(
            WebEvent,
            WebEvent.is_published.is_(True),
            event_services.ends_on_or_after(today),
        ),
        new_submissions=count(
            WebFormSubmission, WebFormSubmission.status == SubmissionStatus.new
        ),
        views=views,
        views_30_days=sum(day.views for day in views),
        views_previous_30_days=int(previous or 0),
        top_pages=[
            TopPage(path=path, title=titles.get(path), views=int(total))
            for path, total in top
        ],
        recent_submissions=form_services.decorate_submissions(recent),
        to_do=to_do,
    )
