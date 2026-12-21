import ipaddress
import secrets

from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from .config import config
from .utils import get_client_ip

limiter = Limiter(
    key_func=get_client_ip,
    enabled=config.RATE_LIMIT_ENABLED,
    headers_enabled=True,
)


def add_cors_middleware(app):
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Origin",
            "X-Requested-With",
            "X-Session-ID",
            "X-CSRF-Token",
            "X-Device-Id",
            # A support session's ticket (api/v1/tenants/support.py).
            "X-Support-Ticket",
        ],
    )


# ---------------------------------------------------------------------------
# Security Headers Middleware
# ---------------------------------------------------------------------------

# These headers apply to every response regardless of path.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "accelerometer=(), autoplay=(), camera=(), encrypted-media=(), fullscreen=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), midi=(), payment=(), picture-in-picture=(), publickey-credentials-get=(), sync-xhr=(), usb=(), xr-spatial-tracking=(), interest-cohort=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}

# HTML UI routes that serve templates with inline <style> blocks and CDN assets.
# These need a relaxed CSP; all other routes keep the strict API-only policy.
_HTML_UI_PATHS = frozenset({"/", "/docs", "/redoc"})

# Prefix for user-uploaded static assets.  These files are intentionally
# public and must be loadable by the frontend (a different origin in dev),
# so they need cross-origin resource policies instead of same-origin ones.
_STATIC_ASSET_PREFIX = "/uploads/"

# SEC-004: Company branding files are served with Content-Disposition: attachment
# so that navigating directly to a file URL triggers a download rather than
# inline rendering.  This is defence-in-depth alongside SVG→PNG rasterisation.
_COMPANY_ASSET_PREFIX = "/uploads/company/"

# Strict CSP for API (JSON) routes — browsers should never interpret these as HTML.
_API_CSP = "default-src 'none'; frame-ancestors 'none';"

# Relaxed CSP for the three HTML pages.
# - script-src / style-src: allow unpkg.com CDN (Swagger UI, ReDoc assets)
# - style-src 'unsafe-inline': required for the large inline <style> blocks in templates
# - connect-src 'self': allows the Swagger UI to fetch /openapi.json
# - img-src data:: Swagger UI uses data URIs for some icons
# Cross-Origin-Resource-Policy and Cross-Origin-Embedder-Policy are intentionally
# omitted for UI paths — unpkg.com assets don't carry CORP headers, so require-corp
# would break CDN loading.
_UI_CSP = (
    "default-src 'none'; "
    # static.cloudflareinsights.com: Cloudflare auto-injects its analytics beacon
    # into HTML responses proxied through its network — this isn't optional at
    # the app level, so it's allowlisted here rather than fought. Safe to add
    # since (unlike the frontend's CSP) this one has no 'strict-dynamic', which
    # would otherwise make a plain host allowlist entry a no-op.
    "script-src 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net https://static.cloudflareinsights.com; "
    "style-src 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://unpkg.com https://cdn.jsdelivr.net https://cdn.redoc.ly; "
    "connect-src 'self' https://cdn.jsdelivr.net https://unpkg.com https://cloudflareinsights.com; "
    "font-src https://unpkg.com https://cdn.jsdelivr.net; "
    "worker-src blob:; "
    "frame-ancestors 'none';"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        is_ui_page = path in _HTML_UI_PATHS
        is_static_asset = path.startswith(_STATIC_ASSET_PREFIX)
        is_company_asset = path.startswith(_COMPANY_ASSET_PREFIX)

        for header, value in _SECURITY_HEADERS.items():
            if header not in response.headers:
                response.headers[header] = value

        # Path-specific headers
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = (
                _UI_CSP if is_ui_page else _API_CSP
            )

        if not is_ui_page and "Cross-Origin-Resource-Policy" not in response.headers:
            # Uploaded assets are intentionally served to cross-origin frontends.
            # All other API responses stay locked to same-origin.
            response.headers["Cross-Origin-Resource-Policy"] = (
                "cross-origin" if is_static_asset else "same-origin"
            )

        # SEC-004: Force a download prompt for company branding files so a browser
        # navigating directly to the URL never renders SVG-like content inline.
        if is_company_asset and "Content-Disposition" not in response.headers:
            response.headers["Content-Disposition"] = "attachment"

        # COEP require-corp would block cross-origin images that lack CORP headers.
        # Static assets already set CORP: cross-origin above, so COEP is safe there,
        # but skip it entirely for assets to avoid any edge-case breakage.
        if (
            not is_ui_page
            and not is_static_asset
            and "Cross-Origin-Embedder-Policy" not in response.headers
        ):
            response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"

        # SEC-016: Send HSTS whenever the request arrived over HTTPS,
        # regardless of the DEBUG flag.  Behind a reverse proxy the actual
        # scheme is conveyed via X-Forwarded-Proto.
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        if proto == "https" and "Strict-Transport-Security" not in response.headers:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains; preload"
            )
        return response


def add_rate_limit_middleware(app) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)


# ---------------------------------------------------------------------------
# IP Restriction Middleware
# ---------------------------------------------------------------------------

BYPASS_PATHS = {"/health"}


def _parse_allowlist(raw: str):
    if not raw or not raw.strip():
        return []
    networks = []
    for cidr in raw.split(","):
        cidr = cidr.strip()
        if cidr:
            networks.append(ipaddress.ip_network(cidr, strict=False))
    return networks


class IPRestrictionMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self._allowlist = _parse_allowlist(config.IP_ALLOWLIST)

    async def dispatch(self, request: Request, call_next):
        if not self._allowlist:
            return await call_next(request)
        if request.url.path in BYPASS_PATHS:
            return await call_next(request)
        client_ip_str = get_client_ip(request)
        try:
            client_ip = ipaddress.ip_address(client_ip_str)
        except ValueError:
            return JSONResponse(
                status_code=403,
                content={
                    "code": "forbidden",
                    "message": "Access denied: untrusted network",
                },
            )
        for network in self._allowlist:
            if client_ip in network:
                return await call_next(request)
        return JSONResponse(
            status_code=403,
            content={
                "code": "forbidden",
                "message": "Access denied: untrusted network",
            },
        )


# ---------------------------------------------------------------------------
# CSRF Middleware (Double-Submit Cookie pattern)
# ---------------------------------------------------------------------------

_CSRF_COOKIE_NAME = "kamilora_csrf_token"
_CSRF_HEADER_NAME = "x-csrf-token"  # ASGI normalises headers to lowercase
_CSRF_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

# Paths that cannot carry a CSRF token yet (session bootstrap or public endpoints)
_CSRF_EXEMPT_PATHS = frozenset(
    {
        "/auth/token",  # login — CSRF token is ISSUED here
        "/auth/confirm-2fa",  # OTP login step 2 — CSRF token ISSUED here
        "/auth/register",
        "/auth/verify-email",
        "/auth/resend-2fa-otp",  # OTP login — still no session
        "/auth/activate",
        "/auth/csrf-token",  # the bootstrap GET endpoint itself
        "/support/slack/events",  # Slack webhook — no browser session/cookie
        "/users/send-password-reset",  # no session yet — rate-limited by email
        "/users/reset-password",  # authorized by the emailed token, not a cookie
    }
)


# The live editor's server saves files back with a signed pass in the URL; it
# has no browser session and no cookie (synapse/live_docs.py).
# Public websites (api/v1/website) are read and written to by visitors with
# no session at all: those routes use no cookie, so there is nothing for a
# forged request to ride on.
_CSRF_EXEMPT_PREFIXES = (
    "/synapse/wopi/",
    "/website/public/",
    "/admissions/public/",
    # Accepting a portal invitation: authorised by the emailed token, before
    # there is any session (api/v1/portal).
    "/portal/public/",
    "/tenants/public/",
    # A gateway's webhook (signed with the school's secret key), the
    # development sandbox's payment page, and the fee pay link (authorised by
    # its signed token) carry no browser session (api/v1/online_payments,
    # api/v1/fees).
    "/online_payments/public/",
    "/fees/public/",
)


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not config.CSRF_ENABLED:
            return await call_next(request)

        if request.method in _CSRF_SAFE_METHODS:
            return await call_next(request)

        if request.url.path in _CSRF_EXEMPT_PATHS:
            return await call_next(request)

        if request.url.path.startswith(_CSRF_EXEMPT_PREFIXES):
            return await call_next(request)

        cookie_token = request.cookies.get(_CSRF_COOKIE_NAME)
        header_token = request.headers.get(_CSRF_HEADER_NAME)

        if not cookie_token or not header_token:
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token missing"},
            )

        # Constant-time comparison prevents timing oracle attacks
        if not secrets.compare_digest(cookie_token, header_token):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token invalid"},
            )

        return await call_next(request)


def add_csrf_middleware(app) -> None:
    app.add_middleware(CSRFMiddleware)


# ---------------------------------------------------------------------------
# Actor Context Middleware
# ---------------------------------------------------------------------------
# Best-effort decode of the bearer token to populate `current_actor_id` for the
# duration of the request. This MUST run in async middleware (not a dependency):
# a ContextVar set here is copied by anyio into the threadpool task that runs the
# sync endpoint, so the Chatter field-tracking flush listener can read it. A var
# set in a sync Depends would not propagate. The middleware never rejects a
# request — auth enforcement stays with the route dependencies; this only
# *observes* who is acting.


class ActorContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        from contextlib import suppress

        from core.context import current_actor_id

        token_var = None
        via_var = None
        auth = request.headers.get("authorization")
        if auth and auth.lower().startswith("bearer "):
            token = auth[7:].strip()
            with suppress(Exception):
                # Local import avoids a circular import at module load time.
                from api.v1.auth.service import verify_token
                from core.internal_calls import is_internal_request

                token_data = verify_token(
                    token,
                    request.headers.get("user-agent"),
                    allow_internal=is_internal_request(request),
                )
                # A support session acts as the school's support account.
                from api.v1.tenants.support import resolve

                token_data = resolve(request, token_data)
                token_var = current_actor_id.set(token_data.user_id)
                # Only the assistant's in-process client can make an internal
                # request (core/internal_calls.py), so it marks the change.
                if is_internal_request(request):
                    from core.context import AI_ASSISTANT_VIA, current_actor_via

                    via_var = current_actor_via.set(AI_ASSISTANT_VIA)
        try:
            return await call_next(request)
        finally:
            if via_var is not None:
                from core.context import current_actor_via

                current_actor_via.reset(via_var)
            if token_var is not None:
                current_actor_id.reset(token_var)


def add_actor_context_middleware(app) -> None:
    app.add_middleware(ActorContextMiddleware)
