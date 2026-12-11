"""Auth event logging for security auditing (AUTH-11)."""

import enum
import uuid

from sqlalchemy import Column, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Session

from core.model import CoreModel


class EventType(str, enum.Enum):
    login_success = "login_success"
    login_failure = "login_failure"
    logout = "logout"
    password_changed = "password_changed"
    password_reset = "password_reset"
    account_activated = "account_activated"
    token_refreshed = "token_refreshed"
    account_locked = "account_locked"
    group_changed = "group_changed"
    admin_bypass = "admin_bypass"
    session_revoked = "session_revoked"
    # A refresh came from a different IP than the session last used. Logged,
    # not refused: Wi-Fi/VPN switches and rotating IPv6 addresses made the old
    # hard IP binding sign people out mid-work.
    session_ip_changed = "session_ip_changed"
    # Email login code (LOGIN_OTP_ENABLED): a code was sent / a wrong one tried.
    otp_sent = "otp_sent"
    otp_failed = "otp_failed"
    # Trusted browsers (skip the sign-in code): granted after a correct code,
    # used on a login that skipped it, revoked by the user/admin/password change.
    trusted_device_added = "trusted_device_added"
    trusted_device_used = "trusted_device_used"
    trusted_device_revoked = "trusted_device_revoked"
    # Session limits (SESSION_IDLE_TIMEOUT_MINUTES / SESSION_MAX_HOURS): the
    # browser signed the user out, or the server refused to renew the session.
    # `detail.source` says which; `detail.idle_minutes` / `session_hours` how long.
    session_idle_timeout = "session_idle_timeout"
    session_max_age = "session_max_age"
    # An administrator changed the session limits on Settings → Technical →
    # Session Management; `detail.changes` lists each field, old → new.
    session_settings_changed = "session_settings_changed"
    # An administrator switched notification emails on or off on Settings →
    # Technical → Email Configuration; `detail.changes` lists each, old → new.
    email_settings_changed = "email_settings_changed"
    # Sign-in refused because the account has an allowed-IP list and the
    # caller's current IP matched none of its entries — unlike
    # session_ip_changed, this one blocks rather than just recording it.
    login_blocked_ip = "login_blocked_ip"
    # An administrator changed a user's allowed sign-in IP addresses/ranges
    # (Settings → Users). `detail.allowed_ips` is the new list.
    ip_allowlist_changed = "ip_allowlist_changed"
    # An administrator changed which apps a user may open from outside their
    # IP list (Settings → Users). `detail.remote_apps` is the new list.
    remote_apps_changed = "remote_apps_changed"


class AuthEvent(CoreModel):
    __tablename__ = "auth_events"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    event_type = Column(Enum(EventType, create_type=False), nullable=False, index=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(Text, nullable=True)
    detail = Column(JSON, nullable=True)


def log_auth_event(
    db: Session,
    event_type: EventType,
    user_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    detail: dict | None = None,
) -> None:
    """Fire-and-forget audit event logging. Does not raise on failure."""
    try:
        event = AuthEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            event_type=event_type,
            ip_address=ip_address,
            user_agent=user_agent,
            detail=detail,
        )
        db.add(event)
        db.flush()
    except Exception:
        db.rollback()
