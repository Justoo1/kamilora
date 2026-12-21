import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from jwt import PyJWKClient
from sqlalchemy import or_
from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.security_groups.services import assign_default_groups_to_user
from api.v1.users import models as user_models
from core.cache import publish_session_revoked
from core.config import config
from core.db import get_db, safe_commit
from core.email_settings import AUTH
from core.email_templates import login_otp_email, otp_email
from core.internal_calls import is_internal_request
from core.security import (
    confirm_activation_token,
    create_new_user_secret,
    encrypt_secret,
    generate_fingerprint,
    generate_otp,
    hash_password,
    verify_otp,
    verify_password,
)
from core.utils import check_user_exist, find_user_by_email

from ..users.models import User
from ..users.services import create_user_profile, get_user_by_email
from . import models, remote_access, schemas, session_limits
from .audit import EventType, log_auth_event
from .trusted_devices import (
    find_trusted_device,
    register_trusted_device,
    touch_trusted_device,
)

SECRET_KEY = config.SECRET_KEY
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = config.ACCESS_TOKEN_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS = config.REFRESH_TOKEN_EXPIRE_DAYS

MAX_FAILED_ATTEMPTS = 5
# Single-session enforcement: any new login revokes all prior sessions.
# Constant kept for backwards reference in tests/docs but is no longer read.
MAX_ACTIVE_SESSIONS = 1
# Rotation-race grace window: a sibling tab on the SAME device that presents
# the immediately-prior refresh token (because it read the shared cookie
# just before a sibling tab's own refresh rotated it) is re-issued the
# current valid pair instead of being told the session was revoked. Kept
# tight so a genuinely stale/reused token past this window still trips the
# normal reuse-detection behavior.
ROTATION_GRACE_SECONDS = 10

AZURE_AUTHORITY = "https://login.microsoftonline.com"
_sso_serializer = URLSafeTimedSerializer(config.SECRET_KEY, salt="sso-state")

# fetches token from request header automatically
oauth2_bearer = OAuth2PasswordBearer(tokenUrl="/auth/token")


def create_refresh_token():
    return secrets.token_urlsafe(32)


def _revoke_other_device_sessions(
    db: Session,
    user_id: UUID,
    device_id: str | None,
    new_session_event_id: str | None = None,
    reason: str = "new_login",
) -> tuple[int, list[str]]:
    """Revoke every currently active refresh token for the user that does NOT
    belong to `device_id`, and publish a session_revoked event so any open
    SSE connection for a revoked device forwards it to the kicked browser.

    A device is "this browser profile" (a persistent id the frontend keeps in
    localStorage, shared by every tab of that browser). Tokens with a NULL
    `device_id` (issued before this rollout) always count as "other" — they
    self-heal into a tagged device the next time that tab refreshes, and in
    the meantime behave exactly like the old blanket-revoke-everyone-else.
    If the caller itself has no `device_id` (e.g. a pre-rollout frontend
    build), fall back to the previous blanket behavior entirely, since there
    is nothing to scope against.

    `new_session_event_id` is forwarded into the published payload so the
    initiating tab (which knows the same id from its own response) can ignore
    its own echo.

    `reason` distinguishes a normal login kick ("new_login") from a kick
    triggered by the OLD tab reclaiming back ("reclaim"). The frontend uses
    this to suppress the reclaim option on the second kick and prevent ping-
    pong between tabs.

    Returns `(revoked_count, revoked_device_ids)`. Call this BEFORE inserting
    the new refresh token for the current login so the new token is not
    caught by the query.
    """
    query = db.query(models.RefreshToken).filter(
        models.RefreshToken.user_id == user_id,
        models.RefreshToken.revoked.is_(False),
        models.RefreshToken.expires_at > datetime.now(UTC),
    )
    if device_id is not None:
        query = query.filter(
            or_(
                models.RefreshToken.device_id.is_(None),
                models.RefreshToken.device_id != device_id,
            )
        )
    rows = query.all()
    revoked_device_ids = sorted({r.device_id for r in rows if r.device_id})
    affected = len(rows)
    if affected > 0:
        now = datetime.now(UTC)
        ids = [r.id for r in rows]
        db.query(models.RefreshToken).filter(models.RefreshToken.id.in_(ids)).update(
            {"revoked": True, "revoked_at": now}, synchronize_session=False
        )
        db.flush()
        publish_session_revoked(
            user_id,
            new_session_event_id,
            reason=reason,
            revoked_device_ids=revoked_device_ids,
        )
        log_auth_event(
            db,
            EventType.session_revoked,
            user_id=user_id,
            detail={
                "reason": reason,
                "revoked_count": affected,
                "revoked_device_ids": revoked_device_ids,
            },
        )
    return affected, revoked_device_ids


def authenticate_user(email: str, password: str, db: Session) -> User | bool:
    user = find_user_by_email(db, email)
    if not user:
        return False
    if getattr(user, "sso_only", False):
        return False
    if not user.password:
        return False
    if not verify_password(password, user.password):
        return False
    return user


def _ip_allowed(user: User, ip_address: str) -> bool:
    """True if `user` may sign in from `ip_address`: no IP list (every
    account's default), an address on the list (exact or CIDR range), or —
    from anywhere else — apps available to them from home
    (auth/remote_access.py), which are then all that answers."""
    if not remote_access.is_off_network(user.allowed_ips, ip_address):
        return True
    return bool(user.remote_apps)


