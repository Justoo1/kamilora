import hashlib
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from starlette import status

from core.config import config
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.security import generate_csrf_token
from core.utils import get_client_ip

from ..users.models import User
from ..users.schemas import UserResponse
from . import schemas, service, session_settings
from .audit import AuthEvent
from .dependencies import CurrentUser, require_admin, same_company_user
from .trusted_devices import (
    TRUSTED_DEVICE_COOKIE,
    TRUSTED_DEVICE_MAX_AGE,
    hash_device_token,
    is_live_token,
    list_trusted_devices,
    revoke_trusted_devices,
)

router = APIRouter()

from .sse import router as sse_router  # noqa: E402

router.include_router(sse_router)

# ── Cookie helpers ────────────────────────────────────────────────────────────

_COOKIE_NAME = "kamilora_refresh_token"
# Covers both /auth/refresh-token and /auth/logout while still limiting
# exposure compared to the catch-all "/". Must be prefixed with API_ROOT_PATH
# (e.g. "/api") wherever the backend sits behind nginx's /api/ proxy — cookie
# Path matching is evaluated by the browser against the PUBLIC request URL
# (https://host/api/auth/refresh-token), not whatever path the backend sees
# internally after nginx strips the prefix. A cookie scoped to plain "/auth"
# never gets attached to a request to "/api/auth/...", since "/api/auth/..."
# doesn't start with "/auth" — the browser withholds it entirely, so the
# backend receives no cookie at all (not an invalid one — genuinely absent).
# Empty API_ROOT_PATH in local dev keeps this as bare "/auth", matching that
# the backend is hit directly there with no proxy prefix.
_COOKIE_PATH = f"{config.API_ROOT_PATH}/auth"
_COOKIE_MAX_AGE = config.REFRESH_TOKEN_EXPIRE_DAYS * 86_400  # seconds

# In production use strict + secure; in development relax to lax so that
# cross-origin fetch with credentials works without a TLS proxy.
_COOKIE_SECURE = not getattr(config, "DEBUG", False)
_COOKIE_SAMESITE = "strict" if _COOKIE_SECURE else "lax"

# ── CSRF cookie helpers ───────────────────────────────────────────────────────
# The CSRF cookie mirrors the refresh token lifetime but is NOT HttpOnly —
# JavaScript must be able to read it and copy the value into X-CSRF-Token headers.
_CSRF_COOKIE_NAME = "kamilora_csrf_token"
_CSRF_COOKIE_MAX_AGE = _COOKIE_MAX_AGE


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        path=_COOKIE_PATH,
        max_age=_COOKIE_MAX_AGE,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=_COOKIE_NAME, path=_COOKIE_PATH, samesite=_COOKIE_SAMESITE
    )


def _set_csrf_cookie(response: Response) -> str:
    """Generate a CSRF token, set it as a readable cookie, and return the value."""
    token = generate_csrf_token()
    response.set_cookie(
        key=_CSRF_COOKIE_NAME,
        value=token,
        httponly=False,  # JS MUST be able to read this
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        path="/",  # must cover all API paths, not just /auth
        max_age=_CSRF_COOKIE_MAX_AGE,
    )
    return token


def _clear_csrf_cookie(response: Response) -> None:
    response.delete_cookie(key=_CSRF_COOKIE_NAME, path="/", samesite=_COOKIE_SAMESITE)


# ── Trusted-browser cookie ────────────────────────────────────────────────────
# Same scoping as the refresh cookie: HttpOnly (JS never sees the token),
# Secure + SameSite=Strict outside local dev, and Path={API_ROOT_PATH}/auth so
# it only ever travels to the auth routes that read it (/auth/token).


def _set_trusted_device_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=TRUSTED_DEVICE_COOKIE,
        value=raw_token,
        httponly=True,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        path=_COOKIE_PATH,
        max_age=TRUSTED_DEVICE_MAX_AGE,
    )


