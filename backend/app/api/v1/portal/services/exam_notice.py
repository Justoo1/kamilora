"""Telling families about a published exam timetable.

Exams imports nothing from the portal: publishing a timetable with "Tell
families" calls the announcer registered here, which posts and publishes an
announcement to the timetable's classes, for guardians and students, and
queues its email under the ``portal_announcements`` kind as publishing one by
hand does.
"""

from html import escape
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.exams.services.timetables import Announcement, register_announcer

from ..models import Audience
from ..schemas import AnnouncementIn
from . import announcements as announcement_services


def _body(message: str) -> str:
    """Plain text as paragraphs, escaped."""
    paragraphs = [p.strip() for p in message.replace("\r\n", "\n").split("\n\n")]
    return "".join(
        "<p>" + "<br>".join(escape(line) for line in p.split("\n")) + "</p>"
        for p in paragraphs
        if p
    )


def queue_email(announcement_id: UUID, company_id: UUID) -> None:
    from tasks.portal import email_announcement

    email_announcement.delay(str(announcement_id), str(company_id))


def announce_exam_timetable(db: Session, data: Announcement) -> tuple[UUID, str]:
    created = announcement_services.create_announcement(
        db,
        AnnouncementIn(
            title=data.title[:200],
            body=_body(data.message),
            audience=Audience.classes,
            class_ids=data.class_ids,
            for_guardians=True,
            for_students=True,
        ),
        company_id=data.company_id,
        actor_id=data.actor_id,  # type: ignore[arg-type]
    )
    published, send = announcement_services.publish(
        db,
        created.id,
        company_id=data.company_id,
        actor_id=data.actor_id,  # type: ignore[arg-type]
    )
    if send:
        queue_email(published.id, data.company_id)
    n = len(data.class_ids)
    return published.id, (
        f"announcement “{published.title}” published to the families of "
        f"{n} class{'es' if n != 1 else ''}."
    )


register_announcer(announce_exam_timetable)
