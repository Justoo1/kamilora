"""Veterinary notifications.

The addon sent each event up to three ways at once — a mail activity, an email
template and a hand-built inbox notification — and on submit it sent the
assignment notice twice (`action_submit` → `send_assignment_notification`, and
again from `_notify_assignment` when the state was already `submitted`). Its
HTML bodies were built with `str.format()` over user-typed descriptions, so a
`<script>` in a description went straight into the inbox. And the in-progress
notice carried a "Completion Notes" section.

Here every event goes out exactly once per recipient, two ways:

* a Chatter note on the record that @-mentions the recipients — it lands in
  their inbox (Odoo's Discuss > Inbox) and stays on the record's timeline;
* an email, rendered by an autoescaping Jinja environment.

Sweep notices (overdue, missed dose, missed round) are de-duplicated through
`VetNotificationLog` so a retried Celery run never sends one twice.
"""

from __future__ import annotations

import logging
from datetime import date
from uuid import UUID

from jinja2 import Environment, select_autoescape
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.config import config

from ..models import VetNotificationLog

_log = logging.getLogger(__name__)

_env = Environment(autoescape=select_autoescape(default=True, default_for_string=True))

_EMAIL = _env.from_string(
    """
<div style="font-family: -apple-system, Segoe UI, sans-serif; max-width: 560px; color: #1f2937;">
  <p style="font-size: 12px; color: #6b7280; margin: 0 0 4px;">Veterinary Care</p>
  <h2 style="font-size: 18px; margin: 0 0 12px;">{{ heading }}</h2>
  {% if greeting %}<p>Dear {{ greeting }},</p>{% endif %}
  <p>{{ intro }}</p>
  {% if rows %}
  <table cellpadding="6" cellspacing="0" style="border-collapse: collapse; width: 100%; font-size: 14px;">
    {% for label, value in rows %}
    <tr style="border-bottom: 1px solid #e5e7eb;">
      <td style="color: #6b7280; width: 38%;">{{ label }}</td>
      <td><strong>{{ value }}</strong></td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}
  {% for title, text in sections %}
  <p style="margin-top: 16px;"><strong>{{ title }}</strong></p>
  <p style="white-space: pre-wrap;">{{ text }}</p>
  {% endfor %}
  {% if link %}
  <p style="margin-top: 20px;">
    <a href="{{ link }}" style="background: #111827; color: #fff; padding: 8px 14px; border-radius: 6px; text-decoration: none;">Open record</a>
  </p>
  {% endif %}
</div>
"""
)


def case_url(case_id: UUID) -> str:
    return f"{config.FRONTEND_URL.rstrip('/')}/veterinary/cases/{case_id}"


def render_email(
    *,
    heading: str,
    intro: str,
    greeting: str | None = None,
    rows: list[tuple[str, str]] | None = None,
    sections: list[tuple[str, str]] | None = None,
    link: str | None = None,
) -> str:
    return _EMAIL.render(
        heading=heading,
        intro=intro,
        greeting=greeting,
        rows=rows or [],
        sections=[(t, s) for t, s in (sections or []) if s],
        link=link,
    )


def _users(db: Session, user_ids, company_id: UUID):
    from api.v1.users.models import User

    ids = {uid for uid in user_ids if uid}
    if not ids:
        return []
    return (
        db.query(User)
        .filter(User.id.in_(ids), User.company_id == company_id, User.active.is_(True))
        .all()
    )


def post_note(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    body: str,
    mention_ids=(),
) -> None:
    """Best-effort timeline note. A chatter failure must never undo the
    clinical action that triggered it."""
    from api.v1.chatter.models import MessageType
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    try:
        post_message(
            db,
            res_model=res_model,
            res_id=res_id,
            company_id=company_id,
            author_id=actor_id,
            data=MessageCreate(
                body=body,
                message_type=MessageType.note,
                is_internal=True,
                mentioned_user_ids=[u for u in mention_ids if u and u != actor_id],
            ),
            auto_follow=False,
        )
    except Exception:  # pragma: no cover - defensive
        _log.exception("veterinary: chatter note failed for %s/%s", res_model, res_id)
        db.rollback()


def follow(
    db: Session, *, res_model: str, res_id: UUID, company_id: UUID, user_ids
) -> None:
    from api.v1.chatter.services import _ensure_follower

    for uid in {u for u in user_ids if u}:
        _ensure_follower(db, res_model, res_id, uid, company_id)


def send_emails(
    db: Session,
    *,
    company_id: UUID,
    user_ids,
    subject: str,
    build_html,
) -> int:
    """`build_html(user)` renders one recipient's copy (it greets them by
    name). Returns how many were queued."""
    from tasks.email import send_email_task

    from core.email_settings import VETERINARY

    from .common import user_label

    sent = 0
    for user in _users(db, user_ids, company_id):
        if not user.email:
            continue
        try:
            send_email_task.delay(
                user.email,
                subject,
                build_html(user_label(user)),
                category=VETERINARY,
                company_id=str(company_id),
            )
            sent += 1
        except Exception:  # pragma: no cover - broker outage
            _log.exception("veterinary: email enqueue failed for %s", user.email)
    return sent


def realtime(user_ids, *, res_model: str, res_id: UUID, title: str, body: str) -> None:
    from core.cache import publish_to_user

    for uid in {u for u in user_ids if u}:
        publish_to_user(
            uid,
            "notification",
            {
                "res_model": res_model,
                "res_id": str(res_id),
                "title": title,
                "body": body,
            },
        )


def claim(
    db: Session, *, company_id: UUID, kind: str, res_id: UUID, key: str, on: date
) -> bool:
    """Record that a sweep notice is being sent. False if it already was."""
    exists = (
        db.query(VetNotificationLog.id)
        .filter(
            VetNotificationLog.company_id == company_id,
            VetNotificationLog.kind == kind,
            VetNotificationLog.res_id == res_id,
            VetNotificationLog.key == key,
        )
        .first()
    )
    if exists is not None:
        return False
    db.add(
        VetNotificationLog(
            company_id=company_id, kind=kind, res_id=res_id, key=key, sent_on=on
        )
    )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return False
    return True