def _clear_trusted_device_cookie(response: Response) -> None:
    response.delete_cookie(
        key=TRUSTED_DEVICE_COOKIE, path=_COOKIE_PATH, samesite=_COOKIE_SAMESITE
    )


_DEVICE_ID_HEADER = "x-device-id"
_DEVICE_ID_COOKIE = "kamilora_device_id"


def _get_device_id(request: Request) -> str | None:
    """Persistent per-browser-profile id the frontend generates and stores in
    localStorage, shared automatically by every tab of that browser. Sent as
    a header on normal fetch() calls; also mirrored into a plain (JS-writable)
    cookie for the one auth route the browser reaches via a top-level
    redirect rather than fetch() — the SSO callback — where no custom header
    is possible.
    """
    return request.headers.get(_DEVICE_ID_HEADER) or request.cookies.get(
        _DEVICE_ID_COOKIE
    )


def _to_access_response(
    token: schemas.Token, csrf_token: str | None = None
) -> schemas.AccessTokenResponse:
    return schemas.AccessTokenResponse(
        access_token=token.access_token,
        token_type=token.token_type,
        permissions=token.permissions,
        csrf_token=csrf_token,
        new_session_event_id=token.new_session_event_id,
    )


# ── Routes ────────────────────────────────────────────────────────────────────


@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def register_user(
    request: Request,
    response: Response,
    db: DbSession,
    register_user_request: schemas.ResgisterUserRequest,
):
    if not config.SELF_REGISTRATION_ENABLED:
        # A school signs up at /start; staff are invited by their school.
        raise HTTPException(status_code=404, detail="Not Found")
    service.register_user(register_user_request, db)
    return {
        "message": "User registered successfully. Please check your email to verify your account."
    }


@router.post(
    "/verify-email", status_code=status.HTTP_200_OK, response_model=UserResponse
)
def verify_email(db: DbSession, verification_request: schemas.ConfirmOTPRequest):
    success = service.verify_email_otp(
        verification_request.email, verification_request.otp, db
    )
    if not success:
        raise HTTPException(status_code=400, detail="Email verification failed")
    return success


@router.post(
    "/token",
    response_model=schemas.AccessTokenResponse,
    responses={202: {"model": schemas.OTPChallengeResponse}},
)
@limiter.limit("10/minute")
def login_for_access_token(
    request: Request,
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DbSession,
    trusted_device: Annotated[str | None, Cookie(alias=TRUSTED_DEVICE_COOKIE)] = None,
):
    """Password login. With LOGIN_OTP_ENABLED: on a browser the user trusted
    (live `kamilora_trusted_device` cookie for this user) the session is issued
    straight away; otherwise a one-time code is emailed and this answers 202
    with a challenge id — the session then comes from /auth/confirm-2fa.
    With the flag off it always issues the session directly."""
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    device_id = _get_device_id(request)
    if config.LOGIN_OTP_ENABLED:
        result = service.begin_password_login(
            form_data, db, ip_address, user_agent, device_id, trusted_device
        )
        if isinstance(result, schemas.OTPChallengeResponse):
            challenge_response = JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content=result.model_dump(mode="json"),
            )
            # A cookie that no longer trusts anyone (expired/revoked/garbage)
            # is dropped; one still trusted for another user of this shared
            # browser is left alone.
            if trusted_device and not is_live_token(db, trusted_device):
                _clear_trusted_device_cookie(challenge_response)
            return challenge_response
        token = result
    else:
        token = service.login_user(form_data, db, ip_address, user_agent, device_id)
    _set_refresh_cookie(response, token.refresh_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)


@router.post("/confirm-2fa", response_model=schemas.AccessTokenResponse)
@limiter.limit("10/minute")
def confirm_2fa_login(
    request: Request,
    response: Response,
    body: schemas.ConfirmLoginOTPRequest,
    db: DbSession,
):
    """Step 2 of an OTP login: the challenge id from /auth/token + the emailed
    code. Issues the session exactly as a direct login does."""
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    device_id = _get_device_id(request)
    token = service.confirm_login_challenge(
        body.challenge_id,
        body.otp,
        db,
        ip_address,
        user_agent,
        device_id,
        trust_device=body.trust_device,
    )
    _set_refresh_cookie(response, token.refresh_token)
    if token.trusted_device_token:
        _set_trusted_device_cookie(response, token.trusted_device_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)


