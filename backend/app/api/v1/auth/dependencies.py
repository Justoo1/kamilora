import logging
from typing import Annotated, TypeAlias

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from api.v1.auth.service import get_current_user
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache
from core.db import get_db

from .audit import EventType, log_auth_event
from .schemas import TokenData

logger = logging.getLogger(__name__)

# export dependency
CurrentUser: TypeAlias = Annotated[TokenData, Depends(get_current_user)]


def require_admin(
    request: Request,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenData:
    """Dependency that raises 403 unless the authenticated user is an admin."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user or not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    logger.info(
        "admin_action user_id=%s path=%s method=%s",
        user.id,
        request.url.path,
        request.method,
    )
    if request.method in ("POST", "PATCH", "PUT", "DELETE"):
        log_auth_event(
            db,
            EventType.admin_bypass,
            user.id,
            detail={"path": request.url.path, "method": request.method},
        )
    return current_user


def _check_app_access(
    db: Session,
    user: User,
    current_user: TokenData,
    request: Request,
    app_name: str,
    access_rights: list[str] | None,
) -> None:
    """Raise 403 unless `user` holds every `access_rights` verb on `app_name`
    (or is a platform admin, who bypasses this entirely).

    Shared by `require_permission` (app_name fixed at route-declaration time)
    and `require_permission_for_path_app` (app_name read from the request
    path at call time, for endpoints generic across many apps) — one
    implementation of this security check, not two copies to keep in sync.
    """
    if user.is_admin:
        logger.info(
            "admin_bypass user_id=%s path=%s method=%s app=%s",
            user.id,
            request.url.path,
            request.method,
            app_name,
        )
        if request.method in ("POST", "PATCH", "PUT", "DELETE"):
            log_auth_event(
                db,
                EventType.admin_bypass,
                user.id,
                detail={
                    "path": request.url.path,
                    "method": request.method,
                    "app": app_name,
                },
            )
        return

    # Cache-first: try Redis before hitting the DB
    user_groups = get_user_groups_cache(current_user.user_id)

    if user_groups is None:
        # Cache miss — load from DB and populate cache
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
        set_user_groups_cache(current_user.user_id, user_groups)

    # Get all groups for this user that match the app
    user_app_groups = [g for g in user_groups if g["app_name"] == app_name]

    if not user_app_groups:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have access to the '{app_name}' app",
        )

    # Check permissions
    if access_rights is not None and access_rights:
        user_permissions = set()
        for group in user_app_groups:
            user_permissions.update(group["permissions"].split(","))

        for perm in access_rights:
            if perm not in user_permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You'll need '{perm}' access rights: Contact your Administrator",
                )


def _load_and_check(
    db: Session,
    current_user: TokenData,
    request: Request,
    app_name: str,
    access_rights: list[str] | None,
) -> TokenData:
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    _check_app_access(db, user, current_user, request, app_name, access_rights)
    return current_user


def check_permission_now(
    db: Session,
    current_user: TokenData,
    request: Request,
    app_name: str,
    access_rights: list[str] | None,
) -> TokenData:
    """The ``require_permission`` check, run inside a handler — for a route
    whose verb depends on the data (e.g. *create* a record that doesn't exist
    yet, *update* one that does). Same admin bypass and 403 messages."""
    return _load_and_check(db, current_user, request, app_name, access_rights)


# The checkers below stay `async` (Chatter and attachments `await` them
# directly), but their database work runs in a worker thread. On the event
# loop, a pooled checkout blocks the whole server while the pool is busy, and
# the other requests can only give their connections back through the loop:
# a burst of more than 15 requests (opening a few tabs) froze staging until
# the pool timed out (2026-12-03). Never query the database on the loop.


def require_operator(
    request: Request,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenData:
    """403 unless the user is an operator: staff of the company that runs this
    server, who look after every school on it (Phase 15, ``api/v1/tenants``).
    A school's own administrator (``is_admin``) is not an operator."""
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user or not user.is_operator or not user.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operator access required",
        )
    return current_user