def _off_network_detail(user: User, ip_address: str) -> dict | None:
    """The login event's note for a sign-in from outside the user's IP list."""
    if not remote_access.is_off_network(user.allowed_ips, ip_address):
        return None
    return {"off_network": True, "remote_apps": list(user.remote_apps or [])}


def _reject_blocked_ip(
    db: Session, user: User, ip_address: str, user_agent: str | None
) -> None:
    log_auth_event(db, EventType.login_blocked_ip, user.id, ip_address, user_agent)
    safe_commit(db)
    raise HTTPException(
        status_code=403,
        detail="Sign-in is not allowed from this network. Contact your administrator.",
    )


def create_access_token(
    email: str,
    user_id: UUID,
    groups: list[str],
    expires_delta: timedelta | None = None,
    user_agent: str | None = None,
    session_expires_at: datetime | None = None,
) -> str:
    encode = {
        "sub": email,
        "id": str(user_id),
        "exp": datetime.now(UTC)
        + (
            expires_delta
            if expires_delta
            else timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        ),
    }
    if user_agent is not None:
        encode["fpt"] = generate_fingerprint(user_agent)
    # The session's hard end (SESSION_MAX_HOURS, see session_limits.py). The
    # browser schedules its sign-out from it; verify_token refuses past it.
    if session_expires_at is not None:
        encode["sxp"] = int(session_expires_at.timestamp())
    return jwt.encode(encode, SECRET_KEY, algorithm=ALGORITHM)


# ── Internal (AI assistant in-process) access tokens ─────────────────────────
# Minted by the AI assistant's worker for ONE in-process call to a module's own
# route, on behalf of the user the assistant is acting for. Accepted only when
# ``allow_internal=True``, which ``get_current_user`` and the actor-context
# middleware pass solely for requests ``core.internal_calls.is_internal_request``
# recognises (a process-local scope marker + an internal-app-only flag — see
# that module). Layered on top of that:
# - signed with a key DERIVED from SECRET_KEY, never SECRET_KEY itself, so a
#   leaked user token cannot be re-labelled internal and an internal token
#   fails the ordinary decode below on its signature;
# - aud/iss pinned, jti required (it is the AIToolInvocation row's id), no
#   device fingerprint (no browser is involved);
# - TTL capped at 60 s at mint time, and any token whose exp-iat exceeds 120 s
#   is refused at verify time even if correctly signed.
INTERNAL_TOKEN_AUDIENCE = "ai-internal"
INTERNAL_TOKEN_ISSUER = "kamilora-ai-assistant"
INTERNAL_TOKEN_TTL_SECONDS = 60
_INTERNAL_TOKEN_MAX_LIFETIME_SECONDS = 120


def _internal_signing_key() -> str:
    return hmac.new(
        SECRET_KEY.encode(), b"kamilora/ai-internal-access-token/v1", hashlib.sha256
    ).hexdigest()


def create_internal_access_token(
    *,
    user_id: UUID,
    email: str,
    jti: UUID,
    ttl_seconds: int = INTERNAL_TOKEN_TTL_SECONDS,
) -> str:
    if not 0 < ttl_seconds <= INTERNAL_TOKEN_TTL_SECONDS:
        raise ValueError(f"internal token TTL must be 1..{INTERNAL_TOKEN_TTL_SECONDS}s")
    now = datetime.now(UTC)
    payload = {
        "sub": email,
        "id": str(user_id),
        "aud": INTERNAL_TOKEN_AUDIENCE,
        "iss": INTERNAL_TOKEN_ISSUER,
        "jti": str(jti),
        "iat": now,
        "exp": now + timedelta(seconds=ttl_seconds),
    }
    return jwt.encode(payload, _internal_signing_key(), algorithm=ALGORITHM)


def _verify_internal_token(token: str) -> schemas.TokenData:
    payload = jwt.decode(
        token,
        _internal_signing_key(),
        algorithms=[ALGORITHM],
        audience=INTERNAL_TOKEN_AUDIENCE,
        issuer=INTERNAL_TOKEN_ISSUER,
        options={"require": ["exp", "iat", "aud", "iss", "jti", "id"]},
    )
    if payload["exp"] - payload["iat"] > _INTERNAL_TOKEN_MAX_LIFETIME_SECONDS:
        raise jwt.InvalidTokenError("internal token lifetime too long")
    return schemas.TokenData(user_id=UUID(payload["id"]), email=payload.get("sub"))


def verify_token(
    token: str, user_agent: str | None = None, *, allow_internal: bool = False
) -> schemas.TokenData:
    if allow_internal:
        try:
            return _verify_internal_token(token)
        except jwt.PyJWTError:
            pass  # not an internal token — verified as an ordinary one below
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("id")
        email: str = payload.get("sub")

        # Device fingerprint check — only enforced when the token carries an fpt claim.
        # Tokens issued before this feature was deployed (no fpt) are still accepted
        # so existing sessions are not invalidated on rollout.
        token_fpt: str | None = payload.get("fpt")
        if token_fpt is not None:
            current_fpt = generate_fingerprint(user_agent or "")
            if token_fpt != current_fpt:
                raise HTTPException(
                    status_code=401,
                    detail="Device fingerprint mismatch. Please log in again.",
                )

        session_end = payload.get("sxp")
        if (
            isinstance(session_end, int)
            and datetime.now(UTC).timestamp() >= session_end
        ):
            raise HTTPException(
                status_code=401,
                detail=session_limits.refusal_detail(session_limits.MAX_AGE_CODE),
            )

        return schemas.TokenData(user_id=UUID(user_id), email=email)
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError:
        # 401, not the generic 400 below: an expired access token is the one
        # case the frontend answers by refreshing and retrying the request.
        raise HTTPException(
            status_code=401,
            detail={"code": "token_expired", "message": "Access token expired."},
        ) from None
    except Exception:
        raise HTTPException(status_code=400, detail="invalid Token") from None


