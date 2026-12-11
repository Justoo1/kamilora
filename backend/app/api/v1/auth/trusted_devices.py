"""Trusted browsers: skip the emailed sign-in code on a browser the user
already verified (LOGIN_OTP_ENABLED).

After a correct code with "Trust this browser" ticked, the browser gets a long
random token in an HttpOnly, Secure, SameSite=Strict cookie scoped to the auth
routes. The database keeps only its SHA-256 — the token is 384 random bits, so
a fast hash is safe and gives an indexed lookup (bcrypt's salt would make that
impossible). A later password login presenting a live token for THE SAME user
skips the code; the password, lockout and active checks always still run.

Kept free of imports from users/ so users/services.py can revoke trust on a
password change without an import cycle.
"""

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from core.config import config

from .audit import EventType, log_auth_event
from .models import TrustedDevice

TRUSTED_DEVICE_COOKIE = "kamilora_trusted_device"
TRUSTED_DEVICE_DAYS = config.TRUSTED_DEVICE_DAYS
TRUSTED_DEVICE_MAX_AGE = TRUSTED_DEVICE_DAYS * 86_400  # seconds


def new_device_token() -> str:
    """384 bits from the OS CSPRNG, URL-safe (64 chars)."""
    return secrets.token_urlsafe(48)


def hash_device_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


_BROWSERS = (
    ("Edge", r"Edg(e|A|iOS)?/"),
    ("Opera", r"OPR/|Opera"),
    ("Firefox", r"Firefox/|FxiOS/"),
    ("Chrome", r"Chrome/|CriOS/"),
    ("Safari", r"Safari/"),
)
_SYSTEMS = (
    ("iPhone", r"iPhone"),
    ("iPad", r"iPad"),
    ("Android", r"Android"),
    ("Windows", r"Windows"),
    ("macOS", r"Mac OS X|Macintosh"),
    ("Linux", r"Linux"),
)


def describe_user_agent(user_agent: str | None) -> str:
    """'Chrome on Windows' — a label for the user's own list, nothing more."""
    ua = user_agent or ""
    browser = next((n for n, rx in _BROWSERS if re.search(rx, ua)), "Browser")
    system = next((n for n, rx in _SYSTEMS if re.search(rx, ua)), None)
    return f"{browser} on {system}" if system else browser


def _active(query):
    now = datetime.now(UTC)
    return query.filter(
        TrustedDevice.revoked_at.is_(None), TrustedDevice.expires_at > now
    )


def register_trusted_device(
    db: Session,
    user_id: uuid.UUID,
    ip_address: str | None,
    user_agent: str | None,
) -> str:
    """Trust this browser for `user_id`; return the raw token for the cookie.
    The caller commits."""
    raw = new_device_token()
    row = TrustedDevice(
        id=uuid.uuid4(),
        user_id=user_id,
        token_hash=hash_device_token(raw),
        label=describe_user_agent(user_agent),
        ip_address=ip_address,
        expires_at=datetime.now(UTC) + timedelta(days=TRUSTED_DEVICE_DAYS),
    )
    db.add(row)
    db.flush()
    log_auth_event(
        db,
        EventType.trusted_device_added,
        user_id,
        ip_address,
        user_agent,
        detail={"device_id": str(row.id), "label": row.label},
    )
    return raw


def find_trusted_device(
    db: Session, user_id: uuid.UUID, raw: str | None
) -> TrustedDevice | None:
    """The live trusted-device row this cookie value proves for `user_id`, or
    None. A token trusted for a different user (a shared browser) is no use."""
    if not raw:
        return None
    return (
        _active(db.query(TrustedDevice))
        .filter(
            TrustedDevice.token_hash == hash_device_token(raw),
            TrustedDevice.user_id == user_id,
        )
        .first()
    )


def is_live_token(db: Session, raw: str | None) -> bool:
    """Whether the cookie still trusts anyone — a dead one is cleared."""
    if not raw:
        return False
    return (
        _active(db.query(TrustedDevice))
        .filter(TrustedDevice.token_hash == hash_device_token(raw))
        .first()
        is not None
    )


def touch_trusted_device(
    db: Session, row: TrustedDevice, ip_address: str | None, user_agent: str | None
) -> None:
    row.last_used_at = datetime.now(UTC)
    row.last_used_ip = ip_address
    log_auth_event(
        db,
        EventType.trusted_device_used,
        row.user_id,
        ip_address,
        user_agent,
        detail={"device_id": str(row.id)},
    )


def list_trusted_devices(db: Session, user_id: uuid.UUID) -> list[TrustedDevice]:
    return (
        _active(db.query(TrustedDevice))
        .filter(TrustedDevice.user_id == user_id)
        .order_by(TrustedDevice.created_at.desc())
        .all()
    )


def revoke_trusted_devices(
    db: Session,
    user_id: uuid.UUID,
    *,
    reason: str,
    device_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
) -> int:
    """Stop trusting one of the user's browsers (`device_id`) or all of them.
    Returns how many were revoked; logs one event when any were. The caller
    commits."""
    query = _active(db.query(TrustedDevice)).filter(TrustedDevice.user_id == user_id)
    if device_id is not None:
        query = query.filter(TrustedDevice.id == device_id)
    rows = query.all()
    if not rows:
        return 0
    now = datetime.now(UTC)
    for row in rows:
        row.revoked_at = now
    log_auth_event(
        db,
        EventType.trusted_device_revoked,
        user_id,
        detail={
            "reason": reason,
            "count": len(rows),
            "device_ids": [str(r.id) for r in rows],
            "actor_id": str(actor_id) if actor_id else None,
        },
    )
    db.flush()
    return len(rows)
