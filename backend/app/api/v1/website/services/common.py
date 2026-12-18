"""Helpers every website service uses: the company's site row, audit notes,
free addresses (slugs), people's names, and turning media ids into files."""

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session
from starlette import status

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.company.models import Company
from api.v1.users.models import User
from core.config import config
from core.context import current_actor_id
from core.db import safe_commit
from core.storage import public_url_for
from core.validators import field_error

from ..models import SLUG_LEN, WebDomain, WebMedia, WebSite
from ..schemas import RESERVED_SLUGS, MediaFile, Ref, slugify


def now() -> datetime:
    return datetime.now(UTC)


def not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found.")


def conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, message)


# ── The site ──────────────────────────────────────────────────────────────────


def find_site(db: Session, company_id: UUID) -> WebSite | None:
    return db.query(WebSite).filter(WebSite.company_id == company_id).first()


def require_site(db: Session, company_id: UUID) -> WebSite:
    site = find_site(db, company_id)
    if site is None:
        raise conflict("Create the website first.")
    return site


def company_of(db: Session, company_id: UUID) -> Company:
    company = db.get(Company, company_id)
    if company is None:
        raise not_found("Company")
    return company


def primary_domain(db: Session, company_id: UUID) -> WebDomain | None:
    """The address the site is known by: the primary one, else the first."""
    return (
        db.query(WebDomain)
        .filter(WebDomain.company_id == company_id)
        .order_by(WebDomain.is_primary.desc(), WebDomain.created_at, WebDomain.id)
        .first()
    )


def host_url(hostname: str) -> str:
    port = f":{config.SITE_PORT}" if config.SITE_PORT else ""
    return f"{config.SITE_SCHEME}://{hostname}{port}"


def site_url(db: Session, company_id: UUID, path: str = "/") -> str | None:
    """The public address of ``path``, or None when the site has no hostname."""
    domain = primary_domain(db, company_id)
    if domain is None:
        return None
    return host_url(domain.hostname) + ("" if path == "/" else path)


# ── Audit trail ───────────────────────────────────────────────────────────────


def note(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    body: str,
) -> None:
    """A system entry on a record's thread (undeletable, CB-26).
    ``post_message`` commits, so this also saves the change before it."""
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def site_note(db: Session, company_id: UUID, body: str) -> None:
    """An entry in the site's own history: settings, addresses, menus,
    redirects, files and deleted messages, none of which has a thread of its
    own. Written for whoever is signed in. Commits, like ``note``."""
    site = find_site(db, company_id)
    if site is None:
        safe_commit(db)
        return
    note(
        db, res_model="web_sites", res_id=site.id, company_id=company_id,
        actor_id=current_actor_id.get(), body=body,
    )  # fmt: skip


def needs_publish_message(what: str) -> str:
    """Deleting something visitors can see takes it off the site, which is
    the publish right's to do."""
    return (
        f"This {what} is on the site. Only someone who may publish can delete "
        "it: ask a Website Manager, or have it taken down first."
    )


def many_text(what: str, names: list[str], shown: int = 10) -> str:
    """ "Files deleted (12): a.jpg, b.jpg, … and 2 more." for an audit entry."""
    listed = ", ".join(names[:shown])
    more = len(names) - shown
    if more > 0:
        listed += f" and {more} more"
    return f"{what} ({len(names)}): {listed}."


def changes_text(changes: list[tuple[str, object, object]]) -> str:
    """ "Title: Old → New; Address: /a → /b" for an audit entry."""

    def show(value) -> str:
        if value is None or value == "":
            return "(empty)"
        if isinstance(value, bool):
            return "Yes" if value else "No"
        return str(value)

    return "; ".join(
        f"{label}: {show(old)} → {show(new)}" for label, old, new in changes
    )


# ── People ────────────────────────────────────────────────────────────────────


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and profile.full_name:
        return profile.full_name
    return user.email


def user_ref(user: User | None) -> Ref | None:
    name = user_name(user)
    return Ref(id=user.id, name=name) if user is not None and name else None