def register_user(request: schemas.ResgisterUserRequest, db: Session) -> User:
    user = check_user_exist(request.email, db)
    if user:
        raise HTTPException(
            status_code=400, detail="User with this email or username already exists"
        )
    try:
        user_secret = create_new_user_secret()
        hashed_password = hash_password(request.password)
        new_user = User(
            id=uuid4(),
            email=request.email,
            password=hashed_password,
            secret=encrypt_secret(user_secret),
        )
        db.add(new_user)
        safe_commit(db)
        db.refresh(new_user)
        assign_default_groups_to_user(db, new_user)
        # create user profile could be added here
        user_profile_data = {"user_id": new_user.id, "full_name": "", "picture": None}
        create_user_profile(db, user_profile_data)
        # send email verification
        # token = generate_confirmation_token(new_user.email)
        otp = generate_otp(encrypt_secret(user_secret))
        send_email_task.delay(
            new_user.email,
            "Your email verification code",
            otp_email(otp),
            category=AUTH,
        )
        return new_user
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error registering user: {e}")
        raise HTTPException(status_code=400, detail="Failed to register user") from e


def verify_email_otp(email: str, otp: str, db: Session) -> user_models.User | dict:
    user = get_user_by_email(email, db)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    verified = verify_otp(otp, user.secret)
    if verified:
        user.email_verified = True
        user.active = True
        safe_commit(db)
        return user
    else:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")


def user_permission_mapping(user: user_models.User) -> list[str]:
    #  Build permissions map grouped by app
    permissions_map = {}
    for group in user.groups:
        app = group.app_name
        perms = group.permissions.split(",")
        if app not in permissions_map:
            permissions_map[app] = set()
        permissions_map[app].update(perms)
    # Convert sets to lists for JSON
    permissions_map = {k: list(v) for k, v in permissions_map.items()}
    return permissions_map


