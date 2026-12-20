"""Emails from the people who run the server to a school's administrators
(Phase 15): kind ``platform``, always sent, even to a switched-off school.

Every value a person typed (the school's name) is escaped.
"""

from __future__ import annotations

import html
import logging

from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.config import config
from core.email_settings import PLATFORM

from .models import TntAccount

_log = logging.getLogger(__name__)

_BUTTON = (
    "display:inline-block; padding:12px 24px; background:#4F46E5; color:#fff; "
    "text-decoration:none; border-radius:4px; font-weight:bold;"
)


def subscription_url() -> str:
    return f"{config.FRONTEND_URL.rstrip('/')}/settings/subscription"


def admin_emails(db: Session, account: TntAccount) -> list[str]:
    if account.school_id is None:
        return []
    rows = (
        db.query(User.email)
        .filter(
            User.company_id == account.school_id,
            User.is_admin.is_(True),
            User.active.is_(True),
            User.is_support.is_(False),
            User.portal_kind.is_(None),
            User.email.isnot(None),
        )
        .order_by(User.email)
        .all()
    )
    return [email for (email,) in rows]


def _wrap(school: str, paragraphs: list[str], button: str | None) -> str:
    e = html.escape
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    link = subscription_url()
    action = (
        f'<p><a href="{e(link)}" style="{_BUTTON}">{e(button)}</a></p>'
        if button
        else ""
    )
    return f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px;">
      <p>Dear administrator of {e(school)},</p>
      {body}
      {action}
      <p>{e(config.APP_NAME)}</p>
    </div>
    """


def render(kind: str, account: TntAccount, **values) -> tuple[str, str]:
    """(subject, html) for one notice."""
    school = account.school_name
    app = config.APP_NAME
    if kind == "trial_ends":
        days = values["days_left"]
        when = (
            "today" if days <= 0 else ("tomorrow" if days == 1 else f"in {days} days")
        )
        subject = f"Your {app} trial ends {when}"
        paragraphs = [
            f"Your school's free trial of {html.escape(app)} ends {when}.",
            "To keep working without a break, choose a plan and pay in "
            "Settings → Subscription. If nothing is paid, the school becomes "
            "read-only: everyone can still sign in and look things up, but "
            "nothing can be changed until it is paid.",
        ]
        return subject, _wrap(school, paragraphs, "Open Subscription")
    if kind == "read_only":
        subject = f"{school} is now read-only"
        cause = (
            "The free trial has ended"
            if values.get("was_trial")
            else "The subscription is unpaid"
        )
        paragraphs = [
            f"{cause}, so {html.escape(school)} is now read-only. Staff can sign "
            "in and look things up, but can't save changes. The family portal "
            "and the school's website keep working.",
            "Paying in Settings → Subscription turns everything back on at once.",
        ]
        return subject, _wrap(school, paragraphs, "Pay now")
    if kind == "off":
        subject = f"{school} has been switched off"
        paragraphs = [
            f"{html.escape(school)} has been read-only for a while with nothing "
            "paid, so it has now been switched off. Nothing has been deleted.",
            "An administrator can still sign in to Settings → Subscription to "
            "pay, which turns everything back on at once, or to download the "
            "school's data.",
        ]
        return subject, _wrap(school, paragraphs, "Open Subscription")
    if kind == "invoice":
        e = html.escape
        subject = f"{app} invoice {values['number']} for {school}"
        paragraphs = [
            f"Please find attached invoice <strong>{e(values['number'])}</strong> "
            f"for {e(school)}'s {e(app)} subscription, {e(values['period'])}: "
            f"<strong>{e(values['amount'])}</strong>, due {e(values['due'])}.",
            "Pay it online in Settings → Subscription, or by bank transfer using "
            "the details on the invoice. Paying it keeps the school working "
            "without a break.",
        ]
        return subject, _wrap(school, paragraphs, "Pay now")
    raise ValueError(f"unknown notice {kind!r}")


def notify_admins(db: Session, account: TntAccount, kind: str, **values) -> int:
    """Queue one notice to each of the school's administrators."""
    from tasks.email import send_email_task

    recipients = admin_emails(db, account)
    if not recipients:
        return 0
    subject, body = render(kind, account, **values)
    for email in recipients:
        try:
            send_email_task.delay(
                email,
                subject,
                body,
                category=PLATFORM,
                company_id=str(account.school_id),
            )
        except Exception:
            _log.exception("tenants: could not queue %s notice", kind)
    return len(recipients)
