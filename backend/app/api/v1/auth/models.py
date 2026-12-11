from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from core.model import BaseModel, CoreModel

from .audit import AuthEvent  # noqa: F401 — register with Base.metadata


class RefreshToken(BaseModel):
    __tablename__ = "refresh_tokens"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token = Column(String, unique=True, index=True, nullable=False)
    revoked = Column(Boolean, default=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True))
    ip_address = Column(
        String(45), nullable=False, index=True, server_default="unknown"
    )
    # Persistent per-browser-profile id sent by the client (localStorage,
    # shared across tabs of one browser). NULL = pre-rollout token, always
    # treated as "a different device" so it gets revoked exactly once.
    device_id = Column(String(36), nullable=True, index=True)
    # Set only when THIS row is revoked by its own rotation (refresh reuse),
    # pointing at the row it was rotated into — distinguishes "revoked
    # because a sibling tab on the same device rotated it" (has a value)
    # from "revoked because a different device kicked the session" (NULL).
    rotated_to_id = Column(
        UUID(as_uuid=True),
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The session this row belongs to, carried across every rotation: when
    # the user signed in (SESSION_MAX_HOURS counts from here) and when a
    # person last used it (POST /auth/activity; SESSION_IDLE_TIMEOUT_MINUTES
    # counts from here). The timer refresh is not activity, so it never moves
    # last_activity_at.
    session_started_at = Column(DateTime(timezone=True), nullable=True)
    last_activity_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self):
        return f"<RefreshToken(user_id={self.user_id}, ip={self.ip_address}, revoked={self.revoked})>"


class LoginChallenge(CoreModel):
    """One pending email-OTP login: created when the password checks out,
    consumed when the emailed code is confirmed (LOGIN_OTP_ENABLED).

    The challenge id is what ties step 2 to step 1 — confirming needs this id
    plus the code, so the code alone (or an email address) is not enough. Codes
    are stored hashed, expire, are single-use, and a challenge is burned after
    too many wrong guesses. Not tenant-scoped: it exists before a session does.
    """

    __tablename__ = "login_challenges"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    otp_hash = Column(String, nullable=False)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    resend_count = Column(Integer, nullable=False, default=0, server_default="0")
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    last_sent_at = Column(DateTime(timezone=True), nullable=False)
    # Set when the challenge stops being usable: confirmed, burned by wrong
    # guesses, or superseded by a newer login. Never reused after that.
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    ip_address = Column(String(45), nullable=True)
    device_id = Column(String(36), nullable=True)


class TrustedDevice(CoreModel):
    """A browser the user chose to trust after a correct sign-in code: logins
    from it skip the code step until `expires_at`.

    The browser holds a long random token in an HttpOnly cookie; only its
    SHA-256 lives here, so a database leak yields nothing a browser could
    present. One row per browser, many per user. Never fingerprinting — the
    cookie alone decides. See auth/trusted_devices.py.
    """

    __tablename__ = "trusted_devices"

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    # Display-only ("Chrome on Windows"), derived from the User-Agent when trust
    # was granted. Never used to decide anything.
    label = Column(String(120), nullable=True)
    ip_address = Column(String(45), nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    last_used_ip = Column(String(45), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)


class SessionSettings(BaseModel):
    """Session limits an administrator set on Settings → Technical → Session
    Management, one row per company (auth/session_settings.py).

    A NULL column follows this stack's environment value (core/config.py
    SESSION_*), so no row means the environment decides everything and
    putting a field back to its default stores NULL again. 0 = off for the
    idle timeout and the maximum session, as in the environment. The check
    constraints are the page's bounds (auth/schemas.py SESSION_*).
    """

    __tablename__ = "session_settings"

    idle_timeout_minutes = Column(Integer, nullable=True)
    idle_warning_seconds = Column(Integer, nullable=True)
    max_session_hours = Column(Integer, nullable=True)
    updated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_session_settings_company"),
        CheckConstraint(
            "idle_timeout_minutes IS NULL OR idle_timeout_minutes = 0 "
            "OR idle_timeout_minutes BETWEEN 5 AND 1440",
            name="ck_session_settings_idle",
        ),
        CheckConstraint(
            "idle_warning_seconds IS NULL OR idle_warning_seconds BETWEEN 10 AND 600",
            name="ck_session_settings_warning",
        ),
        CheckConstraint(
            "max_session_hours IS NULL OR max_session_hours = 0 "
            "OR max_session_hours BETWEEN 1 AND 720",
            name="ck_session_settings_max",
        ),
    )
