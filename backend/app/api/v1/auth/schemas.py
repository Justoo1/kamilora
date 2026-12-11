from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from core.security import validate_password_complexity


class ResgisterUserRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def password_complexity(cls, v: str) -> str:
        return validate_password_complexity(v)


class UserVerificationRequest(BaseModel):
    otp: str


class Token(BaseModel):
    """
    Internal token model used by the service layer — carries both tokens.
    Never returned directly to the client; use AccessTokenResponse for API responses.
    """

    access_token: str
    refresh_token: str
    token_type: str
    permissions: dict[str, list[str]] = {}
    new_session_event_id: str | None = None
    # Raw trusted-browser token to set as a cookie (confirm-2fa with
    # trust_device). Cookie only — never part of a response body.
    trusted_device_token: str | None = None


class AccessTokenResponse(BaseModel):
    """
    API response after authentication.
    The refresh_token is NOT included here — it is delivered via an HttpOnly cookie.
    The csrf_token is included so SPAs can store it in memory without reading cookies.
    """

    access_token: str
    token_type: str
    permissions: dict[str, list[str]] = {}
    csrf_token: str | None = None
    new_session_event_id: str | None = None


class TokenData(BaseModel):
    """
    This model represents the data extracted from a JWT token, specifically the user ID.
    """

    user_id: UUID | None = None
    email: EmailStr | None = None

    def get_uuid(self) -> UUID | None:
        if self.user_id:
            return UUID(str(self.user_id))
        return None


class ConfirmOTPRequest(BaseModel):
    """Email verification at signup (/auth/verify-email)."""

    email: EmailStr
    otp: str


class OTPChallengeResponse(BaseModel):
    """/auth/token's 202 reply when LOGIN_OTP_ENABLED: the password was right,
    a code was emailed, and `challenge_id` must accompany it to finish."""

    otp_required: bool = True
    challenge_id: UUID
    email_hint: str
    expires_in: int
    resend_in: int


class ConfirmLoginOTPRequest(BaseModel):
    challenge_id: UUID
    otp: str = Field(min_length=1, max_length=12)
    # "Trust this browser": skip the code on future logins from it.
    trust_device: bool = False


class ResendLoginOTPRequest(BaseModel):
    challenge_id: UUID


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class LogoutReason(BaseModel):
    """Optional body of POST /auth/logout. `idle` / `max_age`: the browser is
    signing the user out at a session limit (auth/session_limits.py), which the
    audit trail records as that event instead of a logout the user chose."""

    reason: Literal["user", "idle", "max_age"] | None = None


class ActivateAccountRequest(BaseModel):
    token: str
    temp_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def new_password_complexity(cls, v: str) -> str:
        return validate_password_complexity(v)


class AuthEventResponse(BaseModel):
    id: UUID
    user_id: UUID | None = None
    event_type: str
    ip_address: str | None = None
    user_agent: str | None = None
    detail: dict | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TrustedDeviceResponse(BaseModel):
    """One of the user's trusted browsers. The token hash is never exposed."""

    id: UUID
    label: str | None = None
    ip_address: str | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None
    expires_at: datetime
    current: bool = False

    model_config = {"from_attributes": True}


# ── Session limits on Settings → Technical → Session Management ─────────────
# Bounds shared with the page (settings/technical/session-management) and the
# session_settings check constraints. 0 = off for the idle timeout and the
# maximum session; the warning goes with the idle timeout and has no off.
SESSION_IDLE_MINUTES = (5, 1440)
SESSION_WARNING_SECONDS = (10, 600)
SESSION_MAX_HOURS = (1, 720)


def _session_bound(
    value: object, label: str, bounds: tuple[int, int], unit: str, *, off: bool
) -> int | None:
    """Runs before pydantic's own int check, so a fraction or text gets this
    field's label ("Idle timeout must be a whole number.") rather than one
    made from the column name."""
    if value is None:
        return None
    whole = isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if isinstance(value, bool) or not whole:
        raise ValueError(f"{label} must be a whole number.")
    value = int(value)
    if off and value == 0:
        return value
    low, high = bounds
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low:,} and {high:,} {unit}.")
    return value


class SessionLimitValues(BaseModel):
    idle_timeout_minutes: int
    idle_warning_seconds: int
    max_session_hours: int


class SessionSettingsResponse(SessionLimitValues):
    """The limits in force for the company (a field not set on the page shows
    the environment value), the environment values themselves, and which
    fields the page has set."""

    defaults: SessionLimitValues
    customized: list[str]
    updated_by_name: str | None = None
    updated_at: datetime | None = None


class SessionSettingsUpdate(BaseModel):
    """Only the fields being changed. A field sent as null goes back to the
    environment default. The rule between fields (the warning shorter than
    the timeout) needs the stored values and is checked in the service."""

    idle_timeout_minutes: int | None = None
    idle_warning_seconds: int | None = None
    max_session_hours: int | None = None

    @field_validator("idle_timeout_minutes", mode="before")
    @classmethod
    def _idle(cls, value: object) -> int | None:
        return _session_bound(
            value, "Idle timeout", SESSION_IDLE_MINUTES, "minutes", off=True
        )

    @field_validator("idle_warning_seconds", mode="before")
    @classmethod
    def _warning(cls, value: object) -> int | None:
        return _session_bound(
            value, "Idle warning", SESSION_WARNING_SECONDS, "seconds", off=False
        )

    @field_validator("max_session_hours", mode="before")
    @classmethod
    def _max(cls, value: object) -> int | None:
        return _session_bound(
            value, "Maximum session", SESSION_MAX_HOURS, "hours", off=True
        )


class SessionSettingsPreview(BaseModel):
    sessions_ending: int
    includes_you: bool
    ends_within_minutes: int
