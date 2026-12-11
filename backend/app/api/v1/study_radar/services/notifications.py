"""Milestone and workflow notifications (spec 5.6).

The legacy implementation was an Odoo cron with ``interval_type=minutes`` and
``interval_number=1``. Every sixty seconds it ran ``search([])`` over every
milestone in the database and, for each, decided whether to email. It had four
problems, and this module exists to fix all of them:

1. **It ignored the configuration.** ``default_buffer = 10`` was a literal, so
   ``start_notification_buffer_days`` and ``completion_notification_buffer_days``
   — fields that exist on the activity for exactly this — did nothing.
2. **It never stopped.** ``date_notified_*`` was written only when at least one
   recipient existed, so a milestone with none was reconsidered every minute for
   the life of the record. And since the test is ``estimated - buffer <=
   today``, that stays true forever once the date passes.
3. **It was unbounded.** ``search([])`` with no date filter, 1440 times a day.
4. **It recorded nothing.** No attempt count, no error, no way to answer "was
   the study director actually told".

Here a notification is a **delivery row** keyed by the occasion, so the sweep is
idempotent by construction; the sweep window is bounded by the largest
configured buffer; the buffer comes from the activity; and a run with no
recipients still writes a row, so it is not reconsidered.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from datetime import date as date_type
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import (
    DeliveryState,
    NotificationDelivery,
    NotificationSubscription,
    NotificationType,
    Study,
    StudyActivity,
    StudyMilestone,
)
from ._scope import scoped

logger = logging.getLogger(__name__)

MILESTONE_ENTITY = "sr_study_milestone"

#: How many times a failed delivery is retried before it is left alone. A
#: message that has failed this often is failing for a reason a retry will not
#: fix, and the row keeps the error for somebody to read.
MAX_ATTEMPTS = 5


def recipients_for(
    db: Session,
    notification_type: NotificationType,
    *,
    company_id: UUID,
    study_id: UUID | None,
    always_include: set[UUID] | None = None,
) -> set[UUID]:
    """Who should hear about this.

    Subscribers to the type — either globally or for this particular study —
    plus anyone the caller says is directly involved. The legacy arrangement
    had no opt-out at all: the only way to stop the messages was to be removed
    from the study.
    """
    query = scoped(db, NotificationSubscription, company_id).filter(
        NotificationSubscription.notification_type == notification_type,
        NotificationSubscription.is_active.is_(True),
    )
    if study_id is not None:
        query = query.filter(
            or_(
                NotificationSubscription.study_id.is_(None),
                NotificationSubscription.study_id == study_id,
            )
        )
    else:
        query = query.filter(NotificationSubscription.study_id.is_(None))

    people = {row.user_id for row in query}
    if always_include:
        people |= {p for p in always_include if p is not None}
    return people


def queue(
    db: Session,
    *,
    company_id: UUID,
    notification_type: NotificationType,
    entity_type: str,
    entity_id: UUID,
    study_id: UUID | None,
    dedupe_key: str,
    subject: str,
    body: str | None,
    recipients: set[UUID],
) -> list[NotificationDelivery]:
    """Write one delivery per recipient, once per occasion.

    Idempotent: ``uq_sr_delivery_occasion`` means a second call for the same
    occasion finds the existing rows and adds nothing. That is what lets the
    sweep run as often as it likes without double-sending.

    With no recipients a single ``no_recipients`` row is still written. It looks
    like bookkeeping and is the fix for the legacy cron's worst behaviour: the
    absence of a record is why it reconsidered the same milestone every minute,
    forever.

    Caller commits.
    """
    existing = {
        row.recipient_id
        for row in scoped(db, NotificationDelivery, company_id).filter(
            NotificationDelivery.notification_type == notification_type,
            NotificationDelivery.entity_id == entity_id,
            NotificationDelivery.dedupe_key == dedupe_key,
        )
    }

    if not recipients:
        if None in existing:
            return []
        row = NotificationDelivery(
            company_id=company_id,
            notification_type=notification_type,
            recipient_id=None,
            entity_type=entity_type,
            entity_id=entity_id,
            study_id=study_id,
            dedupe_key=dedupe_key,
            subject=subject,
            body=body,
            state=DeliveryState.no_recipients,
        )
        db.add(row)
        return [row]

    created = []
    for recipient_id in sorted(recipients - existing, key=str):
        row = NotificationDelivery(
            company_id=company_id,
            notification_type=notification_type,
            recipient_id=recipient_id,
            entity_type=entity_type,
            entity_id=entity_id,
            study_id=study_id,
            dedupe_key=dedupe_key,
            subject=subject,
            body=body,
            state=DeliveryState.pending,
        )
        db.add(row)
        created.append(row)
    return created


# ── The milestone sweep ───────────────────────────────────────────────────────


def _buffers(db: Session, *, company_id: UUID) -> dict[UUID, tuple[int, int]]:
    """Each activity's start and completion notice periods.

    Read from the activity, which is where they are configured. The legacy cron
    used a hardcoded ``10`` and left these fields doing nothing at all.
    """
    return {
        activity_id: (start or 0, completion or 0)
        for activity_id, start, completion in db.query(
            StudyActivity.id,
            StudyActivity.start_notification_buffer_days,
            StudyActivity.completion_notification_buffer_days,
        ).filter(StudyActivity.company_id == company_id)
    }


def sweep_milestones(
    db: Session, *, company_id: UUID, as_of: date_type
) -> dict[str, int]:
    """Queue notices for milestones coming due, and for overdue ones.

    ``as_of`` is a parameter, not ``date.today()``: the sweep is then testable
    at a fixed date and reproducible, the same rule the reports follow.

    The query is **bounded** — only milestones whose estimated date falls inside
    the widest configured notice period, or which are overdue within a short
    look-back. The legacy version scanned every milestone in the database, every
    minute.
    """
    buffers = _buffers(db, company_id=company_id)
    widest = max((max(s, c) for s, c in buffers.values()), default=0)

    # Look back a bounded distance for overdue work. Without a floor, every
    # milestone ever missed would be reconsidered on every sweep -- which is
    # the legacy behaviour, and the reason nobody trusted the mailbox.
    floor = as_of - timedelta(days=30)
    ceiling = as_of + timedelta(days=widest)

    milestones = (
        scoped(db, StudyMilestone, company_id)
        .filter(
            or_(
                StudyMilestone.date_estimated_start.between(floor, ceiling),
                StudyMilestone.date_estimated_completion.between(floor, ceiling),
            ),
            or_(
                StudyMilestone.date_actual_start.is_(None),
                StudyMilestone.date_actual_completion.is_(None),
            ),
        )
        .all()
    )
    if not milestones:
        return {"considered": 0, "queued": 0}

    studies = {
        s.id: s
        for s in scoped(db, Study, company_id).filter(
            Study.id.in_({m.study_id for m in milestones})
        )
    }

    queued = 0
    for milestone in milestones:
        study = studies.get(milestone.study_id)
        if study is None or not study.is_active:
            continue

        start_buffer, completion_buffer = buffers.get(milestone.activity_id, (0, 0))
        label = study.study_number or study.title
        involved = {
            milestone.user_responsible_id,
            study.study_director_id,
            study.study_coordinator_id,
        } - {None}

        # Starting soon.
        if (
            milestone.date_estimated_start
            and milestone.date_actual_start is None
            and milestone.date_estimated_start - timedelta(days=start_buffer) <= as_of
        ):
            overdue = milestone.date_estimated_start < as_of
            kind = (
                NotificationType.milestone_overdue
                if overdue
                else NotificationType.milestone_start_due
            )
            queued += len(
                queue(
                    db,
                    company_id=company_id,
                    notification_type=kind,
                    entity_type=MILESTONE_ENTITY,
                    entity_id=milestone.id,
                    study_id=study.id,
                    # The occasion, not the moment: the same milestone and the
                    # same planned date is one notice however often we look.
                    dedupe_key=f"start:{milestone.date_estimated_start.isoformat()}",
                    subject=(
                        f"{label}: work {'overdue' if overdue else 'due to start'} "
                        f"{milestone.date_estimated_start.isoformat()}"
                    ),
                    body=None,
                    recipients=recipients_for(
                        db,
                        kind,
                        company_id=company_id,
                        study_id=study.id,
                        always_include=involved,
                    ),
                )
            )

        # Finishing soon.
        if (
            milestone.date_estimated_completion
            and milestone.date_actual_completion is None
            and milestone.date_estimated_completion - timedelta(days=completion_buffer)
            <= as_of
        ):
            overdue = milestone.date_estimated_completion < as_of
            kind = (
                NotificationType.milestone_overdue
                if overdue
                else NotificationType.milestone_completion_due
            )
            queued += len(
                queue(
                    db,
                    company_id=company_id,
                    notification_type=kind,
                    entity_type=MILESTONE_ENTITY,
                    entity_id=milestone.id,
                    study_id=study.id,
                    dedupe_key=(
                        f"completion:{milestone.date_estimated_completion.isoformat()}"
                    ),
                    subject=(
                        f"{label}: work {'overdue' if overdue else 'due to finish'} "
                        f"{milestone.date_estimated_completion.isoformat()}"
                    ),
                    body=None,
                    recipients=recipients_for(
                        db,
                        kind,
                        company_id=company_id,
                        study_id=study.id,
                        always_include=involved,
                    ),
                )
            )

    safe_commit(db)
    return {"considered": len(milestones), "queued": queued}


# ── Sending ───────────────────────────────────────────────────────────────────

EMAILS_OFF = (
    "Projects emails are turned off (Settings → Technical → Email Configuration)."
)


def send_pending(db: Session, *, company_id: UUID, limit: int = 200) -> dict[str, int]:
    """Deliver what is queued, recording what happened to each message.

    Every outcome is written down. The legacy version fired and forgot, so
    "was the study director actually told" had no answer -- and a transient mail
    failure was indistinguishable from a message nobody was owed.
    """
    from api.v1.users.models import User
    from core.email_settings import STUDY_RADAR, email_enabled
    from core.mail_engines import send_email

    pending = (
        scoped(db, NotificationDelivery, company_id)
        .filter(
            NotificationDelivery.state == DeliveryState.pending,
            NotificationDelivery.attempts < MAX_ATTEMPTS,
        )
        .order_by(NotificationDelivery.created_at)
        .limit(limit)
        .all()
    )
    if not pending:
        return {"sent": 0, "failed": 0}

    if not email_enabled(STUDY_RADAR, company_id, db=db):
        # Recorded, not left pending: switching emails back on must not send a
        # backlog of stale notices, and "was the study director told" still
        # has an answer.
        for delivery in pending:
            delivery.state = DeliveryState.failed
            delivery.last_error = EMAILS_OFF
        return {"sent": 0, "failed": len(pending)}

    emails = {
        user_id: email
        for user_id, email in db.query(User.id, User.email).filter(
            User.id.in_({d.recipient_id for d in pending if d.recipient_id})
        )
    }

    sent = failed = 0
    for delivery in pending:
        delivery.attempts += 1
        address = emails.get(delivery.recipient_id)
        if not address:
            delivery.state = DeliveryState.failed
            delivery.last_error = "The recipient has no email address."
            failed += 1
            continue
        try:
            send_email(
                to=address,
                subject=delivery.subject,
                html_body=delivery.body or f"<p>{delivery.subject}</p>",
            )
            delivery.state = DeliveryState.sent
            delivery.sent_at = datetime.now(UTC)
            delivery.last_error = None
            sent += 1
        except Exception as exc:  # noqa: BLE001 -- the row records the failure
            delivery.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            if delivery.attempts >= MAX_ATTEMPTS:
                delivery.state = DeliveryState.failed
            failed += 1
            logger.warning(
                "study_radar notification %s failed (attempt %s): %s",
                delivery.id,
                delivery.attempts,
                exc,
            )

    safe_commit(db)
    return {"sent": sent, "failed": failed}


# ── Subscriptions ─────────────────────────────────────────────────────────────


def list_subscriptions(
    db: Session, *, company_id: UUID, user_id: UUID
) -> list[NotificationSubscription]:
    return (
        scoped(db, NotificationSubscription, company_id)
        .filter(NotificationSubscription.user_id == user_id)
        .order_by(NotificationSubscription.notification_type)
        .all()
    )


def set_subscription(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    notification_type: NotificationType,
    study_id: UUID | None,
    is_active: bool,
) -> NotificationSubscription:
    """Turn one kind of message on or off, globally or for one study.

    Upserted rather than created: subscribing twice is the same intent, and a
    409 would be a worse answer than the state the caller asked for.
    """
    existing = (
        scoped(db, NotificationSubscription, company_id)
        .filter(
            NotificationSubscription.user_id == user_id,
            NotificationSubscription.notification_type == notification_type,
            NotificationSubscription.study_id.is_(None)
            if study_id is None
            else NotificationSubscription.study_id == study_id,
        )
        .first()
    )
    if existing is not None:
        existing.is_active = is_active
        safe_commit(db)
        db.refresh(existing)
        return existing

    subscription = NotificationSubscription(
        company_id=company_id,
        user_id=user_id,
        notification_type=notification_type,
        study_id=study_id,
        is_active=is_active,
    )
    db.add(subscription)
    safe_commit(db)
    db.refresh(subscription)
    return subscription


def list_deliveries(
    db: Session,
    *,
    company_id: UUID,
    state: DeliveryState | None = None,
    study_id: UUID | None = None,
    limit: int = 100,
) -> list[NotificationDelivery]:
    """The delivery log.

    Exposed because "was this person told, and when" is a real question, and the
    legacy system could not answer it at all.
    """
    query = scoped(db, NotificationDelivery, company_id)
    if state is not None:
        query = query.filter(NotificationDelivery.state == state)
    if study_id is not None:
        query = query.filter(NotificationDelivery.study_id == study_id)
    return query.order_by(NotificationDelivery.created_at.desc()).limit(limit).all()