def same_company_user(
    user_id,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Route dependency for a route with a ``{user_id}``: the target user, or
    404 when they are not in the signed-in user's company. Many schools share
    one database (Phase 15), and an administrator of one is nobody at the
    others: another school's account answers exactly like one that does not
    exist."""
    from uuid import UUID

    try:
        target_id = user_id if isinstance(user_id, UUID) else UUID(str(user_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="User not found") from None
    actor_company = (
        db.query(User.company_id).filter(User.id == current_user.user_id).scalar()
    )
    target = db.query(User).filter(User.id == target_id).first()
    if target is not None and target.id == current_user.get_uuid():
        return target  # one's own account, company or not
    if target is None or actor_company is None or target.company_id != actor_company:
        raise HTTPException(status_code=404, detail="User not found")
    return target


def require_permission(app_name: str, access_rights: list[str] | None = None):
    """
    Factory function — returns a dependency that checks
    if the current user has access to a specific app + permission
    """

    async def check_permission(
        request: Request,
        current_user: TokenData = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        return await run_in_threadpool(
            _load_and_check, db, current_user, request, app_name, access_rights
        )

    return check_permission


def require_permission_for_path_app(access_rights: list[str] | None = None):
    """Like `require_permission`, but `app_name` comes from the request's own
    `{app_name}` path parameter at call time, instead of being fixed when the
    route is declared.

    For endpoints shared across many apps (e.g. the generic per-app user
    guide) — one route checks whichever app the caller named, against that
    app's own permission groups, rather than needing one hard-coded route per
    app. FastAPI resolves `app_name` here by matching the path parameter name
    on the route this dependency is attached to.
    """

    async def check_permission(
        app_name: str,
        request: Request,
        current_user: TokenData = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        return await run_in_threadpool(
            _load_and_check, db, current_user, request, app_name, access_rights
        )

    return check_permission


def _check_any_permission(
    db: Session,
    current_user: TokenData,
    request: Request,
    specs: tuple[tuple[str, list[str]], ...],
) -> TokenData:
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    if user.is_admin:
        logger.info(
            "admin_bypass user_id=%s path=%s method=%s apps=%s",
            user.id,
            request.url.path,
            request.method,
            [app for app, _ in specs],
        )
        if request.method in ("POST", "PATCH", "PUT", "DELETE"):
            log_auth_event(
                db,
                EventType.admin_bypass,
                user.id,
                detail={
                    "path": request.url.path,
                    "method": request.method,
                    "apps": [app for app, _ in specs],
                },
            )
        return current_user

    user_groups = get_user_groups_cache(current_user.user_id)
    if user_groups is None:
        user_groups = [
            {"app_name": g.app_name, "permissions": g.permissions} for g in user.groups
        ]
        set_user_groups_cache(current_user.user_id, user_groups)

    for app_name, access_rights in specs:
        granted: set[str] = set()
        for group in user_groups:
            if group["app_name"] == app_name:
                granted.update(group["permissions"].split(","))
        if not granted:
            continue
        if all(perm in granted for perm in access_rights):
            return current_user

    app_name, access_rights = specs[0]
    needed = "', '".join(access_rights)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            f"You'll need '{needed}' access rights on '{app_name}': "
            "Contact your Administrator"
        ),
    )


def require_any_permission(*specs: tuple[str, list[str]]):
    """Pass if the user satisfies ANY ONE of the given (app, permissions) specs.

    ``require_permission`` asks one app one question. This asks several and
    accepts the first yes, which is what lets one UI surface be reachable
    through more than one app's grant — a user holding
    ``inventory: read`` can read products without also being given
    ``products: read``.

    A spec is satisfied the same way ``require_permission`` decides: the user
    has at least one group for that app, and the union of those groups'
    permissions covers *every* right the spec asks for. Partial credit across
    specs is deliberately not a thing — needing ``["read", "update"]`` is not
    met by ``read`` from one app and ``update`` from another, because that would
    let two half-grants add up to an authority neither confers.

    The 403 names the first spec, since that is the module's own app and the one
    an administrator would normally grant.
    """
    if not specs:
        raise ValueError("require_any_permission needs at least one (app, perms) spec")

    # `specs` (like `app_name`/`access_rights` in require_permission) must stay
    # a name the async checker itself uses: the AI assistant's catalog reads it
    # off the closure to learn what a route requires (ai_assistant/tools/
    # catalog.py `_requirement`).
    async def check_any_permission(
        request: Request,
        current_user: TokenData = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        return await run_in_threadpool(
            _check_any_permission, db, current_user, request, specs
        )

    return check_any_permission
