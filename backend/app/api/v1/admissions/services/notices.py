"""Emails about applications: to the family (their reference, then each
decision) and to the office (a new application came in).

Both kinds are off until an administrator switches them on (Settings →
Technical → Email Configuration). Every value a family typed is escaped.
"""

import html
from uuid import UUID

from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.company.models import Company
from api.v1.website.services.common import find_site, site_url
from core.config import config
from core.email_settings import (
    ADMISSIONS_APPLICANT_UPDATES,
    ADMISSIONS_NEW_APPLICATION,
    email_enabled,
)

from ..models import AdmApplication, ApplicationStatus

S = ApplicationStatus

#: What each status means for the family, in the email and on their status
#: page. ``{child}`` is the child's first name.
FAMILY_MESSAGES = {
    S.submitted: "We have received the application for {child}. The school "
    "will review it and write to you.",
    S.under_review: "The school is reviewing the application for {child}. "
    "You will hear from us once a decision is made.",
    S.offered: "The school is pleased to offer {child} a place. We will be "
    "in touch about the next steps.",
    S.waitlisted: "{child} is on the waiting list. We will write to you if "
    "a place becomes available.",
    S.declined: "We are sorry: the school is not able to offer {child} a "
    "place this time.",
    S.withdrawn: "This application has been withdrawn. Contact the school "
    "if that is not what you expected.",
    S.enrolled: "{child} has been enrolled. Welcome to the school.",
}
FAMILY_STATUS_LABELS = {
    S.submitted: "Received",
    S.under_review: "Being reviewed",
    S.offered: "Place offered",
    S.waitlisted: "On the waiting list",
    S.declined: "Not offered a place",
    S.withdrawn: "Withdrawn",
    S.enrolled: "Enrolled",
}


def family_message(row: AdmApplication) -> str:
    return FAMILY_MESSAGES[row.status].format(child=row.first_name)


def school_name(db: Session, company_id: UUID) -> str:
    site = find_site(db, company_id)
    if site is not None:
        return site.name
    return (
        db.query(Company.company_name).filter(Company.id == company_id).scalar() or ""
    )


def status_path(row: AdmApplication) -> str:
    from urllib.parse import urlencode

    return "/apply/status?" + urlencode(
        {"ref": row.reference, "token": row.access_token}
    )


def _status_link(db: Session, row: AdmApplication) -> str | None:
    site = find_site(db, row.company_id)
    if site is None or not site.is_published:
        return None
    return site_url(db, row.company_id, status_path(row))


def _family_email(db: Session, row: AdmApplication, opening: str) -> str:
    e = html.escape
    link = _status_link(db, row)
    note = (
        f'<p style="white-space:pre-wrap;">{e(row.decision_note)}</p>'
        if row.decision_note and row.status != S.submitted
        else ""
    )
    follow = (
        f'<p><a href="{e(link)}">See where the application stands</a>. '
        "Keep this link private: anyone who has it can see the status.</p>"
        if link
        else ""
    )
    return f"""
    <div style="font-family: sans-serif; max-width: 560px;">
      <p>Dear {e(row.guardian_name or "parent or guardian")},</p>
      <p>{e(opening)}</p>
      {note}
      <p>Application reference: <strong>{e(row.reference)}</strong></p>
      {follow}
      <p>{e(school_name(db, row.company_id))}</p>
    </div>
    """


def _queue_family(db: Session, row: AdmApplication, subject: str) -> bool:
    if not row.contact_email:
        return False
    if not email_enabled(ADMISSIONS_APPLICANT_UPDATES, row.company_id, db=db):
        return False
    send_email_task.delay(
        row.contact_email,
        subject[:200],
        _family_email(db, row, family_message(row)),
        category=ADMISSIONS_APPLICANT_UPDATES,
        company_id=str(row.company_id),
    )
    return True


def confirm_to_family(db: Session, row: AdmApplication) -> bool:
    """The reference and the status link, right after applying. Returns
    whether an email was queued."""
    school = school_name(db, row.company_id)
    return _queue_family(db, row, f"{school}: application {row.reference} received")


def tell_family(db: Session, row: AdmApplication) -> bool:
    """A decision (offer, waiting list, declined) or the enrolment."""
    school = school_name(db, row.company_id)
    label = FAMILY_STATUS_LABELS[row.status].lower()
    return _queue_family(db, row, f"{school}: application {row.reference}, {label}")


def tell_office(db: Session, row: AdmApplication, addresses: list[str]) -> int:
    """A new application came in from the site."""
    if not addresses or not email_enabled(
        ADMISSIONS_NEW_APPLICATION, row.company_id, db=db
    ):
        return 0
    e = html.escape
    link = f"{config.FRONTEND_URL}/admissions/applications/{row.id}"
    body = f"""
    <div style="font-family: sans-serif; max-width: 560px;">
      <p>A new application came in through the website.</p>
      <table style="border-collapse: collapse;">
        <tr><td style="padding:4px 12px 4px 0;color:#555;">Reference</td><td>{e(row.reference)}</td></tr>
        <tr><td style="padding:4px 12px 4px 0;color:#555;">Child</td><td>{e(row.child_name)}</td></tr>
        <tr><td style="padding:4px 12px 4px 0;color:#555;">Applying for</td><td>{e(row.grade_level.name)}</td></tr>
        <tr><td style="padding:4px 12px 4px 0;color:#555;">Guardian</td><td>{e(row.guardian_name or "")}</td></tr>
      </table>
      <p><a href="{e(link)}">Open it in {e(config.APP_NAME)}</a></p>
    </div>
    """
    subject = f"New application {row.reference}: {row.child_name}"[:200]
    for address in addresses:
        send_email_task.delay(
            address,
            subject,
            body,
            category=ADMISSIONS_NEW_APPLICATION,
            company_id=str(row.company_id),
        )
    return len(addresses)
