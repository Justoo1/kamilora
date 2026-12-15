"""Events on the site's calendar."""

from datetime import date
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_today, field_error

from ..models import WebEvent
from ..sanitize import html_to_text
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    EventIn,
    EventListItem,
    EventOut,
    EventUpdate,
    check_event_times,
)
from . import redirects
from .common import (
    changes_text,
    conflict,
    many_text,
    media_file_or_none,
    needs_publish_message,
    not_found,
    note,
    require_media,
    require_site,
    site_note,
    site_url,
    slug_for,
)

RES_MODEL = "web_events"

EVENT_SORT_COLUMNS = {
    "title": func.lower(WebEvent.title),
    "start_date": WebEvent.start_date,
    "location": func.lower(WebEvent.location),
    "is_published": WebEvent.is_published,
    "updated_at": WebEvent.updated_at,
}


def event_path(event: WebEvent) -> str:
    return f"/events/{event.slug}"


def last_day(event: WebEvent) -> date:
    return event.end_date or event.start_date


def ends_on_or_after(day: date):
    """Filter: the event is not over on ``day``."""
    return func.coalesce(WebEvent.end_date, WebEvent.start_date) >= day


def events_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    when: str | None = None,
    published: bool | None = None,
    sort: str | None = None,
):
    query = db.query(WebEvent).filter(WebEvent.company_id == company_id)
    today = company_today(db, company_id)
    if when == "upcoming":
        query = query.filter(ends_on_or_after(today))
    elif when == "past":
        query = query.filter(~ends_on_or_after(today))
    if published is not None:
        query = query.filter(WebEvent.is_published.is_(published))
    search = ilike_any(q, WebEvent.title, WebEvent.location, WebEvent.summary)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        EVENT_SORT_COLUMNS,
        default=WebEvent.start_date.desc(),
        tiebreak=WebEvent.id,
    )


def list_item(event: WebEvent, today: date) -> EventListItem:
    return EventListItem(
        id=event.id,
        title=event.title,
        slug=event.slug,
        path=event_path(event),
        is_all_day=event.is_all_day,
        start_date=event.start_date,
        end_date=event.end_date,
        start_time=event.start_time,
        end_time=event.end_time,
        location=event.location,
        summary=event.summary,
        is_published=event.is_published,
        is_past=last_day(event) < today,
        cover=media_file_or_none(event.cover_media),
        updated_at=event.updated_at,
    )


def decorate(db: Session, rows: list[WebEvent]) -> list[EventListItem]:
    if not rows:
        return []
    today = company_today(db, rows[0].company_id)
    return [list_item(row, today) for row in rows]


def get_event(db: Session, event_id: UUID, company_id: UUID) -> WebEvent:
    event = (
        db.query(WebEvent)
        .filter(WebEvent.id == event_id, WebEvent.company_id == company_id)
        .first()
    )
    if event is None:
        raise not_found("Event")
    return event


def event_out(db: Session, event: WebEvent) -> EventOut:
    today = company_today(db, event.company_id)
    return EventOut(
        **list_item(event, today).model_dump(),
        description=event.description or "",
        public_url=(
            site_url(db, event.company_id, event_path(event))
            if event.is_published
            else None
        ),
    )


def fmt_when(event: WebEvent) -> str:
    def day(value: date) -> str:
        return f"{value.day} {value:%b %Y}"

    text = day(event.start_date)
    if not event.is_all_day and event.start_time:
        text += f" {event.start_time}"
    if event.end_date and event.end_date != event.start_date:
        text += f" to {day(event.end_date)}"
        if not event.is_all_day and event.end_time:
            text += f" {event.end_time}"
    elif not event.is_all_day and event.end_time:
        text += f"–{event.end_time}"
    return text


def create_event(
    db: Session, data: EventIn, *, company_id: UUID, actor_id: UUID, can_publish: bool
) -> EventOut:
    require_site(db, company_id)
    require_media(db, company_id, data.cover_media_id, field="cover_media_id")
    if data.is_published and not can_publish:
        raise field_error(
            "is_published",
            "You can save this event, but only a manager can publish it.",
        )
    event = WebEvent(
        company_id=company_id,
        slug=slug_for(
            db,
            WebEvent,
            company_id,
            given=data.slug,
            title=data.title,
            fallback="event",
            what="event",
        ),  # fmt: skip
        **data.model_dump(exclude={"slug"}),
    )
    db.add(event)
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=event.id, company_id=company_id,
        actor_id=actor_id,
        body=f"Event created for {fmt_when(event)}"
        + (", published." if event.is_published else ", not yet published."),
    )  # fmt: skip
    db.refresh(event)
    return event_out(db, event)


