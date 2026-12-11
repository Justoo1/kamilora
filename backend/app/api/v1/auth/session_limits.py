"""Idle timeout and maximum session length.

Set per company on Settings → Technical → Session Management
(``session_settings``); a figure not set there follows this stack's
environment value (core/config.py):

- ``SESSION_IDLE_TIMEOUT_MINUTES``: no keyboard, mouse or touch in any tab
  for this long and the session ends. The browser counts the activity, shows
  a countdown and signs out on the minute; it tells the server about activity
  through ``POST /auth/activity``, at most once a minute. The server is the
  backstop: it refuses to renew a session whose ``last_activity_at`` is older
  than the limit (plus ``IDLE_GRACE``), so a closed, asleep or tampered
  browser cannot keep one alive.
- ``SESSION_MAX_HOURS``: the session ends this long after sign-in whatever
  the activity. Carried in every access token as the ``sxp`` claim, refused
  by ``verify_token`` on every request once past, and by the refresh.

0 turns either off. ``SessionPolicy`` is the set in force for one company,
resolved on every sign-in, renewal and activity ping (one indexed row read,
no cache), so a change on the page applies at each session's next renewal.
The environment is read at call time, not import time, so a test can change
it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config

from ..users.models import User
from .models import SessionSettings

# How far the server's idea of "last activity" may trail the browser's: the
# browser pings at most once a minute while someone is working, and clocks
# drift. The browser signs out on the exact minute; the server only steps in
# when the browser did not, so it waits this long past the limit.
IDLE_GRACE = timedelta(minutes=2)

IDLE_CODE = "session_idle"
MAX_AGE_CODE = "session_max_age"

# The columns of session_settings, in the order the page shows them.
FIELDS = ("idle_timeout_minutes", "idle_warning_seconds", "max_session_hours")


@dataclass(frozen=True)
class SessionPolicy:
    idle_timeout_minutes: int
    idle_warning_seconds: int
    max_hours: int

    @property
    def idle(self) -> timedelta | None:
        minutes = self.idle_timeout_minutes
        return timedelta(minutes=minutes) if minutes > 0 else None

    @property
    def max_age(self) -> timedelta | None:
        hours = self.max_hours
        return timedelta(hours=hours) if hours > 0 else None


def environment_policy() -> SessionPolicy:
    return SessionPolicy(
        idle_timeout_minutes=config.SESSION_IDLE_TIMEOUT_MINUTES,
        idle_warning_seconds=config.SESSION_IDLE_WARNING_SECONDS,
        max_hours=config.SESSION_MAX_HOURS,
    )


def policy_from(stored: dict[str, int | None], *, clamp: bool = True) -> SessionPolicy:
    """``stored`` (session_settings values, None = not set) over the
    environment."""
    env = environment_policy()

    def pick(field: str, fallback: int) -> int:
        value = stored.get(field)
        return fallback if value is None else value

    idle = pick("idle_timeout_minutes", env.idle_timeout_minutes)
    warning = pick("idle_warning_seconds", env.idle_warning_seconds)
    max_hours = pick("max_session_hours", env.max_hours)
    if clamp and idle > 0 and warning >= idle * 60:
        # The page refuses this pair, so it only arises when the environment
        # changed under a value saved on the page (a shorter default timeout
        # than a saved warning). Keep the countdown inside the timeout rather
        # than open it the moment someone stops typing.
        warning = idle * 60 // 2
    return SessionPolicy(idle, warning, max_hours)


def policy_for_company(db: Session, company_id: UUID | None) -> SessionPolicy:
    if company_id is None:
        return environment_policy()
    row = (
        db.query(SessionSettings)
        .filter(SessionSettings.company_id == company_id)
        .first()
    )
    if row is None:
        return environment_policy()
    return policy_from({field: getattr(row, field) for field in FIELDS})


def policy_for_user(db: Session, user_id: UUID) -> SessionPolicy:
    """The limits for ``user_id``'s company; a user with no company follows
    the environment."""
    company_id = db.query(User.company_id).filter(User.id == user_id).scalar()
    return policy_for_company(db, company_id)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def session_start(token, now: datetime) -> datetime:
    """When the session ``token`` belongs to began. A row written before the
    stamps existed falls back to its own creation time."""
    value = token.session_started_at or token.created_at
    return _aware(value) if value is not None else now


def last_activity(token, now: datetime) -> datetime:
    value = token.last_activity_at or token.created_at
    return _aware(value) if value is not None else now


def session_expires_at(started: datetime, policy: SessionPolicy) -> datetime | None:
    """When a session that began at ``started`` must end, or None when there
    is no maximum."""
    limit = policy.max_age
    return _aware(started) + limit if limit is not None else None


def limit_reached(token, now: datetime, policy: SessionPolicy) -> str | None:
    """``MAX_AGE_CODE`` or ``IDLE_CODE`` when the session is over, else None.
    The maximum is checked first: it is the stricter, unarguable one."""
    expires = session_expires_at(session_start(token, now), policy)
    if expires is not None and now >= expires:
        return MAX_AGE_CODE
    idle = policy.idle
    if idle is not None and now - last_activity(token, now) >= idle + IDLE_GRACE:
        return IDLE_CODE
    return None


def refusal_detail(code: str, policy: SessionPolicy | None = None) -> dict:
    """The 401 body for a session that hit a limit; the frontend keys its
    sign-out message on ``code`` (and words it itself). Without ``policy``
    (``verify_token`` reads no database) the message names no figure."""
    if code == MAX_AGE_CODE:
        limit = f"{policy.max_hours}-hour limit" if policy else "time limit"
        message = f"Your session reached its {limit}. Please log in again."
    else:
        after = (
            f"{policy.idle_timeout_minutes} minutes of inactivity"
            if policy
            else "a period of inactivity"
        )
        message = f"You were signed out after {after}. Please log in again."
    return {"code": code, "message": message}
