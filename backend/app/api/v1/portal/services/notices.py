"""Portal emails: the invitation (an account email, always sent, like staff
activation) and announcements (kind ``portal_announcements``, off until a
school switches it on).

Every value a person typed is escaped. An announcement's body is the rich
text cleaned on save (``website/sanitize.py``), so it goes in as it is.
"""

import html
import logging
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.partners.models import Partner
from api.v1.school.models import SchGuardianLink, SchStudent, StudentStatus
from core.config import config
from core.email_settings import AUTH, PORTAL_ANNOUNCEMENTS, email_enabled

from ..models import AnnouncementStatus, PortalAnnouncement
from .common import INVITE_DAYS, now, school_name

_log = logging.getLogger(__name__)

_BUTTON = (
    "display:inline-block; padding:12px 24px; background:#4F46E5; color:#fff; "
    "text-decoration:none; border-radius:4px; font-weight:bold;"
)


def portal_url(path: str = "") -> str:
    return f"{config.FRONTEND_URL.rstrip('/')}/portal{path}"


def invitation_email(
    *, name: str, school: str, link: str, children: list[str], kind: str
) -> str:
    e = html.escape
    if kind == "student":
        what = "your attendance, report cards and timetable"
    elif children:
        what = (
            f"how {e(' and '.join(children))} "
            f"{'is' if len(children) == 1 else 'are'} doing at school: "
            "attendance, report cards, fees and the class timetable"
        )
    else:
        what = "your children's attendance, report cards, fees and timetable"
    return f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px;">
      <p>Dear {e(name or "parent or guardian")},</p>
      <p>{e(school)} has invited you to its family portal, where you can see
      {what}, and read the school's announcements.</p>
      <p>Choose a password to start:</p>
      <p><a href="{e(link)}" style="{_BUTTON}">Set up my account</a></p>
      <p>Or copy this link into your browser:</p>
      <p style="word-break:break-all; color:#4F46E5;">{e(link)}</p>
      <p>The link works for {INVITE_DAYS} days. If you weren't expecting this
      email, you can ignore it.</p>
      <p>{e(school)}</p>
    </div>
    """


def send_invitation(
    db: Session,
    *,
    email: str,
    name: str,
    token: str,
    children: list[str],
    kind: str,
    company_id: UUID,
) -> None:
    school = school_name(db, company_id)
    link = portal_url(f"/welcome?token={token}")
    send_email_task.delay(
        email,
        f"Your invitation to the {school} family portal",
        invitation_email(
            name=name, school=school, link=link, children=children, kind=kind
        ),
        category=AUTH,
        company_id=str(company_id),
    )


def announcement_email(*, title: str, body: str, school: str, link: str) -> str:
    e = html.escape
    return f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px;">
      <p style="color:#666; margin:0 0 4px;">{e(school)}</p>
      <h2 style="margin:0 0 16px;">{e(title)}</h2>
      <div>{body}</div>
      <hr style="margin:24px 0; border:none; border-top:1px solid #ddd;"/>
      <p style="font-size:13px; color:#666;">You can read this and earlier
      announcements in the family portal:
      <a href="{e(link)}">{e(link)}</a></p>
    </div>
    """


def recipients(
    db: Session, row: PortalAnnouncement, student_ids: list[UUID]
) -> dict[str, str]:
    """address (lower-cased) → address as typed: the guardians of these
    students (active contacts with an address) when it is for guardians, and
    the students' own addresses when it is for students. One per address."""
    out: dict[str, str] = {}
    if not student_ids:
        return out
    if row.for_guardians:
        for (email,) in (
            db.query(Partner.email)
            .join(SchGuardianLink, SchGuardianLink.partner_id == Partner.id)
            .filter(
                SchGuardianLink.student_id.in_(student_ids),
                Partner.is_active.is_(True),
                Partner.email.isnot(None),
            )
            .distinct()
            .all()
        ):
            address = (email or "").strip()
            if address:
                out.setdefault(address.lower(), address)
    if row.for_students:
        for (email,) in (
            db.query(SchStudent.email)
            .filter(
                SchStudent.id.in_(student_ids),
                SchStudent.status == StudentStatus.active,
                SchStudent.email.isnot(None),
                func.length(func.trim(SchStudent.email)) > 0,
            )
            .all()
        ):
            address = (email or "").strip()
            if address:
                out.setdefault(address.lower(), address)
    return out


def email_announcement(db: Session, announcement_id: UUID, company_id: UUID) -> int:
    """Email a published announcement to its audience, once. Returns the
    number of emails queued (0 when the kind is off or it was sent before).
    Runs in a Celery task after publishing."""
    from .announcements import audience_student_ids, note

    row = (
        db.query(PortalAnnouncement)
        .filter(
            PortalAnnouncement.id == announcement_id,
            PortalAnnouncement.company_id == company_id,
        )
        .with_for_update(of=PortalAnnouncement)
        .first()
    )
    if (
        row is None
        or row.status != AnnouncementStatus.published
        or row.emailed_at is not None
    ):
        db.rollback()
        return 0
    if not email_enabled(PORTAL_ANNOUNCEMENTS, company_id, db=db):
        db.rollback()
        return 0
    to = recipients(db, row, audience_student_ids(db, row))
    school = school_name(db, company_id)
    body = announcement_email(
        title=row.title, body=row.body, school=school, link=portal_url("/announcements")
    )
    subject = " ".join(f"{school}: {row.title}".split())
    for address in to.values():
        send_email_task.delay(
            address,
            subject,
            body,
            category=PORTAL_ANNOUNCEMENTS,
            company_id=str(company_id),
        )
    row.emailed_at = now()
    row.emailed_count = len(to)
    db.flush()
    note(
        db,
        row,
        None,
        f"Emailed to {len(to)} address{'' if len(to) == 1 else 'es'}.",
    )
    return len(to)
