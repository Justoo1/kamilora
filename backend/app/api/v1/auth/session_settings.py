"""Session limits an administrator sets on Settings → Technical → Session
Management (idle timeout, idle warning, maximum session).

One ``SessionSettings`` row per company. A NULL column follows this stack's
environment value (core/config.py ``SESSION_*``), so a fresh stack behaves as
configured and putting a field back to its default stores NULL again. What the
server enforces and what the browser counts down both come from
``session_limits.policy_for_*``, which lays the row over the environment.

A change reaches every signed-in browser at its next token renewal (the server
re-reads the policy on each renewal, the browser re-reads it after one), so it
is live everywhere within one access-token lifetime, with no restart.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config
from core.db import safe_commit
from core.validators import field_error

from ..users.models import User
from . import models, schemas, session_limits
from .audit import EventType, log_auth_event

FIELDS = session_limits.FIELDS

LABELS = {
    "idle_timeout_minutes": "Idle timeout",
    "idle_warning_seconds": "Idle warning",
    "max_session_hours": "Maximum session",
}

_UNITS = {
    "idle_timeout_minutes": ("minute", "minutes"),
    "idle_warning_seconds": ("second", "seconds"),
    "max_session_hours": ("hour", "hours"),
}

# Fields where 0 means "off" (the warning has no off: it goes with the timeout).
_SWITCHABLE = {"idle_timeout_minutes", "max_session_hours"}


def _row(db: Session, company_id: UUID) -> models.SessionSettings | None:
    return (
        db.query(models.SessionSettings)
        .filter(models.SessionSettings.company_id == company_id)
        .first()
    )


def _stored(row: models.SessionSettings | None) -> dict[str, int | None]:
    return {f: (getattr(row, f) if row is not None else None) for f in FIELDS}


def _values(policy: session_limits.SessionPolicy) -> dict[str, int]:
    return {
        "idle_timeout_minutes": policy.idle_timeout_minutes,
        "idle_warning_seconds": policy.idle_warning_seconds,
        "max_session_hours": policy.max_hours,
    }


def _describe(field: str, value: int, *, is_default: bool) -> str:
    """Readable value for the audit trail: "30 minutes", "Off", "60 seconds
    (default)"."""
    if field in _SWITCHABLE and value == 0:
        text = "Off"
    else:
        one, many = _UNITS[field]
        text = f"{value:,} {one if value == 1 else many}"
    return f"{text} (default)" if is_default else text


def _display_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile and profile.full_name else None) or user.email


def get_session_settings(
    db: Session, *, company_id: UUID
) -> schemas.SessionSettingsResponse:
    row = _row(db, company_id)
    stored = _stored(row)
    effective = _values(session_limits.policy_from(stored))
    defaults = _values(session_limits.environment_policy())
    updated_by = (
        db.query(User).filter(User.id == row.updated_by_id).first()
        if row is not None and row.updated_by_id is not None
        else None
    )
    return schemas.SessionSettingsResponse(
        **effective,
        defaults=schemas.SessionLimitValues(**defaults),
        customized=[f for f in FIELDS if stored[f] is not None],
        updated_by_name=_display_name(updated_by),
        updated_at=row.updated_at if row is not None and row.updated_by_id else None,
    )


def _merge(
    stored: dict[str, int | None], payload: schemas.SessionSettingsUpdate
) -> dict[str, int | None]:
    """The stored values after ``payload``: a field sent as null goes back to
    the environment default; a field not sent is left as it is."""
    merged = dict(stored)
    for field in payload.model_fields_set & set(FIELDS):
        merged[field] = getattr(payload, field)
    return merged


def _check(merged: dict[str, int | None]) -> session_limits.SessionPolicy:
    """The policy ``merged`` would give, refused when it cannot work. Single
    fields are bounded by the schema; this is the rule between them, checked
    on the values that would apply (a default included)."""
    policy = session_limits.policy_from(merged, clamp=False)
    if (
        policy.idle_timeout_minutes > 0
        and policy.idle_warning_seconds >= policy.idle_timeout_minutes * 60
    ):
        raise field_error(
            "idle_warning_seconds",
            "Idle warning must be shorter than the idle timeout.",
        )
    return policy


def preview_session_settings(
    db: Session,
    *,
    company_id: UUID,
    payload: schemas.SessionSettingsUpdate,
    actor_id: UUID,
) -> schemas.SessionSettingsPreview:
    """How many signed-in sessions the change would end: live sessions the
    current limits allow and the new ones do not. They end at their next
    renewal, so within one access-token lifetime."""
    stored = _stored(_row(db, company_id))
    current = session_limits.policy_from(stored)
    proposed = _check(_merge(stored, payload))
    now = datetime.now(UTC)
    live = (
        db.query(models.RefreshToken)
        .join(User, User.id == models.RefreshToken.user_id)
        .filter(
            User.company_id == company_id,
            models.RefreshToken.revoked.isnot(True),
            models.RefreshToken.expires_at > now,
        )
        .all()
    )
    ending = [
        t
        for t in live
        if session_limits.limit_reached(t, now, proposed)
        and not session_limits.limit_reached(t, now, current)
    ]
    return schemas.SessionSettingsPreview(
        sessions_ending=len(ending),
        includes_you=any(t.user_id == actor_id for t in ending),
        ends_within_minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES,
    )


def update_session_settings(
    db: Session,
    *,
    company_id: UUID,
    payload: schemas.SessionSettingsUpdate,
    actor_id: UUID,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> schemas.SessionSettingsResponse:
    row = _row(db, company_id)
    stored = _stored(row)
    merged = _merge(stored, payload)
    _check(merged)
    if merged == stored:
        return get_session_settings(db, company_id=company_id)

    before = _values(session_limits.policy_from(stored))
    after = _values(session_limits.policy_from(merged))
    changes = [
        {
            "field": LABELS[f],
            "from": _describe(f, before[f], is_default=stored[f] is None),
            "to": _describe(f, after[f], is_default=merged[f] is None),
        }
        for f in FIELDS
        if stored[f] != merged[f]
    ]

    if row is None:
        row = models.SessionSettings(company_id=company_id)
        db.add(row)
    for field in FIELDS:
        setattr(row, field, merged[field])
    row.updated_by_id = actor_id
    log_auth_event(
        db,
        EventType.session_settings_changed,
        user_id=actor_id,
        ip_address=ip_address,
        user_agent=user_agent,
        detail={"changes": changes},
    )
    safe_commit(db)
    return get_session_settings(db, company_id=company_id)