@router.post("/resend-2fa-otp", response_model=schemas.OTPChallengeResponse)
@limiter.limit("5/minute")
def resend_2fa_otp(
    request: Request,
    response: Response,
    body: schemas.ResendLoginOTPRequest,
    db: DbSession,
):
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    return service.resend_login_challenge(body.challenge_id, db, ip_address, user_agent)


@router.post("/activate", status_code=status.HTTP_200_OK)
@limiter.limit("5/minute")
def activate_account(
    request: Request,
    response: Response,
    body: schemas.ActivateAccountRequest,
    db: DbSession,
):
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    return service.activate_account(body, db, ip_address, user_agent)


@router.post("/logout", status_code=status.HTTP_200_OK)
@limiter.limit("5/minute")
def logout(
    request: Request,
    response: Response,
    db: DbSession,
    payload: schemas.LogoutReason | None = None,
):
    """
    Reads the refresh token from the HttpOnly cookie and revokes it.
    No request body is needed — the browser sends the cookie automatically.
    An optional `{"reason": "idle" | "max_age"}` marks a sign-out at a session
    limit, so the audit trail records it as such.
    """
    refresh_token = request.cookies.get(_COOKIE_NAME)
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    if refresh_token:
        service.logout_user(
            refresh_token,
            db,
            ip_address,
            user_agent,
            reason=payload.reason if payload else None,
        )
    _clear_refresh_cookie(response)
    _clear_csrf_cookie(response)
    return {"message": "Logged out successfully"}