# Dependency : helper to secure endpoints
# return the current user information based on the token
def get_current_user(
    token: Annotated[str, Depends(oauth2_bearer)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> schemas.TokenData:
    """Verify JWT and return current user data: the school's support
    account instead when an operator's request carries a support ticket
    (``tenants/support.py``)."""
    data = verify_token(
        token,
        request.headers.get("user-agent"),
        allow_internal=is_internal_request(request),
    )
    from api.v1.tenants.support import resolve  # platform level; avoids a cycle

    return resolve(request, data)


def _check_password(
    form_data: OAuth2PasswordRequestForm,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
) -> User:
    """Step 1 of every password login: the account exists, isn't locked, the
    password matches (counting failures towards lockout), and it's verified and
    active. Returns the user; issuing a session is a separate step."""
    confirmed_user = find_user_by_email(db, form_data.username)
    if not confirmed_user:
        raise HTTPException(status_code=400, detail="email does not exist.")
    if confirmed_user.is_locked:
        raise HTTPException(
            status_code=403, detail="Account locked. Contact the Administrator."
        )

    user = authenticate_user(form_data.username, form_data.password, db)

    if not user:
        # Increment failed attempts
        confirmed_user.failed_login_attempts += 1

        if confirmed_user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            confirmed_user.is_locked = True
            confirmed_user.failed_login_attempts = (
                0  # Reset counter so they get fresh tries after lockout
            )
            log_auth_event(
                db, EventType.account_locked, confirmed_user.id, ip_address, user_agent
            )
            safe_commit(db)
            raise HTTPException(
                status_code=403, detail="Too many attempts. Account locked."
            )
        log_auth_event(
            db,
            EventType.login_failure,
            confirmed_user.id,
            ip_address,
            user_agent,
            detail={"attempt": confirmed_user.failed_login_attempts},
        )
        safe_commit(db)
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    # A school's hidden support account is opened by an operator's support
    # ticket only, never signed in to (its password is random anyway).
    if user.is_support:
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    # check email verification
    if not user.email_verified:
        raise HTTPException(status_code=400, detail="Email not verified")
    if not user.active:
        raise HTTPException(status_code=400, detail="User account is inactive")
    if not _ip_allowed(user, ip_address):
        _reject_blocked_ip(db, user, ip_address, user_agent)
    return user


def issue_session(
    user: User,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
    login_detail: dict | None = None,
) -> schemas.Token:
    """Final step of a login: mint the access/refresh pair for `user`, kick
    sessions on other devices, and record the login."""
    new_session_event_id = str(uuid4())
    now = datetime.now(UTC)
    access_token = create_access_token(
        email=user.email,
        user_id=user.id,
        groups=[g.name for g in user.groups],  # Include group names in token
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        session_expires_at=session_limits.session_expires_at(
            now, session_limits.policy_for_company(db, user.company_id)
        ),
    )

    # Single-machine: kick sessions on any OTHER device BEFORE creating the
    # new token; sibling tabs on this same device are left untouched.
    _revoke_other_device_sessions(db, user.id, device_id, new_session_event_id)

    refresh_token = create_refresh_token()
    db_refresh_token = models.RefreshToken(
        user_id=user.id,
        token=refresh_token,
        ip_address=ip_address,
        device_id=device_id,
        expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        session_started_at=now,
        last_activity_at=now,
    )
    db.add(db_refresh_token)
    db.flush()

    db.commit()
    permissions = user_permission_mapping(user)

    # Success! Reset failure tracking and record login time
    user.failed_login_attempts = 0
    user.last_login = datetime.now(UTC)
    off_network = _off_network_detail(user, ip_address)
    if off_network:
        login_detail = {**(login_detail or {}), **off_network}
    log_auth_event(
        db, EventType.login_success, user.id, ip_address, user_agent, login_detail
    )
    db.commit()

    return schemas.Token(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        permissions=permissions,
        new_session_event_id=new_session_event_id,
    )


def login_user(
    form_data: OAuth2PasswordRequestForm,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
) -> schemas.Token:
    """Single-step password login (LOGIN_OTP_ENABLED off)."""
    user = _check_password(form_data, db, ip_address, user_agent)
    return issue_session(user, db, ip_address, user_agent, device_id)


# ── Email OTP login (LOGIN_OTP_ENABLED) ───────────────────────────────────────
# /auth/token checks the password and opens a LoginChallenge; the emailed code
# plus the challenge id are then exchanged for a session at /auth/confirm-2fa.

LOGIN_OTP_DIGITS = 6
LOGIN_OTP_TTL_SECONDS = 300
LOGIN_OTP_MAX_ATTEMPTS = 5
LOGIN_OTP_RESEND_COOLDOWN_SECONDS = 30
LOGIN_OTP_MAX_RESENDS = 3


def _otp_digest(challenge_id: UUID, code: str) -> str:
    """Keyed hash of a code, bound to its challenge so a digest is useless
    anywhere else. HMAC, not bcrypt: the code space is tiny either way, and
    brute force is stopped by the attempt cap, not by hashing cost."""
    return hmac.new(
        SECRET_KEY.encode(), f"login-otp:{challenge_id}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def _new_otp_code() -> str:
    return f"{secrets.randbelow(10**LOGIN_OTP_DIGITS):0{LOGIN_OTP_DIGITS}d}"


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def _send_login_otp(user: User, code: str) -> None:
    send_email_task.delay(
        user.email,
        f"Your {config.APP_NAME} sign-in code",
        login_otp_email(code, LOGIN_OTP_TTL_SECONDS // 60),
        category=AUTH,
    )


def begin_password_login(
    form_data: OAuth2PasswordRequestForm,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
    trusted_device_token: str | None = None,
) -> schemas.Token | schemas.OTPChallengeResponse:
    """Password login with LOGIN_OTP_ENABLED: check the password (lockout,
    verified and active checks always run), then either issue the session
    straight away because this browser is trusted for this user, or email a
    code and return the challenge."""
    user = _check_password(form_data, db, ip_address, user_agent)
    # From outside the user's IP list the emailed code is always asked for:
    # a trusted browser may be a home machine nobody vouched for.
    trusted = (
        None
        if remote_access.is_off_network(user.allowed_ips, ip_address)
        else find_trusted_device(db, user.id, trusted_device_token)
    )
    if trusted is not None:
        touch_trusted_device(db, trusted, ip_address, user_agent)
        return issue_session(
            user,
            db,
            ip_address,
            user_agent,
            device_id,
            login_detail={
                "method": "password_trusted_device",
                "trusted_device_id": str(trusted.id),
            },
        )
    return start_login_challenge(user, db, ip_address, user_agent, device_id)


def start_login_challenge(
    user: User,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
) -> schemas.OTPChallengeResponse:
    """Email a one-time code instead of issuing a session (the password was
    already checked). Any earlier pending challenge for the user stops working,
    so only the latest code is ever valid."""
    now = datetime.now(UTC)
    db.query(models.LoginChallenge).filter(
        models.LoginChallenge.user_id == user.id,
        models.LoginChallenge.consumed_at.is_(None),
    ).update({"consumed_at": now}, synchronize_session=False)

    challenge = models.LoginChallenge(
        id=uuid4(),
        user_id=user.id,
        otp_hash="",
        expires_at=now + timedelta(seconds=LOGIN_OTP_TTL_SECONDS),
        last_sent_at=now,
        ip_address=ip_address,
        device_id=device_id,
    )
    code = _new_otp_code()
    challenge.otp_hash = _otp_digest(challenge.id, code)
    db.add(challenge)
    log_auth_event(
        db,
        EventType.otp_sent,
        user.id,
        ip_address,
        user_agent,
        detail={"challenge_id": str(challenge.id)},
    )
    safe_commit(db)
    _send_login_otp(user, code)
    return schemas.OTPChallengeResponse(
        challenge_id=challenge.id,
        email_hint=_mask_email(user.email),
        expires_in=LOGIN_OTP_TTL_SECONDS,
        resend_in=LOGIN_OTP_RESEND_COOLDOWN_SECONDS,
    )


def _otp_expired() -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={
            "code": "otp_expired",
            "message": "This code has expired. Please sign in again.",
        },
    )


def _load_open_challenge(db: Session, challenge_id: UUID) -> models.LoginChallenge:
    challenge = (
        db.query(models.LoginChallenge)
        .filter(models.LoginChallenge.id == challenge_id)
        .with_for_update()
        .first()
    )
    if (
        challenge is None
        or challenge.consumed_at is not None
        or _ensure_aware(challenge.expires_at) <= datetime.now(UTC)
    ):
        raise _otp_expired()
    return challenge


def confirm_login_challenge(
    challenge_id: UUID,
    otp: str,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
    trust_device: bool = False,
) -> schemas.Token:
    """Exchange a challenge id + emailed code for a session. With
    `trust_device`, also trust this browser (the raw cookie token comes back on
    `Token.trusted_device_token`; only its hash is stored).

    A wrong code costs one of LOGIN_OTP_MAX_ATTEMPTS; running out burns the
    challenge (sign in again) and counts as one failed login towards the
    account lockout, so guessing can't be spread across fresh challenges for
    free."""
    challenge = _load_open_challenge(db, challenge_id)
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None:
        raise _otp_expired()
    now = datetime.now(UTC)

    if not hmac.compare_digest(
        challenge.otp_hash, _otp_digest(challenge.id, otp.strip())
    ):
        challenge.attempts += 1
        attempts_left = LOGIN_OTP_MAX_ATTEMPTS - challenge.attempts
        log_auth_event(
            db,
            EventType.otp_failed,
            user.id,
            ip_address,
            user_agent,
            detail={"challenge_id": str(challenge.id), "attempt": challenge.attempts},
        )
        if attempts_left > 0:
            safe_commit(db)
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "otp_invalid",
                    "message": "Incorrect code.",
                    "attempts_left": attempts_left,
                },
            )
        challenge.consumed_at = now
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            user.is_locked = True
            user.failed_login_attempts = 0
            log_auth_event(
                db, EventType.account_locked, user.id, ip_address, user_agent
            )
        safe_commit(db)
        raise HTTPException(
            status_code=400,
            detail={
                "code": "otp_attempts_exceeded",
                "message": "Too many incorrect codes. Please sign in again.",
            },
        )

    # The account may have changed while the code was in flight.
    if user.is_locked:
        raise HTTPException(
            status_code=403, detail="Account locked. Contact the Administrator."
        )
    if not user.active:
        raise HTTPException(status_code=400, detail="User account is inactive")
    if not _ip_allowed(user, ip_address):
        _reject_blocked_ip(db, user, ip_address, user_agent)

    challenge.consumed_at = now
    db.flush()
    trusted_device_token = (
        register_trusted_device(db, user.id, ip_address, user_agent)
        if trust_device
        else None
    )
    token = issue_session(
        user,
        db,
        ip_address,
        user_agent,
        device_id,
        login_detail={"method": "password_otp"},
    )
    token.trusted_device_token = trusted_device_token
    return token


def resend_login_challenge(
    challenge_id: UUID,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
) -> schemas.OTPChallengeResponse:
    """Email a fresh code for a still-open challenge. The old code stops
    working, the attempt count and expiry reset. Limited per challenge."""
    challenge = _load_open_challenge(db, challenge_id)
    user = db.query(User).filter(User.id == challenge.user_id).first()
    if user is None:
        raise _otp_expired()
    now = datetime.now(UTC)
    if challenge.resend_count >= LOGIN_OTP_MAX_RESENDS:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "otp_resend_limit",
                "message": "No more codes can be sent. Please sign in again.",
            },
        )
    wait = LOGIN_OTP_RESEND_COOLDOWN_SECONDS - int(
        (now - _ensure_aware(challenge.last_sent_at)).total_seconds()
    )
    if wait > 0:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "otp_resend_too_soon",
                "message": f"Please wait {wait}s before requesting another code.",
                "retry_after": wait,
            },
        )

    code = _new_otp_code()
    challenge.otp_hash = _otp_digest(challenge.id, code)
    challenge.attempts = 0
    challenge.resend_count += 1
    challenge.last_sent_at = now
    challenge.expires_at = now + timedelta(seconds=LOGIN_OTP_TTL_SECONDS)
    log_auth_event(
        db,
        EventType.otp_sent,
        user.id,
        ip_address,
        user_agent,
        detail={"challenge_id": str(challenge.id), "resend": challenge.resend_count},
    )
    safe_commit(db)
    _send_login_otp(user, code)
    return schemas.OTPChallengeResponse(
        challenge_id=challenge.id,
        email_hint=_mask_email(user.email),
        expires_in=LOGIN_OTP_TTL_SECONDS,
        resend_in=LOGIN_OTP_RESEND_COOLDOWN_SECONDS,
    )


