"""The school's state, enforced on every request (Phase 15).

Attached to every module's router by ``core/module_loader.py`` beside
``auth/remote_access.network_guard``, so routes that name no app are covered.

- **off / closed:** staff and family accounts get 403 ``school_off``, except
  sign-in (the ``auth`` module), ``/users/me``, ``/company/`` and the school's
  own subscription routes (``/tenants/my/...``), so an administrator can still
  pay and export.
- **read_only:** a staff request that changes something (anything but GET,
  HEAD, OPTIONS) gets 403 ``school_read_only``, except sign-in, the person's
  own password, profile and PIN, and the subscription routes. Family accounts
  keep working (they look things up and pay fees).
- **A support session** (the school's hidden ``is_support`` account) reads
  only, and only while the school's support access is on: otherwise 403
  ``support_ended``.

Public routes (no signed-in user) are not refused here; the website finds no
site for a school that is off (``website/services/public.py``).
"""

from __future__ import annotations

from fastapi import HTTPException, Request, status

from api.v1.users.models import User
from core.db import SessionLocal
from core.internal_calls import is_internal_request

from .accounts import SHUT, state_of
from .models import AccountState

OFF_CODE = "school_off"
READ_ONLY_CODE = "school_read_only"
SUPPORT_READ_ONLY_CODE = "support_read_only"
SUPPORT_ENDED_CODE = "support_ended"

READS = frozenset({"GET", "HEAD", "OPTIONS"})

#: Open whatever the school's state: what a page needs to load at all.
ALWAYS_OPEN_ROUTES = frozenset({"/users/me", "/company/"})
#: Open to a read-only school's staff for changes of their own.
OWN_ACCOUNT_ROUTES = frozenset(
    {
        "/users/change-password",
        "/users/me/pin",
        "/user_profiles/update",
        "/user_profiles/me",
    }
)
#: The school's own subscription, billing and export routes.
SUBSCRIPTION_PREFIX = "/tenants/my"
#: Under it, but ordinary work: the set-up wizard (inviting staff).
SETUP_PREFIX = "/tenants/my/setup"


def _subscription_route(path: str) -> bool:
    return path.startswith(SUBSCRIPTION_PREFIX) and not path.startswith(SETUP_PREFIX)


def _refuse(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": code, "message": message},
    )


def decide(
    *,
    module_name: str,
    route_path: str | None,
    method: str,
    state: AccountState,
    is_family: bool,
    is_support: bool,
    support_on: bool,
) -> HTTPException | None:
    """What the guard does with one request: None to let it through, else
    the refusal. Pure, for the tests."""
    path = route_path or ""
    if module_name == "auth":
        return None
    if is_support:
        if not support_on:
            return _refuse(
                SUPPORT_ENDED_CODE,
                "The school's support access has ended. Ask them to turn it on again.",
            )
        if method not in READS:
            return _refuse(
                SUPPORT_READ_ONLY_CODE, "A support session can only look, not change."
            )
        return None
    if path in ALWAYS_OPEN_ROUTES or _subscription_route(path):
        return None
    if state in SHUT:
        return _refuse(
            OFF_CODE,
            "This school's account is switched off. An administrator can see why "
            "in Settings → Subscription.",
        )
    if state == AccountState.read_only and not is_family:
        if method in READS or path in OWN_ACCOUNT_ROUTES:
            return None
        return _refuse(
            READ_ONLY_CODE,
            "This school's account is read-only until its subscription is paid. "
            "An administrator can pay in Settings → Subscription.",
        )
    return None


def tenant_guard(module_name: str):
    def check_school(request: Request) -> None:
        if is_internal_request(request):
            return
        from api.v1.auth.remote_access import _token_user_id

        user_id = _token_user_id(request)
        if user_id is None:
            return
        # A short-lived session, not a get_db dependency (see network_guard).
        db = SessionLocal()
        try:
            row = (
                db.query(User.company_id, User.portal_kind, User.is_support)
                .filter(User.id == user_id)
                .first()
            )
            if row is None or row.company_id is None:
                return
            state, support_on = state_of(db, row.company_id)
        finally:
            db.close()
        route = request.scope.get("route")
        refusal = decide(
            module_name=module_name,
            route_path=getattr(route, "path", None),
            method=request.method,
            state=state,
            is_family=row.portal_kind is not None,
            is_support=bool(row.is_support),
            support_on=support_on,
        )
        if refusal is not None:
            raise refusal

    return check_school
