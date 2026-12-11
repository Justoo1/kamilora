"""Who hears about an excursion, and how.

Three channels, because an environmental alarm is the one thing in this module
that has to reach a person who is not looking at the screen:

* email, via the platform's Resend task;
* an SSE push to anyone with the app open;
* a Chatter post on the alarm's own thread, which is the durable record.

Email is the only one that is rationed, and it is rationed hard. On 2026-10-09
this module sent ~82 emails in a morning — every one of them "[RESOLVED] Logger
back online" — and exhausted the Resend free tier's 100/day for the entire
platform, password resets included. Three things keep that from recurring, and
they are deliberately separate concerns:

``domain/notification_policy.py``
    *What does this event deserve?* A pure function: immediate email, digest,
    or in-app only. No clock, no config, no I/O.

the digest queue, below
    *Can these be said together?* Fleet-wide causes produce one alarm per
    logger; a digest turns 32 emails about loggers into one email about a
    fleet, which is both quieter and more informative.

the daily budget, below
    *Can we still afford it?* A hard per-company ceiling with a slice reserved
    for genuine excursions, so no amount of noise can leave the one email that
    matters unsent.

None of the three ever drops an alarm. Every transition still writes its row,
still pushes over SSE and still shows on the page. Only the inbox is rationed.

Recipient resolution is modelled line-for-line on
``core.org_chart_notify.resolve_org_chart_signer_emails``. That helper
hardcodes its one permission and is not parameterised by verb, and this module
should not be the reason a cross-cutting file grows an argument — so the shape
is copied rather than the function.

Nothing is actually sent until the transaction that recorded the alarm has
committed. ``dispatch`` resolves the recipients immediately — so the caller gets
an honest ``notification_count`` to store on the alarm row — but parks the sends
on the session and only releases them from an ``after_commit`` hook. A rollback
drops them. Without that, ``evaluate()``'s ``flush()`` was enough to put an
excursion email on the broker while the alarm row describing it could still
disappear.

The legacy looked its recipients up by **group display name**::

    self.env['res.groups'].search([('name', '=', 'Alarm Mail User')]).users

and then posted a ``mail.message`` with ``notification_type: 'inbox'`` — an
in-app ping, not an email, despite the group's name. Renaming that group in the
UI would have silently disabled every environmental alarm in the facility.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.synapse.api import publish_feed_event, register_feed
from api.v1.users.models import User
from core.cache import get_redis, publish_to_user
from core.config import config
from core.email_settings import ENVIRONMENTAL_ALARMS
from core.loggers import logger

from ..dependencies import APP_NAME
from ..domain.notification_policy import Channel

#: Synapse feed of alarm notifications (ADR 0001 D10): a channel admin
#: subscribes a channel (e.g. #vivarium) and every alarm email/SSE also lands
#: there as a system post with a card linking to the alarm.
SYNAPSE_ALARM_FEED = "environmental.alarm"
register_feed(SYNAPSE_ALARM_FEED, label="Environmental alarms", app_name=APP_NAME)


def _post_to_synapse(
    db: Session, *, company_id: UUID, subject: str, event_payload: dict
) -> None:
    """Best-effort: a chat post must never cost the alarm its record or emails."""
    try:
        alarm_id = event_payload.get("alarm_id")
        publish_feed_event(
            db,
            company_id=company_id,
            key=SYNAPSE_ALARM_FEED,
            body=subject,
            record_ref=("env_alarm_event", UUID(alarm_id)) if alarm_id else None,
        )
    except Exception:  # noqa: BLE001
        logger.exception("environmental: Synapse alarm post failed")


#: The verb that marks somebody as an alarm recipient. Not a route guard —
#: nothing checks it on a request; it answers "who should be told".
ALARM_RECIPIENT_VERB = "alarm_receive"

#: Redis key holding a company's pending digest lines. A list, RPUSHed as
#: events happen and drained whole by the flush task.
_DIGEST_KEY = "env:digest:{company_id}"

#: Redis key counting a company's environmental emails for one UTC day.
_BUDGET_KEY = "env:email_budget:{company_id}:{day}"

#: Digest entries live at most this long. Longer than any sane flush interval,
#: short enough that a worker that was down all weekend does not resurrect
#: Friday's outage on Monday morning as though it were news.
_DIGEST_TTL_SECONDS = 26 * 3600

#: Budget counters expire a day after the day they count, so the keyspace is
#: self-cleaning and a clock skew cannot strand a counter at its ceiling.
_BUDGET_TTL_SECONDS = 48 * 3600

#: Hard ceiling on how many lines one digest email will render. Past this the
#: email says "and N more" and points at the page — a 400-row email is not a
#: better outcome than the flood it replaced.
_DIGEST_MAX_LINES = 40


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def claim_email_budget(company_id: UUID, *, critical: bool) -> bool:
    """Reserve one email against today's budget. ``False`` means do not send.

    Two ceilings from one counter. Ordinary mail stops at
    ``budget - reserve``; critical mail may run to the full ``budget``. So a
    morning of warnings cannot consume the headroom a 3pm excursion needs,
    which is the only thing the reserve is for.

    ``INCR`` is atomic, so two workers racing cannot both claim the last slot.
    **A refusal gives its slot straight back.** That is not tidiness — an
    earlier version left the counter incremented on refusal, reasoning that
    over-counting was harmless. It is not: refusals are exactly what a flood
    produces, so a hundred refused warnings would push the counter a hundred
    past the ordinary ceiling and through the critical one, and the reserve
    would be destroyed by the precise event it exists to survive. Counting only
    what is actually sent is what makes the two ceilings independent.

    Fails **open** when Redis is unavailable. That is a real trade — a Redis
    outage during a fleet-wide event could let the flood through again — and it
    is still the right way round: the alternative is a Redis outage silently
    suppressing a genuine excursion alert, and this module exists to make that
    impossible. The master switch stays available for the bad case.
    """
    if not config.ENVIRONMENTAL_EMAIL_ENABLED:
        return False

    budget = config.ENVIRONMENTAL_EMAIL_DAILY_BUDGET
    if budget <= 0:
        return False

    reserve = max(0, min(config.ENVIRONMENTAL_EMAIL_CRITICAL_RESERVE, budget))
    ceiling = budget if critical else budget - reserve
    if ceiling <= 0:
        return False

    key = _BUDGET_KEY.format(company_id=company_id, day=_today())
    try:
        redis = get_redis()
        used = redis.incr(key)
        if used == 1:
            redis.expire(key, _BUDGET_TTL_SECONDS)
    except Exception:  # noqa: BLE001 — see docstring: fail open, loudly
        logger.warning(
            "environmental: email budget unavailable (Redis), allowing the send"
        )
        return True

    if used > ceiling:
        # Hand the slot back: this send is not happening, so it must not count.
        # Without this, a flood of refusals walks the counter past the critical
        # ceiling and the reserve is gone exactly when it is needed.
        # A failed give-back leaves the counter one high. It self-corrects at
        # midnight via the TTL, and erring toward "slightly stricter" is the
        # safe direction for a ceiling.
        with contextlib.suppress(Exception):
            redis.decr(key)
        # WARNING, not INFO: somebody has to be able to find out why an email
        # they expected never arrived, and this line is the only record of it.
        logger.warning(
            "environmental: daily email budget reached for company %s "
            "(ceiling %s, critical=%s) — this notification is in-app only. "
            "Raise ENVIRONMENTAL_EMAIL_DAILY_BUDGET or check what is flapping.",
            company_id,
            ceiling,
            critical,
        )
        return False
    return True


def queue_digest(
    company_id: UUID, *, headline: str, detail: str = "", severity: str = "info"
) -> None:
    """Add one line to this company's pending digest.

    Best-effort by construction: the alarm row is the durable record and the
    page always shows it, so a digest line lost to a Redis blip costs a summary
    sentence, not an alarm. Said plainly because the alternative — making the
    poll transaction depend on Redis — would trade a missing email for a failed
    ingest, which is a strictly worse failure.
    """
    try:
        redis = get_redis()
        key = _DIGEST_KEY.format(company_id=company_id)
        redis.rpush(
            key,
            json.dumps(
                {
                    "at": datetime.now(UTC).isoformat(),
                    "headline": headline,
                    "detail": detail,
                    "severity": severity,
                }
            ),
        )
        redis.expire(key, _DIGEST_TTL_SECONDS)
    except Exception:  # noqa: BLE001
        logger.warning(
            "environmental: could not queue a digest line for company %s "
            "(the alarm itself is recorded and visible in-app)",
            company_id,
        )


def resolve_recipient_ids(
    db: Session, *, company_id: UUID, verb: str = ALARM_RECIPIENT_VERB
) -> set[UUID]:
    """Users in ``company_id`` holding ``verb`` on this app, plus company admins.

    Admins are included because they bypass permission checks everywhere else
    too; leaving them out would mean a company that has not yet set up groups
    hears nothing at all about its first excursion.
    """
    group_ids = [
        g.id
        for g in db.query(SecurityGroup)
        .filter(SecurityGroup.app_name == APP_NAME)
        .all()
        if verb in (g.permissions or "").split(",")
    ]

    user_ids: set[UUID] = set()
    if group_ids:
        rows = (
            db.query(UserGroup.user_id)
            .join(User, User.id == UserGroup.user_id)
            .filter(
                UserGroup.group_id.in_(group_ids),
                User.company_id == company_id,
            )
            .all()
        )
        user_ids.update(row[0] for row in rows)

    admins = (
        db.query(User.id)
        .filter(User.company_id == company_id, User.is_admin.is_(True))
        .all()
    )
    user_ids.update(row[0] for row in admins)
    return user_ids


def resolve_recipient_emails(
    db: Session, *, company_id: UUID, verb: str = ALARM_RECIPIENT_VERB
) -> list[str]:
    user_ids = resolve_recipient_ids(db, company_id=company_id, verb=verb)
    if not user_ids:
        return []
    rows = (
        db.query(User.email).filter(User.id.in_(user_ids), User.email.isnot(None)).all()
    )
    return [row[0] for row in rows if row[0]]


#: Key under which queued notifications live on ``Session.info``. Scoped to the
#: session object, so two concurrent requests or workers never see each other's.
_OUTBOX_KEY = "environmental_notification_outbox"


@dataclass(frozen=True)
class _Pending:
    """One resolved notification, waiting for its transaction to commit."""

    company_id: UUID
    subject: str
    html_body: str
    emails: tuple[str, ...]
    user_ids: tuple[UUID, ...]
    event_type: str
    event_payload: dict = field(compare=False)
    #: False for a digest or in-app-only notification: the SSE push still
    #: happens, the email does not.
    send_email: bool = True
    #: Whether this may draw on the reserved critical slice of the budget.
    critical: bool = False


def dispatch(
    db: Session,
    *,
    company_id: UUID,
    subject: str,
    html_body: str,
    event_type: str,
    event_payload: dict,
    channel: Channel = Channel.email_immediate,
    digest_headline: str | None = None,
    digest_detail: str = "",
    critical: bool = False,
) -> int:
    """Queue a notification to every recipient, to be sent once ``db`` commits.

    Returns how many people *will* be reached, which the caller records on the
    alarm as ``notification_count`` — the auditable "how many times did we
    actually tell somebody", which the legacy could not answer at all.
    Recipients are resolved here rather than at send time so that number
    describes the moment the alarm was raised.

    ``channel`` decides whether the email is sent now, folded into the digest,
    or skipped. **The SSE push happens either way**, so the count stays honest:
    it reports people notified, not emails sent. A reader of
    ``notification_count`` is asking "was anybody told", and over SSE they were.

    The send itself is deferred to ``after_commit``. ``evaluate()`` runs inside
    the poll's transaction and only ``flush()``es, so sending here would mean a
    failed commit left an excursion email on the broker announcing an alarm row
    that no longer exists — low probability, high confusion, and exactly the
    kind of thing an auditor finds rather than an engineer.

    The digest line is queued here too and *not* on the outbox, because it is
    not tied to the transaction: Redis has no rollback, and a digest line about
    an alarm that vanished is a cosmetic wrong, whereas missing one about an
    alarm that survived is a monitoring gap. Erring toward the cosmetic.

    Never raises: an alarm that fails to notify must still be recorded.
    """
    # Before the recipient check: a subscribed channel hears about the alarm
    # even when nobody holds the email-recipient verb.
    _post_to_synapse(
        db, company_id=company_id, subject=subject, event_payload=event_payload
    )
    user_ids = resolve_recipient_ids(db, company_id=company_id)
    if not user_ids:
        logger.warning(
            "environmental: no alarm recipients for company %s — grant the "
            "'%s' verb to somebody, or alarms will only be visible in-app",
            company_id,
            ALARM_RECIPIENT_VERB,
        )
        return 0

    if channel is Channel.digest:
        queue_digest(
            company_id,
            headline=digest_headline or subject,
            detail=digest_detail,
            severity="critical" if critical else "info",
        )

    emails: list[str] = []
    if channel is Channel.email_immediate:
        emails = sorted(
            {
                row[0]
                for row in db.query(User.email)
                .filter(User.id.in_(user_ids), User.email.isnot(None))
                .all()
                if row[0]
            }
        )

    db.info.setdefault(_OUTBOX_KEY, []).append(
        _Pending(
            company_id=company_id,
            subject=subject,
            html_body=html_body,
            emails=tuple(emails),
            user_ids=tuple(user_ids),
            event_type=event_type,
            event_payload=event_payload,
            send_email=channel is Channel.email_immediate,
            critical=critical,
        )
    )
    return len(user_ids)


def _deliver(pending: _Pending) -> None:
    """Hand one queued notification to its two out-of-band channels.

    A swallowed send is logged at ERROR and nothing else happens — there is no
    error-reporting integration in this codebase today, so "logged at ERROR"
    means "in the worker's container logs". Said plainly because the alternative
    is a comment promising an alert that does not exist, and an alarm nobody
    received is exactly the thing this module is supposed to make impossible.

    The SSE push is unconditional and happens first. Email is rationed and may
    not happen at all — so doing the free, unlimited channel before the one
    that can be refused means a budget exhaustion never costs the in-app
    notification too.
    """
    for user_id in pending.user_ids:
        # publish_to_user is already best-effort and never raises.
        publish_to_user(user_id, pending.event_type, pending.event_payload)

    if not pending.send_email or not pending.emails:
        return

    # One claim for the notification, not one per recipient. The budget is a
    # guard against *event* storms; splitting it per recipient would make the
    # effective ceiling depend on how many admins a company happens to have.
    if not claim_email_budget(pending.company_id, critical=pending.critical):
        return

    for email in pending.emails:
        try:
            send_email_task.delay(
                email,
                pending.subject,
                pending.html_body,
                category=ENVIRONMENTAL_ALARMS,
                company_id=str(pending.company_id),
            )
        except Exception:  # noqa: BLE001
            logger.exception("environmental: could not queue alarm email to %s", email)


@event.listens_for(Session, "after_commit")
def _release_outbox(session: Session) -> None:
    """Send what the committed transaction queued.

    Registered on the ``Session`` class, following ``chatter/tracking.py``. It
    is a no-op for every session that never queued anything, which is almost
    all of them.

    Deliberately swallows: the transaction has already committed and raising
    here cannot undo it. A notification that could not be handed over is an
    ERROR in the log, not a failed poll that gets retried and re-ingests rows
    it already has.
    """
    pending = session.info.pop(_OUTBOX_KEY, None)
    if not pending:
        return
    for item in pending:
        try:
            _deliver(item)
        except Exception:  # noqa: BLE001
            logger.exception(
                "environmental: could not deliver a queued alarm notification"
            )


@event.listens_for(Session, "after_soft_rollback")
def _discard_outbox(session: Session, previous_transaction) -> None:
    """Drop what a rolled-back transaction queued.

    ``after_soft_rollback`` rather than ``after_rollback`` because it fires for
    rollbacks that never reached the DBAPI too — a failed flush inside the poll
    is one of those, and its alarm rows are just as gone.
    """
    pending = session.info.pop(_OUTBOX_KEY, None)
    if pending:
        logger.warning(
            "environmental: discarded %s queued alarm notification(s) — the "
            "transaction that recorded them rolled back",
            len(pending),
        )


# ── Digest ────────────────────────────────────────────────────────────────


def _render_digest(entries: list[dict], *, company_id: UUID) -> tuple[str, str]:
    """Subject and body for one digest email.

    Grouped by headline rather than listed chronologically, because the whole
    point is to make a fleet-wide cause *look* like one: eleven lines reading
    "Logger offline" collapse to "Logger offline — 11 devices", which is both
    shorter and the actual diagnosis. A chronological list of eleven would be
    the flood again, merely stapled together.
    """
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        grouped.setdefault(entry.get("headline", "Event"), []).append(entry)

    critical = sum(1 for entry in entries if entry.get("severity") == "critical")
    prefix = "[ENVIRONMENTAL]" if not critical else "[ENVIRONMENTAL — ACTION]"
    subject = f"{prefix} {len(entries)} event(s) in the last window"

    rows: list[str] = []
    shown = 0
    for headline, group in sorted(
        grouped.items(), key=lambda kv: len(kv[1]), reverse=True
    ):
        if shown >= _DIGEST_MAX_LINES:
            break
        count = f" — {len(group)} devices" if len(group) > 1 else ""
        details = [e.get("detail", "") for e in group if e.get("detail")]
        # Show every detail for a small group; for a large one the count is the
        # information and forty serial numbers are not.
        detail_html = (
            f"<div style='color:#555;font-size:12px'>{'; '.join(details[:8])}"
            f"{' …' if len(details) > 8 else ''}</div>"
            if details
            else ""
        )
        rows.append(
            f"<li style='margin-bottom:8px'><strong>{headline}</strong>{count}"
            f"{detail_html}</li>"
        )
        shown += 1

    omitted = len(grouped) - shown
    tail = (
        f"<p>…and {omitted} further event type(s). Open Environmental → Alarms "
        f"for the full list.</p>"
        if omitted > 0
        else ""
    )

    body = (
        f"<p>{len(entries)} environmental event(s) were recorded since the last "
        f"summary.</p>"
        f"<ul>{''.join(rows)}</ul>"
        f"{tail}"
        f"<p style='color:#777;font-size:12px'>This is a periodic summary. "
        f"Critical excursions are sent immediately and separately; everything "
        f"here is also on the Alarms page, which is always complete.</p>"
    )
    return subject, body


def flush_digest(db: Session, *, company_id: UUID) -> dict:
    """Drain one company's pending digest and send it as a single email.

    Drained with ``LRANGE`` + ``LTRIM`` against the length actually read, so
    anything queued between the two calls survives into the next window rather
    than being discarded by a blind ``DELETE``.

    Returns a summary rather than raising: this runs from a beat task across
    every tenant, and one company's Redis hiccup must not stop the rest.
    """
    key = _DIGEST_KEY.format(company_id=company_id)
    try:
        redis = get_redis()
        raw = redis.lrange(key, 0, -1)
        if not raw:
            return {"events": 0, "sent": False}
        # Trim exactly what we read. A plain delete would drop events that
        # arrived in the microseconds between the read and the trim — rare, and
        # exactly the kind of loss nobody would ever reproduce.
        redis.ltrim(key, len(raw), -1)
    except Exception:  # noqa: BLE001
        logger.warning(
            "environmental: could not read the digest queue for company %s",
            company_id,
        )
        return {"events": 0, "sent": False, "error": "redis"}

    entries: list[dict] = []
    for item in raw:
        try:
            entries.append(json.loads(item))
        except (TypeError, ValueError):
            continue
    if not entries:
        return {"events": 0, "sent": False}

    emails = sorted(set(resolve_recipient_emails(db, company_id=company_id)))
    if not emails:
        logger.warning(
            "environmental: %s digest event(s) for company %s with no "
            "recipients — grant the '%s' verb to somebody",
            len(entries),
            company_id,
            ALARM_RECIPIENT_VERB,
        )
        return {"events": len(entries), "sent": False}

    # The digest is the thing that *replaces* a flood, so it is never allowed to
    # be the thing that gets budget-refused while the flood would have gone
    # through. It claims a slot like anything else, but as non-critical — one
    # email an hour cannot plausibly exhaust a 30/day budget on its own.
    if not claim_email_budget(company_id, critical=False):
        logger.warning(
            "environmental: digest for company %s suppressed by the daily "
            "budget (%s event(s) still visible on the Alarms page)",
            company_id,
            len(entries),
        )
        return {"events": len(entries), "sent": False, "budget": "exhausted"}

    subject, body = _render_digest(entries, company_id=company_id)
    for email in emails:
        try:
            send_email_task.delay(
                email,
                subject,
                body,
                category=ENVIRONMENTAL_ALARMS,
                company_id=str(company_id),
            )
        except Exception:  # noqa: BLE001
            logger.exception("environmental: could not queue digest to %s", email)

    return {"events": len(entries), "sent": True, "recipients": len(emails)}