def activate_account(
    body: schemas.ActivateAccountRequest,
    db: Session,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    try:
        email = confirm_activation_token(body.token)
    except SignatureExpired:
        raise HTTPException(
            status_code=400, detail="Link expired. Please contact an admin."
        ) from None
    except (BadSignature, Exception):
        raise HTTPException(
            status_code=400, detail="Invalid activation link."
        ) from None

    user = get_user_by_email(email, db)
    if user.active:
        raise HTTPException(status_code=400, detail="Already activated")
    if not verify_password(body.temp_password, user.password):
        raise HTTPException(status_code=400, detail="Invalid temporary password")

    user.password = hash_password(body.new_password)
    user.active = True
    user.email_verified = True
    log_auth_event(db, EventType.account_activated, user.id, ip_address, user_agent)
    db.commit()
    return {"message": "Account activated. You can now log in."}


def logout_user(
    refresh_token: str,
    db: Session,
    ip_address: str | None = None,
    user_agent: str | None = None,
    reason: str | None = None,
) -> None:
    """Revoke the session. `reason` "idle" / "max_age": the browser signed the
    user out at a session limit (session_limits.py), logged as that event
    rather than as a logout the user chose."""
    token = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token == refresh_token)
        .first()
    )
    if not token:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    already_revoked = bool(token.revoked)
    now = datetime.now(UTC)
    token.revoked = True
    token.revoked_at = token.revoked_at or now
    if reason in ("idle", "max_age"):
        # Every open tab reaches the limit together; only the first sign-out
        # is an event.
        if not already_revoked:
            idle_for = now - session_limits.last_activity(token, now)
            session_for = now - session_limits.session_start(token, now)
            log_auth_event(
                db,
                EventType.session_idle_timeout
                if reason == "idle"
                else EventType.session_max_age,
                token.user_id,
                ip_address,
                user_agent,
                detail={
                    "source": "browser",
                    "idle_minutes": int(idle_for.total_seconds() // 60),
                    "session_hours": round(session_for.total_seconds() / 3600, 1),
                },
            )
    else:
        log_auth_event(db, EventType.logout, token.user_id, ip_address, user_agent)
    db.commit()


# A ping more often than this changes nothing the idle check can see (it is
# measured in minutes), so it is acknowledged without a write.
_ACTIVITY_WRITE_EVERY = timedelta(seconds=30)


def record_activity(refresh_token: str, db: Session, user_id: UUID) -> None:
    """A person is using the session (the browser saw keyboard, mouse or
    touch): move its `last_activity_at` forward. The cookie may name a row a
    sibling tab rotated a moment ago, so follow the rotation to the live one.
    A session already past a limit is left alone: the next refresh ends it."""
    token = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token == refresh_token)
        .first()
    )
    for _ in range(_ROTATION_CHAIN_MAX_HOPS):
        if token is None or not token.revoked or token.rotated_to_id is None:
            break
        token = (
            db.query(models.RefreshToken)
            .filter(models.RefreshToken.id == token.rotated_to_id)
            .first()
        )
    if token is None or token.revoked or token.user_id != user_id:
        return
    now = datetime.now(UTC)
    if session_limits.limit_reached(
        token, now, session_limits.policy_for_user(db, token.user_id)
    ):
        return
    if now - session_limits.last_activity(token, now) < _ACTIVITY_WRITE_EVERY:
        return
    token.last_activity_at = now
    db.commit()


