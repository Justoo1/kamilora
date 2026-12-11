"""Adapter: route SOP event notifications through the chatter/synapse stack.

Replaces the bespoke ``notifications.notify()``. Each SOP event posts an
internal *note* to the relevant record's chatter thread, **@mentioning** the
target recipients. A mention creates a ``MessageNotification`` per user —
surfacing in the Synapse inbox (``GET /synapse/inbox``) and pushed live over
Synapse SSE. This mirrors Odoo's ``message_post``.

Authorship follows the HR module's convention (and Odoo's): events triggered
by a person pass that person's id as ``author_id`` so the inbox shows *who*
acted ("approved by Jane"), while actor-less events (cron reminders) pass
``None`` and render as "System". These are Odoo ``message_notify`` semantics,
not ``message_post``: the author is displayed but ``auto_follow=False`` —
acting on a record must NOT subscribe the actor to its thread, or e.g. a
document owner-transfer would leak the transferring admin into every future
"New SOP to read" follower fan-out on that document.

Chatter still excludes the author from the fan-out — actors are not notified
of their own actions (Odoo parity). Sites whose recipient may BE the actor
must stay system-authored or the notification is silently suppressed: the
reading-assignment fan-out (a compliance obligation, not an echo of the
approve click) and the unlinked-employee admin alert.

``post_message`` calls ``safe_commit`` internally, so call this only after the
business-state writes for the operation are already staged.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.chatter.schemas import MessageCreate, MessageType
from api.v1.chatter.services import post_message
from api.v1.users.models import User


def user_display_name(user: User | None, *, fallback: str = "an unknown user") -> str:
    """The name a human reader recognizes — full name if the profile has one,
    else the email, matching the `full_name || email` convention used by
    Chatter/Synapse authorship. Never a raw email-only readout when a name
    is on file."""
    if user is None:
        return fallback
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile else None) or user.email


def sop_record(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    subject: str,
    mention: Iterable[UUID] = (),
    body: str | None = None,
    author_id: UUID | None = None,
) -> None:
    """Record a note on a thread, notifying anyone in ``mention`` if present.

    The difference from :func:`sop_notify` is that this NEVER no-ops. sop_notify
    drops the whole message when it has nobody to ping, which is right for an
    event ping and wrong for an audit record: a withdrawn reading or a skipped
    assignment has to leave a trace on the thread even in a tenant with no SOP
    administrator to address it to. Losing the record because no one was
    listening is exactly the failure a compliance trail exists to prevent.
    """
    recipients = [uid for uid in dict.fromkeys(mention) if uid is not None]
    text = subject if not body else f"{subject}\n\n{body}"
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=author_id,
        auto_follow=False,
        is_system=True,  # written by SOP Tracker, never deletable (CB-26)
        data=MessageCreate(
            body=text,
            message_type=MessageType.note,
            is_internal=True,
            mentioned_user_ids=recipients,
        ),
    )


def sop_notify(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    subject: str,
    mention: Iterable[UUID],
    body: str | None = None,
    author_id: UUID | None = None,
) -> None:
    """Post a note to ``res_model``/``res_id`` mentioning ``mention``.

    ``author_id`` is the acting user for human-triggered events (their name
    shows in the inbox; they are excluded from the fan-out) or ``None`` for
    system events. No-op if there are no recipients (matches the old notify()
    contract, which always addressed at least one user).
    """
    recipients = [uid for uid in dict.fromkeys(mention) if uid is not None]
    if not recipients:
        return
    text = subject if not body else f"{subject}\n\n{body}"
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=author_id,
        auto_follow=False,  # event ping, not a comment — don't subscribe the actor
        is_system=True,  # written by SOP Tracker, never deletable (CB-26)
        data=MessageCreate(
            body=text,
            message_type=MessageType.note,
            is_internal=True,
            mentioned_user_ids=recipients,
        ),
    )