# ── Addresses ─────────────────────────────────────────────────────────────────


def free_slug(
    db: Session,
    model,
    company_id: UUID,
    wanted: str,
    *,
    exclude_id: UUID | None = None,
) -> str:
    """``wanted``, or ``wanted-2``, ``wanted-3``… when it is taken."""
    taken = {
        row[0]
        for row in db.query(model.slug).filter(
            model.company_id == company_id,
            model.slug.like(f"{wanted}%"),
            *([model.id != exclude_id] if exclude_id else []),
        )
    }
    if wanted not in taken and wanted not in RESERVED_SLUGS:
        return wanted
    n = 2
    while True:
        suffix = f"-{n}"
        candidate = wanted[: SLUG_LEN - len(suffix)].rstrip("-") + suffix
        if candidate not in taken:
            return candidate
        n += 1


def slug_for(
    db: Session,
    model,
    company_id: UUID,
    *,
    given: str | None,
    title: str,
    fallback: str,
    what: str,
    exclude_id: UUID | None = None,
) -> str:
    """The address a record gets: the one typed (refused when taken, with a
    message naming the holder) or one made from the title (made free)."""
    if given is None:
        return free_slug(
            db, model, company_id, slugify(title, fallback=fallback),
            exclude_id=exclude_id,
        )  # fmt: skip
    holder = (
        db.query(model)
        .filter(
            model.company_id == company_id,
            model.slug == given,
            *([model.id != exclude_id] if exclude_id else []),
        )
        .first()
    )
    if holder is not None:
        raise field_error(
            "slug", f"The {what} '{holder.title}' already has the address '{given}'."
        )
    return given


# ── Media ─────────────────────────────────────────────────────────────────────


def media_file(row: WebMedia) -> MediaFile:
    return MediaFile(
        id=row.id,
        kind=row.kind,
        url=public_url_for(row.storage_backend, row.storage_key),
        sizes={
            width: public_url_for(row.storage_backend, key)
            for width, key in sorted(
                (row.renditions or {}).items(), key=lambda item: int(item[0])
            )
        },
        file_name=row.file_name,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        width=row.width,
        height=row.height,
        alt_text=row.alt_text,
    )


def media_file_or_none(row: WebMedia | None) -> MediaFile | None:
    return media_file(row) if row is not None else None


_UUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)


def _uuids(ids: Iterable[str | UUID | None]) -> list[UUID]:
    out: list[UUID] = []
    for value in ids:
        if isinstance(value, UUID):
            out.append(value)
        elif isinstance(value, str) and _UUID.match(value):
            out.append(UUID(value))
    return out


def media_rows(
    db: Session, company_id: UUID, ids: Iterable[str | UUID | None]
) -> dict[UUID, WebMedia]:
    wanted = _uuids(ids)
    if not wanted:
        return {}
    rows = (
        db.query(WebMedia)
        .filter(WebMedia.company_id == company_id, WebMedia.id.in_(wanted))
        .all()
    )
    return {row.id: row for row in rows}


def media_map(
    db: Session, company_id: UUID, ids: Iterable[str | UUID | None]
) -> dict[str, MediaFile]:
    """{id: file} for the ids that exist; a deleted file is simply absent,
    and the page leaves its place empty."""
    return {
        str(media_id): media_file(row)
        for media_id, row in media_rows(db, company_id, ids).items()
    }


def require_media(
    db: Session,
    company_id: UUID,
    media_id: UUID | None,
    *,
    field: str,
    image: bool = True,
) -> WebMedia | None:
    """The library file a field points at; refused when it is not there or,
    for a picture field, not a picture."""
    if media_id is None:
        return None
    row = media_rows(db, company_id, [media_id]).get(media_id)
    if row is None:
        raise field_error(field, "This file is no longer in the media library.")
    if image and row.kind.value != "image":
        raise field_error(field, "Choose a picture, not a document.")
    return row
