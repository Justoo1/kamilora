"""The nightly what-is-coming-due digest.

Replaces the addon's three `ir.cron` jobs. One of them recomputed availability
on every animal every minute and is not ported at all — availability is derived
on read. The other two mailed vaccination reminders, and both are replaced by
this single digest.

Three changes, each because the original could not do the job.

**A window, not an exact day.** The addon fired when the gap to the due date was
precisely fourteen (`if delta == 14`). A worker that missed a run, a container
restarted over a weekend, or a dose recorded thirteen days before it came due
all meant that vaccination was never mentioned to anybody.

**No per-row "sent" flag at all.** The addon had one, and set it only when a
recipient happened to exist — so a company with nobody in the Vaccination
Manager group re-evaluated the same rows nightly forever and never sent. This
is a digest rather than a one-shot notification: it lists what is outstanding
today, and repeating while an item stays outstanding is the point of it. A flag
would have to be read to earn its place, and reading it would stop the overdue
ones nagging.

**Nothing due means no email.** A daily "0 items need attention" is the fastest
way to train somebody to delete the message unread, and then the one that
matters goes with it.
"""

import logging
from uuid import UUID

from celery import shared_task
from sqlalchemy.orm import Session

from core.db import SessionLocal

from .dashboard import DEFAULT_DUE_WINDOW_DAYS, due_soon

_log = logging.getLogger(__name__)


@shared_task(name="test_management.send_due_digest")
def send_due_digest(within_days: int = DEFAULT_DUE_WINDOW_DAYS) -> dict:
    """One email per company, to its Vaccination Managers."""
    from tasks.email import send_email_task

    from api.v1.company.models import Company
    from core.email_settings import TEST_MANAGEMENT_DUE

    db: Session = SessionLocal()
    companies = 0
    sent = 0
    try:
        for (company_id,) in db.query(Company.id).all():
            items = due_soon(db, company_id=company_id, within_days=within_days)
            if not items:
                continue
            companies += 1

            addresses = _recipients(db, company_id)
            if not addresses:
                # Worth saying out loud: things are coming due and nobody is
                # configured to hear about it.
                _log.warning(
                    "test management digest: %s item(s) due for company %s and no "
                    "role holders to send to",
                    len(items),
                    company_id,
                )
                continue

            overdue = sum(1 for i in items if i["is_overdue"])
            subject = _subject(len(items), overdue)
            body = digest_email(items, within_days=within_days)
            for address in addresses:
                send_email_task.delay(
                    address,
                    subject,
                    body,
                    category=TEST_MANAGEMENT_DUE,
                    company_id=str(company_id),
                )
                sent += 1
    finally:
        db.close()

    return {"companies": companies, "emails": sent}


def _subject(total: int, overdue: int) -> str:
    """The subject line carries the figures, so the message can be triaged from
    the inbox without opening it."""
    if overdue:
        return f"{total} test system item(s) due — {overdue} overdue"
    return f"{total} test system item(s) due"


def _recipients(db: Session, company_id: UUID) -> list[str]:
    """Whoever holds a group with `due_digest` — Vaccination Manager, the
    recipients of Odoo's reminders (QA round, 2026-10-12; it went to every
    test management group holder). Not the person who recorded the
    vaccination — they may have left, and a due date is nobody's individual
    fault."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    groups = [
        group.id
        for group in db.query(SecurityGroup).filter(
            SecurityGroup.app_name == "test_management"
        )
        if "due_digest" in (group.permissions or "").split(",")
    ]
    if not groups:
        return []
    rows = (
        db.query(User.email)
        .join(UserGroup, UserGroup.user_id == User.id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.id.in_(groups),
            User.company_id == company_id,
            User.active.is_(True),
            User.email.isnot(None),
        )
        .distinct()
        .all()
    )
    return [r[0] for r in rows if r[0]]


def digest_email(items: list[dict], *, within_days: int) -> str:
    """Overdue first, then by date. Each line says the animal, what is due and
    when, because a list of names sends the reader back to the system to find
    out which of them needs what."""
    overdue = [i for i in items if i["is_overdue"]]
    upcoming = [i for i in items if not i["is_overdue"]]

    lines = []
    if overdue:
        lines.append(f"Overdue ({len(overdue)})")
        lines.extend(_line(i) for i in overdue)
        lines.append("")
    if upcoming:
        lines.append(f"Due within {within_days} days ({len(upcoming)})")
        lines.extend(_line(i) for i in upcoming)

    return "\n".join(lines)


def _line(item: dict) -> str:
    days = item["days_until_due"]
    when = (
        f"{abs(days)} day(s) ago"
        if days < 0
        else "today"
        if days == 0
        else f"in {days} day(s)"
    )
    return f"  {item['test_system_name']} · {item['label']} · {item['due_on']} ({when})"