def _ensure_aware(dt: datetime) -> datetime:
    """`expires_at`/`revoked_at` can be tz-naive under SQLite; normalize
    before comparing to an aware now()."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


# How many rotations a straggler may be behind and still be re-issued the
# current pair (e.g. two tabs + a wake-from-sleep refresh rotate in a burst).
_ROTATION_CHAIN_MAX_HOPS = 5


def _reissue_from_rotation_race(
    db: Session, token: "models.RefreshToken", current_ip: str, user_agent: str | None
) -> schemas.Token | None:
    """If `token` was revoked by its own rotation (not a different-device
    kick) very recently, and the caller is on the same device, re-issue the
    pair the chain currently ends in instead of erroring. Follows several
    rotation hops, not just one: with a few tabs refreshing together the
    straggler's token can be two or three rotations old. Every hop must itself
    be a rotation on the same device. Returns None if the chain is broken (a
    real kick or logout along the way) or ends in an unusable token, in which
    case the caller falls through to the normal 401.
    """
    target = token
    for _ in range(_ROTATION_CHAIN_MAX_HOPS):
        if target.rotated_to_id is None:
            return None
        nxt = (
            db.query(models.RefreshToken)
            .filter(models.RefreshToken.id == target.rotated_to_id)
            .first()
        )
        if nxt is None or nxt.device_id != token.device_id:
            return None
        target = nxt
        if not target.revoked:
            break
    else:
        return None
    if target.revoked or _ensure_aware(target.expires_at) <= datetime.now(UTC):
        return None
    now = datetime.now(UTC)
    policy = session_limits.policy_for_user(db, target.user_id)
    if session_limits.limit_reached(target, now, policy):
        return None

    user = (
        db.query(user_models.User).filter(user_models.User.id == target.user_id).first()
    )
    access_token = create_access_token(
        email=user.email,
        user_id=user.id,
        groups=[g.name for g in user.groups],
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        session_expires_at=session_limits.session_expires_at(
            session_limits.session_start(target, now), policy
        ),
    )
    log_auth_event(
        db,
        EventType.token_refreshed,
        user.id,
        current_ip,
        user_agent,
        detail={"reason": "rotation_race_reissue"},
    )
    db.commit()
    return schemas.Token(
        access_token=access_token,
        refresh_token=target.token,
        token_type="bearer",
        permissions=user_permission_mapping(user),
    )


# Refresh Access Token service.
def refresh_access_token(
    refresh_token: str,
    db: Session,
    current_ip: str,
    user_agent: str | None = None,
    device_id: str | None = None,
) -> schemas.Token:
    token = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token == refresh_token)
        # Row lock: two simultaneous refreshes with the same cookie serialize
        # here, so the second sees the first's rotation and takes the grace
        # path instead of both minting a new token.
        .with_for_update()
        .first()
    )
    if token is None:
        # Unknown/garbage token. We deliberately do not leak whether the token
        # ever existed, so this is reported the same as a real session kick.
        raise HTTPException(
            status_code=401,
            detail={
                "code": "session_revoked",
                "message": "Session expired. Please login again.",
            },
        )

    if token.revoked:
        # A sibling tab on the SAME device may have already rotated this
        # exact token (both tabs shared the pre-rotation cookie value). If
        # that happened within the grace window, re-issue the pair it was
        # rotated into instead of treating this as a real kick. Any other
        # revoked case (different device, expired window, no rotation link)
        # falls through to the normal session_revoked 401 below — this keeps
        # real token-theft/reuse detection intact.
        if (
            token.rotated_to_id is not None
            and token.revoked_at is not None
            and (datetime.now(UTC) - _ensure_aware(token.revoked_at))
            <= timedelta(seconds=ROTATION_GRACE_SECONDS)
            and device_id is not None
            and token.device_id is not None
            and token.device_id == device_id
        ):
            reissued = _reissue_from_rotation_race(db, token, current_ip, user_agent)
            if reissued is not None:
                return reissued
        # The token was explicitly revoked — under single-session enforcement
        # this means another login kicked this session. The frontend uses
        # `session_revoked` to offer the "reclaim your account" modal.
        raise HTTPException(
            status_code=401,
            detail={
                "code": "session_revoked",
                "message": "Session expired. Please login again.",
            },
        )

    # The token exists and was not revoked — if it lapsed it is a natural
    # inactivity timeout, NOT a kick. Surface a distinct `session_expired`
    # code so the frontend shows a plain "session expired" message instead of
    # the misleading "accessed from another device" modal.
    if _ensure_aware(token.expires_at) <= datetime.now(UTC):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "session_expired",
                "message": "Your session has expired. Please log in again to continue.",
            },
        )

    # Session limits (session_limits.py): past SESSION_MAX_HOURS since sign-in,
    # or SESSION_IDLE_TIMEOUT_MINUTES since a person last used it, the session
    # is over. Revoked, so it cannot be tried again, and logged for the audit
    # trail as the server's doing (the browser normally signs out first).
    now = datetime.now(UTC)
    policy = session_limits.policy_for_user(db, token.user_id)
    reached = session_limits.limit_reached(token, now, policy)
    if reached:
        token.revoked = True
        token.revoked_at = now
        started = session_limits.session_start(token, now)
        idle_for = now - session_limits.last_activity(token, now)
        log_auth_event(
            db,
            EventType.session_max_age
            if reached == session_limits.MAX_AGE_CODE
            else EventType.session_idle_timeout,
            token.user_id,
            current_ip,
            user_agent,
            detail={
                "source": "server",
                "idle_minutes": int(idle_for.total_seconds() // 60),
                "session_hours": round((now - started).total_seconds() / 3600, 1),
            },
        )
        db.commit()
        raise HTTPException(
            status_code=401, detail=session_limits.refusal_detail(reached, policy)
        )

    # An IP change is recorded, not refused. Binding the session to one IP
    # signed people out whenever Wi-Fi/VPN switched or an IPv6 privacy address
    # rotated; the refresh token is already HttpOnly, single-use and tied to
    # this device, and the audit row keeps the change visible.
    if token.ip_address != current_ip:
        log_auth_event(
            db,
            EventType.session_ip_changed,
            token.user_id,
            current_ip,
            user_agent,
            detail={"old_ip": token.ip_address, "new_ip": current_ip},
        )

    # Rotation: revoke the old token
    token.revoked = True
    token.revoked_at = datetime.now(UTC)

    user = (
        db.query(user_models.User).filter(user_models.User.id == token.user_id).first()
    )
    if user is None or not user.active:
        # Deactivated since signing in: the session ends here, with its own
        # code so a device holding data for offline use deletes it.
        db.commit()
        raise HTTPException(
            status_code=401,
            detail={
                "code": "account_inactive",
                "message": "This account has been deactivated.",
            },
        )

    started = session_limits.session_start(token, now)
    access_token = create_access_token(
        email=user.email,
        user_id=user.id,
        groups=[g.name for g in user.groups],
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        session_expires_at=session_limits.session_expires_at(started, policy),
    )

    new_refresh_token = create_refresh_token()
    db_refresh_token = models.RefreshToken(
        user_id=user.id,
        token=new_refresh_token,
        ip_address=current_ip,
        # Preserve the prior device id if this call didn't carry one (e.g. an
        # older frontend build), rather than dropping it back to NULL.
        device_id=device_id if device_id is not None else token.device_id,
        expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        # The same session, renewed: the timer refresh is not activity, so
        # last_activity_at is carried here, never moved forward.
        session_started_at=started,
        last_activity_at=session_limits.last_activity(token, now),
    )
    db.add(db_refresh_token)
    db.flush()  # need db_refresh_token.id before linking
    token.rotated_to_id = db_refresh_token.id

    log_auth_event(db, EventType.token_refreshed, user.id, current_ip, user_agent)
    db.commit()

    permissions = user_permission_mapping(user)
    return schemas.Token(
        access_token=access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        permissions=permissions,
    )


def reclaim_session(
    db: Session,
    user_id: UUID,
    current_ip: str,
    user_agent: str | None = None,
    device_id: str | None = None,
) -> schemas.Token:
    """The caller (authenticated by a still-valid access token, even if their
    refresh token was revoked by a different session) reclaims the account:
    every refresh token on a DIFFERENT device is revoked, a new pair of
    tokens is minted for this device, and a session_revoked event is
    published so the other device's tab(s) get kicked. Sibling tabs on the
    reclaiming device's own browser are left untouched.

    The publish carries a fresh `new_session_event_id` so the reclaiming tab
    can suppress its own echo (same mechanism as a regular login)."""
    new_session_event_id = str(uuid4())

    user = db.query(user_models.User).filter(user_models.User.id == user_id).first()
    if not user or not user.active:
        raise HTTPException(status_code=401, detail="User account is inactive")

    # reason="reclaim" so the frontend silences the modal on the kicked tab
    # rather than offering it another reclaim button (which would ping-pong).
    _revoke_other_device_sessions(
        db, user.id, device_id, new_session_event_id, reason="reclaim"
    )

    # Reclaiming continues this device's session; it is not a fresh sign-in,
    # so it keeps that session's start (and its SESSION_MAX_HOURS end).
    now = datetime.now(UTC)
    previous = (
        db.query(models.RefreshToken)
        .filter(
            models.RefreshToken.user_id == user.id,
            models.RefreshToken.device_id == device_id,
        )
        .order_by(models.RefreshToken.created_at.desc())
        .first()
        if device_id is not None
        else None
    )
    started = session_limits.session_start(previous, now) if previous else now
    policy = session_limits.policy_for_company(db, user.company_id)
    session_end = session_limits.session_expires_at(started, policy)
    if session_end is not None and now >= session_end:
        raise HTTPException(
            status_code=401,
            detail=session_limits.refusal_detail(session_limits.MAX_AGE_CODE, policy),
        )

    access_token = create_access_token(
        email=user.email,
        user_id=user.id,
        groups=[g.name for g in user.groups],
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        session_expires_at=session_end,
    )
    new_refresh_token = create_refresh_token()
    db.add(
        models.RefreshToken(
            user_id=user.id,
            token=new_refresh_token,
            ip_address=current_ip,
            device_id=device_id,
            expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            session_started_at=started,
            last_activity_at=now,
        )
    )
    log_auth_event(
        db,
        EventType.token_refreshed,
        user.id,
        current_ip,
        user_agent,
        detail={"reason": "session_reclaim"},
    )
    db.commit()

    permissions = user_permission_mapping(user)
    return schemas.Token(
        access_token=access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        permissions=permissions,
        new_session_event_id=new_session_event_id,
    )


def sso_get_redirect_url() -> str:
    """Generate the Azure AD authorisation URL with a CSRF state token."""
    state = _sso_serializer.dumps("sso")
    params = {
        "client_id": config.AZURE_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.AZURE_REDIRECT_URI,
        "scope": "openid email profile",
        "response_mode": "query",
        "state": state,
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{AZURE_AUTHORITY}/{config.AZURE_TENANT_ID}/oauth2/v2.0/authorize?{query}"


def _validate_id_token(id_token: str) -> dict:
    jwks_uri = f"{AZURE_AUTHORITY}/{config.AZURE_TENANT_ID}/discovery/v2.0/keys"
    expected_issuer = f"{AZURE_AUTHORITY}/{config.AZURE_TENANT_ID}/v2.0"
    try:
        jwks_client = PyJWKClient(jwks_uri)
        signing_key = jwks_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=config.AZURE_CLIENT_ID,
            issuer=expected_issuer,
        )
    except Exception as e:
        raise HTTPException(
            status_code=401, detail="Invalid or expired identity token"
        ) from e
    if claims.get("tid") != config.AZURE_TENANT_ID:
        raise HTTPException(status_code=401, detail="Invalid or expired identity token")
    return claims


def sso_handle_callback(
    code: str,
    state: str,
    db: Session,
    ip_address: str,
    user_agent: str | None = None,
    device_id: str | None = None,
) -> schemas.Token:
    # 1. Validate CSRF state
    try:
        _sso_serializer.loads(state, max_age=300)
    except BadSignature:
        raise HTTPException(
            status_code=400, detail="Invalid or expired SSO state"
        ) from None

    # 2. Exchange code for tokens
    token_url = f"{AZURE_AUTHORITY}/{config.AZURE_TENANT_ID}/oauth2/v2.0/token"
    token_resp = httpx.post(
        token_url,
        data={
            "client_id": config.AZURE_CLIENT_ID,
            "client_secret": config.AZURE_CLIENT_SECRET,
            "code": code,
            "redirect_uri": config.AZURE_REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=10,
    )
    if token_resp.status_code != 200:
        raise HTTPException(status_code=502, detail="Failed to exchange SSO code")

    id_token = token_resp.json().get("id_token")
    if not id_token:
        raise HTTPException(status_code=502, detail="No identity token in SSO response")

    # 3. Validate id_token
    claims = _validate_id_token(id_token)
    email = claims.get("email") or claims.get("preferred_username", "")
    if not email:
        raise HTTPException(
            status_code=502, detail="Email not present in identity token"
        )

    # 4. Look up user
    user = find_user_by_email(db, email)
    if not user:
        raise HTTPException(
            status_code=403,
            detail="Account not provisioned. Contact your administrator.",
        )
    if not user.active:
        raise HTTPException(status_code=403, detail="Account is disabled.")
    if not _ip_allowed(user, ip_address):
        _reject_blocked_ip(db, user, ip_address, user_agent)

    # 5. Issue internal tokens
    new_session_event_id = str(uuid4())
    now = datetime.now(UTC)
    access_token = create_access_token(
        email=user.email,
        user_id=user.id,
        groups=[g.name for g in user.groups],
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        user_agent=user_agent,
        session_expires_at=session_limits.session_expires_at(
            now, session_limits.policy_for_company(db, user.company_id)
        ),
    )
    _revoke_other_device_sessions(db, user.id, device_id, new_session_event_id)

    refresh_token_str = create_refresh_token()
    db.add(
        models.RefreshToken(
            user_id=user.id,
            token=refresh_token_str,
            ip_address=ip_address,
            device_id=device_id,
            expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            session_started_at=now,
            last_activity_at=now,
        )
    )
    db.flush()

    user.last_login = datetime.now(UTC)
    log_auth_event(
        db,
        EventType.login_success,
        user.id,
        ip_address,
        user_agent,
        detail={"method": "sso", **(_off_network_detail(user, ip_address) or {})},
    )
    db.commit()
    permissions = user_permission_mapping(user)
    return schemas.Token(
        access_token=access_token,
        refresh_token=refresh_token_str,
        token_type="bearer",
        permissions=permissions,
        new_session_event_id=new_session_event_id,
    )
