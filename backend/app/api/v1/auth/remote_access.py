"""Apps available from home: which apps a user with a sign-in IP list may
still open from outside it.

A user's `allowed_ips` (Settings → Users) is their office network. Empty, they
work from anywhere, as before. Listed, sign-in is refused from any other
network — unless the user also has `remote_apps`: then they may sign in from
anywhere (always with the emailed code, never a trusted browser), and while
their request comes from outside the list only those apps answer. Inside the
list everything works as before.

The check runs on every request, not only at sign-in, so a user who signs in
at the office and goes home is limited from their next request on. It is
attached to every module's router by `core.module_loader` (`network_guard`),
not to `require_permission`, because some routes (Chatter, attachments,
search, ...) never name an app and would otherwise stay open from home.

An app joins `REMOTE_APPS` only after checking that it works on its own: most
apps read other apps' data, and from home those reads are refused like any
other. Calendar shows Facility's reservation/task summary in its event
popover and picks attendees from the user directory, so it opens those
read-only routes as well.
"""

import ipaddress
from dataclasses import dataclass, field

from fastapi import HTTPException, Request, status

from api.v1.users.models import User
from core.db import SessionLocal
from core.internal_calls import is_internal_request
from core.utils import get_client_ip

OFFICE_ONLY_CODE = "office_network_only"
PORTAL_ONLY_CODE = "portal_only"
PORTAL_OFF_CODE = "account_inactive"


@dataclass(frozen=True)
class RemoteApp:
    label: str
    # Other modules' routes this app needs, as route templates exactly as
    # declared (module prefix included). Read-only routes only.
    also_opens: frozenset[str] = field(default_factory=frozenset)
    # Whole modules that are part of this app (all their routes, writes
    # included), e.g. Synapse's calls live in their own `voice_calls` module.
    also_modules: frozenset[str] = field(default_factory=frozenset)


# key = module name, which is also its route prefix and its launcher app name.
REMOTE_APPS: dict[str, RemoteApp] = {
    "calendar": RemoteApp(
        label="Calendar",
        also_opens=frozenset(
            {
                "/facility/reservations/{reservation_id}/summary",
                "/facility/tasks/{task_id}/summary",
                "/facility/child-tasks/{child_task_id}/summary",
                # the attendee picker
                "/users/directory",
            }
        ),
    ),
    # The Call buttons are in Synapse and the calls ride its event stream.
    "synapse": RemoteApp(label="Synapse", also_modules=frozenset({"voice_calls"})),
}

# What every page needs to load at all, from anywhere: signing in and out,
# the session, the signed-in user (a refused /users/me signs the browser
# out), the company's name, logo and date format.
ALWAYS_OPEN_MODULES: frozenset[str] = frozenset({"auth"})
ALWAYS_OPEN_ROUTES: frozenset[str] = frozenset(
    {
        "/users/me",
        "/company/",
    }
)


# A family's sign-in (users.portal_kind set, api/v1/portal) reaches the portal
# and what every page needs, nothing else: no staff screen can leak through a
# route that forgot its permission check. Staff who are also parents keep
# their staff sign-in (no portal_kind) and are not limited by this.
PORTAL_MODULES: frozenset[str] = frozenset({"auth", "portal"})
PORTAL_ROUTES: frozenset[str] = frozenset(
    {
        "/users/me",
        "/company/",
        "/users/change-password",
        "/user_profiles/me",
        "/user_profiles/update",
    }
)


def portal_route_open(module_name: str, route_path: str | None) -> bool:
    return module_name in PORTAL_MODULES or route_path in PORTAL_ROUTES


def ip_in_list(allowed: list[str] | None, ip_address: str) -> bool:
    """True if `ip_address` matches an entry of `allowed` (exact address or
    CIDR range). An unparseable address matches nothing."""
    try:
        candidate = ipaddress.ip_address(ip_address)
    except ValueError:
        return False
    for entry in allowed or []:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if candidate in network:
            return True
    return False


def is_off_network(allowed_ips: list[str] | None, ip_address: str) -> bool:
    """True when the user has an IP list and `ip_address` is outside it. No
    list = no office network = never off it."""
    return bool(allowed_ips) and not ip_in_list(allowed_ips, ip_address)


def clean_remote_apps(values: list[str] | None) -> list[str] | None:
    """Validate and de-duplicate a `remote_apps` list (order kept)."""
    if values is None:
        return None
    cleaned: list[str] = []
    for raw in values:
        key = (raw or "").strip()
        if not key:
            continue
        if key not in REMOTE_APPS:
            raise ValueError(f"'{key}' can't be made available from home.")
        if key not in cleaned:
            cleaned.append(key)
    return cleaned


def remote_app_labels(keys: list[str] | None) -> list[str]:
    return [REMOTE_APPS[k].label for k in keys or [] if k in REMOTE_APPS]


def _route_open_from_home(
    module_name: str, route_path: str | None, remote_apps: list[str]
) -> bool:
    if module_name in ALWAYS_OPEN_MODULES or route_path in ALWAYS_OPEN_ROUTES:
        return True
    if module_name in remote_apps:
        return True
    return any(
        route_path in REMOTE_APPS[key].also_opens
        or module_name in REMOTE_APPS[key].also_modules
        for key in remote_apps
        if key in REMOTE_APPS
    )


def _token_user_id(request: Request):
    """The user id of a valid access token on `request` (the bearer header,
    or `?token=` for the event streams, which EventSource can't send headers
    to), or None. Anything else (no token, expired, wrong device) is left to
    the route's own auth, which answers it properly."""
    from api.v1.auth.service import verify_token  # avoid an import cycle

    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        token = request.query_params.get("token") or ""
    if not token:
        return None
    try:
        data = verify_token(token, request.headers.get("user-agent"))
        # An operator's support ticket: the school's support account.
        from api.v1.tenants.support import resolve

        data = resolve(request, data)
    except Exception:
        return None
    return data.get_uuid()


def network_guard(module_name: str):
    """Router dependency for module `module_name`: refuse the request when
    its user is outside their IP list and the route isn't open from home."""

    def check_network(request: Request) -> None:
        # `auth` is open to everyone, family sign-ins included.
        if module_name in ALWAYS_OPEN_MODULES:
            return
        # The AI assistant's in-process calls: the user's own request to the
        # assistant already passed this check.
        if is_internal_request(request):
            return
        user_id = _token_user_id(request)
        if user_id is None:
            return
        # A short-lived session, not a get_db dependency: on the event
        # streams a request-scoped session stays checked out for the life of
        # the tab and drains the pool (see synapse/sse.py).
        db = SessionLocal()
        try:
            row = (
                db.query(
                    User.allowed_ips,
                    User.remote_apps,
                    User.portal_kind,
                    User.active,
                )
                .filter(User.id == user_id)
                .first()
            )
        finally:
            db.close()
        if row is None:
            return
        route = request.scope.get("route")
        route_path = getattr(route, "path", None)
        if row.portal_kind is not None:
            # Switched off: refused at once, not when the access token runs out.
            if not row.active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": PORTAL_OFF_CODE,
                        "message": "This account has been switched off by the school.",
                    },
                )
            if not portal_route_open(module_name, route_path):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": PORTAL_ONLY_CODE,
                        "message": "This account opens the school portal only.",
                    },
                )
        if not is_off_network(row.allowed_ips, get_client_ip(request)):
            return
        if _route_open_from_home(module_name, route_path, row.remote_apps or []):
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": OFFICE_ONLY_CODE,
                "message": "This is available on the office network only.",
            },
        )

    return check_network