@router.post("/activity", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("12/minute", key_func=lambda request: _refresh_rate_key(request))
def record_activity(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    """A person is using this session: the browser saw keyboard, mouse or touch
    since its last ping (at most one a minute). Moves the session's last
    activity forward, which is what SESSION_IDLE_TIMEOUT_MINUTES counts from;
    the timer refresh never does. Always 204: a session past its limits is
    ended by the next refresh, not here."""
    refresh_token = request.cookies.get(_COOKIE_NAME)
    if refresh_token:
        service.record_activity(refresh_token, db, current_user.user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Session limits: Settings → Technical → Session Management ───────────────
# Administrators only, like the rest of Technical. Per company: the admin's
# own tenant (CurrentCompany).


@router.get("/session-settings", response_model=schemas.SessionSettingsResponse)
def get_session_settings(
    db: DbSession,
    company_id: CurrentCompany,
    _admin=Depends(require_admin),
):
    return session_settings.get_session_settings(db, company_id=company_id)


@router.patch("/session-settings", response_model=schemas.SessionSettingsResponse)
def update_session_settings(
    payload: schemas.SessionSettingsUpdate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    admin=Depends(require_admin),
):
    return session_settings.update_session_settings(
        db,
        company_id=company_id,
        payload=payload,
        actor_id=admin.user_id,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


@router.post("/session-settings/preview", response_model=schemas.SessionSettingsPreview)
def preview_session_settings(
    payload: schemas.SessionSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    admin=Depends(require_admin),
):
    """How many signed-in sessions the change would end, before saving it, so
    the page can say so first."""
    return session_settings.preview_session_settings(
        db, company_id=company_id, payload=payload, actor_id=admin.user_id
    )


def _refresh_rate_key(request: Request) -> str:
    """Rate-limit refreshes per SESSION, not per IP. Keyed by IP, one office
    behind a NAT shared five refreshes a minute — every reload, tab and timer
    spent one, and the 429 that followed signed people out."""
    cookie = request.cookies.get(_COOKIE_NAME)
    if cookie:
        return "refresh:" + hashlib.sha256(cookie.encode()).hexdigest()
    return get_client_ip(request)


@router.post("/refresh-token", response_model=schemas.AccessTokenResponse)
@limiter.limit("30/minute", key_func=_refresh_rate_key)
def refresh_access_token(
    request: Request,
    response: Response,
    db: DbSession,
):
    """
    Rotates the refresh token.
    The current refresh token is read from the HttpOnly cookie; the new one is
    written back via the same mechanism. Only the new access_token is returned
    in the JSON body for the frontend to hold in memory.
    """
    refresh_token = request.cookies.get(_COOKIE_NAME)
    if not refresh_token:
        # No cookie. For an authenticated tab this means the refresh cookie's
        # max-age lapsed — i.e. a natural inactivity timeout (a kick keeps the
        # cookie and only sets `revoked`). Surface `session_expired` so the
        # frontend shows the plain timeout message, not the reclaim modal.
        raise HTTPException(
            status_code=401,
            detail={
                "code": "session_expired",
                "message": "Your session has expired. Please log in again to continue.",
            },
        )

    current_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    device_id = _get_device_id(request)
    token = service.refresh_access_token(
        refresh_token, db, current_ip, user_agent, device_id
    )
    _set_refresh_cookie(response, token.refresh_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)


@router.post("/reclaim", response_model=schemas.AccessTokenResponse)
@limiter.limit("5/minute")
def reclaim_session(
    request: Request,
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
):
    """Reclaim the account from another session that took it over.

    Auth: Bearer access token (still valid as a JWT even after the refresh
    token was revoked). Revokes every refresh token for the user, issues a
    fresh pair, sets the refresh cookie, and emits a session_revoked event
    to push the other session(s) out.
    """
    current_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    device_id = _get_device_id(request)
    token = service.reclaim_session(
        db, current_user.user_id, current_ip, user_agent, device_id
    )
    _set_refresh_cookie(response, token.refresh_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)


# ── Trusted browsers ──────────────────────────────────────────────────────────


@router.get("/trusted-devices", response_model=list[schemas.TrustedDeviceResponse])
def get_my_trusted_devices(
    current_user: CurrentUser,
    db: DbSession,
    trusted_device: Annotated[str | None, Cookie(alias=TRUSTED_DEVICE_COOKIE)] = None,
):
    """My browsers that skip the sign-in code. `current` marks this one.

    Note the cookie is Path-scoped to the auth routes, which this is."""
    current_hash = hash_device_token(trusted_device) if trusted_device else None
    return [
        schemas.TrustedDeviceResponse(
            id=row.id,
            label=row.label,
            ip_address=row.ip_address,
            created_at=row.created_at,
            last_used_at=row.last_used_at,
            expires_at=row.expires_at,
            current=current_hash is not None and row.token_hash == current_hash,
        )
        for row in list_trusted_devices(db, current_user.user_id)
    ]


@router.delete("/trusted-devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_my_trusted_device(
    device_id: UUID,
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
    trusted_device: Annotated[str | None, Cookie(alias=TRUSTED_DEVICE_COOKIE)] = None,
):
    """Stop trusting one of MY browsers (another user's id is a 404)."""
    removed = revoke_trusted_devices(
        db,
        current_user.user_id,
        device_id=device_id,
        actor_id=current_user.user_id,
        reason="removed_by_user",
    )
    if not removed:
        raise HTTPException(status_code=404, detail="Trusted browser not found")
    db.commit()
    if trusted_device and not is_live_token(db, trusted_device):
        _clear_trusted_device_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.delete("/trusted-devices", status_code=status.HTTP_204_NO_CONTENT)
def remove_all_my_trusted_devices(
    response: Response, current_user: CurrentUser, db: DbSession
):
    """Stop trusting every one of my browsers, this one included."""
    revoke_trusted_devices(
        db,
        current_user.user_id,
        actor_id=current_user.user_id,
        reason="removed_all_by_user",
    )
    db.commit()
    _clear_trusted_device_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.delete(
    "/trusted-devices/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
def admin_forget_trusted_devices(
    user_id: UUID,
    db: DbSession,
    admin=Depends(require_admin),
):
    """Admin: make every one of a user's browsers ask for the code again.
    Limited to users of the admin's own company."""
    actor = db.query(User).filter(User.id == admin.user_id).first()
    target = db.query(User).filter(User.id == user_id).first()
    if target is None or actor is None or target.company_id != actor.company_id:
        raise HTTPException(status_code=404, detail="User not found")
    revoke_trusted_devices(db, target.id, actor_id=actor.id, reason="removed_by_admin")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sso/microsoft")
def sso_microsoft_redirect():
    """Redirect user to Azure AD login."""
    redirect_url = service.sso_get_redirect_url()
    return RedirectResponse(url=redirect_url)


@router.get("/sso/microsoft/callback")
def sso_microsoft_callback(
    request: Request,
    code: str,
    state: str,
    db: DbSession,
):
    """
    Handle Azure AD callback.
    Sets the refresh_token as an HttpOnly cookie and redirects the browser to
    the frontend SSO callback page, passing only the access_token in the URL.
    """
    ip_address = get_client_ip(request)
    user_agent = request.headers.get("user-agent")
    # This route is reached via a top-level browser redirect from Azure AD,
    # never a fetch() call, so only the kamilora_device_id cookie (not a header)
    # can carry the device id here.
    device_id = request.cookies.get(_DEVICE_ID_COOKIE)
    token = service.sso_handle_callback(
        code, state, db, ip_address, user_agent, device_id
    )

    frontend_url = getattr(config, "FRONTEND_URL", "http://localhost:3000")
    redirect_target = (
        f"{frontend_url}/sso-callback"
        f"?access_token={token.access_token}"
        f"&new_session_event_id={token.new_session_event_id}"
    )

    redirect_response = RedirectResponse(url=redirect_target, status_code=302)
    redirect_response.set_cookie(
        key=_COOKIE_NAME,
        value=token.refresh_token,
        httponly=True,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        path=_COOKIE_PATH,
        max_age=_COOKIE_MAX_AGE,
    )
    # Set CSRF cookie so the SPA can make state-changing calls after the SSO redirect.
    # The token value is not embedded in the redirect URL (avoids logging/proxy exposure);
    # the SPA reads it from document.cookie or calls GET /auth/csrf-token.
    csrf_token = generate_csrf_token()
    redirect_response.set_cookie(
        key=_CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        path="/",
        max_age=_CSRF_COOKIE_MAX_AGE,
    )
    return redirect_response


@router.get("/csrf-token")
def get_csrf_token(response: Response):
    """
    Issues or refreshes the CSRF cookie and returns the token value in the body.

    Used by SPAs after a page reload or SSO callback to restore the CSRF token
    without a full re-login. This is a GET endpoint and is therefore exempt from
    CSRF checking itself. The non-HttpOnly cookie is readable by JavaScript on
    the same origin — cross-origin attackers cannot access it due to the SOP.
    """
    csrf_token = _set_csrf_cookie(response)
    return {"csrf_token": csrf_token}


@router.get(
    "/events/me",
    response_model=list[schemas.AuthEventResponse],
    status_code=status.HTTP_200_OK,
)
def get_my_events(current_user: CurrentUser, db: DbSession):
    """Return the current user's last 50 auth events."""
    events = (
        db.query(AuthEvent)
        .filter(AuthEvent.user_id == current_user.user_id)
        .order_by(AuthEvent.created_at.desc())
        .limit(50)
        .all()
    )
    return events


@router.get(
    "/events/{user_id}",
    response_model=list[schemas.AuthEventResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_admin), Depends(same_company_user)],
)
def get_user_events(user_id: UUID, db: DbSession):
    """Admin endpoint: return last 50 auth events for a user of the admin's
    own company."""
    events = (
        db.query(AuthEvent)
        .filter(AuthEvent.user_id == user_id)
        .order_by(AuthEvent.created_at.desc())
        .limit(50)
        .all()
    )
    return events