_LABELS = {
    "title": "Title",
    "slug": "Address",
    "location": "Location",
    "summary": "Summary",
}


def update_event(
    db: Session,
    event_id: UUID,
    data: EventUpdate,
    *,
    company_id: UUID,
    actor_id: UUID,
    can_publish: bool,
) -> EventOut:
    event = get_event(db, event_id, company_id)
    values = data.model_dump(exclude_unset=True)
    changes: list[tuple[str, object, object]] = []
    old_path = event_path(event)
    old_when = fmt_when(event)

    for field, label in (
        ("title", "Title"),
        ("slug", "Address"),
        ("start_date", "Start date"),
        ("is_all_day", "All day"),
        ("is_published", "Published"),
    ):
        if field in values and values[field] is None:
            raise field_error(field, f"{label} is required.")

    wants_publish_change = (
        "is_published" in values and values["is_published"] != event.is_published
    )
    if wants_publish_change and not can_publish:
        raise field_error(
            "is_published",
            "Only a manager can publish an event or take it off the site.",
        )

    if "slug" in values and values["slug"] != event.slug:
        values["slug"] = slug_for(
            db, WebEvent, company_id, given=values["slug"], title=event.title,
            fallback="event", what="event", exclude_id=event.id,
        )  # fmt: skip

    # The date rules run on what the event will be: the payload over the row.
    merged = {
        f: values.get(f, getattr(event, f))
        for f in ("is_all_day", "start_date", "end_date", "start_time", "end_time")
    }
    try:
        check_event_times(**merged)
    except ValueError as exc:
        raise field_error(getattr(exc, "field", "start_date"), str(exc)) from exc
    if merged["is_all_day"]:
        merged["start_time"] = merged["end_time"] = None
    for field, value in merged.items():
        setattr(event, field, value)
    if fmt_when(event) != old_when:
        changes.append(("When", old_when, fmt_when(event)))

    if "cover_media_id" in values and values["cover_media_id"] != event.cover_media_id:
        new_cover = require_media(
            db, company_id, values["cover_media_id"], field="cover_media_id"
        )
        changes.append(
            (
                "Cover picture",
                event.cover_media.file_name if event.cover_media else None,
                new_cover.file_name if new_cover else None,
            )
        )
        event.cover_media_id = values["cover_media_id"]

    for field, label in _LABELS.items():
        if field in values and values[field] != getattr(event, field):
            changes.append((label, getattr(event, field), values[field]))
            setattr(event, field, values[field])

    if "description" in values and (values["description"] or "") != (
        event.description or ""
    ):
        before = len(html_to_text(event.description))
        after = len(html_to_text(values["description"]))
        changes.append(("Description", f"{before} characters", f"{after} characters"))
        event.description = values["description"] or ""

    if "is_published" in values and values["is_published"] != event.is_published:
        changes.append(("Published", event.is_published, values["is_published"]))
        event.is_published = values["is_published"]

    if not changes:
        return event_out(db, event)

    if event.is_published and event_path(event) != old_path:
        redirects.moved(db, company_id, old_path, event_path(event))
    if event.is_published:
        redirects.taken_back(db, company_id, event_path(event))
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=event.id, company_id=company_id,
        actor_id=actor_id, body=changes_text(changes),
    )  # fmt: skip
    db.refresh(event)
    return event_out(db, event)


def delete_event(
    db: Session, event_id: UUID, *, company_id: UUID, can_publish: bool = True
) -> None:
    event = get_event(db, event_id, company_id)
    if event.is_published and not can_publish:
        raise conflict(needs_publish_message("event"))
    body = f"Event deleted: {event.title} ({event.start_date:%d %b %Y})."
    db.delete(event)
    safe_flush(db)
    site_note(db, company_id, body)


def bulk_delete_events(
    db: Session, ids: list[UUID], *, company_id: UUID, can_publish: bool = True
) -> BulkDeleteResult:
    rows = (
        db.query(WebEvent)
        .filter(WebEvent.company_id == company_id, WebEvent.id.in_(ids))
        .all()
    )
    gone: list[str] = []
    failed: list[BulkDeleteFailure] = []
    for row in rows:
        if row.is_published and not can_publish:
            failed.append(
                BulkDeleteFailure(
                    id=row.id, label=row.title, reason=needs_publish_message("event")
                )
            )
            continue
        gone.append(row.title)
        db.delete(row)
    if gone:
        safe_flush(db)
        site_note(db, company_id, many_text("Events deleted", gone))
    else:
        safe_commit(db)
    return BulkDeleteResult(deleted=len(gone), failed=failed)
