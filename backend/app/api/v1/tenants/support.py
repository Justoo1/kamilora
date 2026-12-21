"""Support access (Phase 15e).

A school's administrator turns support access on for 24 hours (Settings →
Subscription) and can turn it off at any time. While it is on, an operator's
"Open school" logs a visit the school sees and hands back a **support
ticket**: a short signed token naming the operator, the school and the
school's hidden support account (``users.is_support``: an administrator no
one can sign in to, left out of every picker).

The operator's browser tab sends the ticket as ``X-Support-Ticket`` beside
its own sign-in. :func:`resolve` then answers every request of that tab, but
sign-in's own routes, as the support account, so the operator's session
(refresh, other tabs, signing out) is never touched. The guard makes the
support account read-only, and refuses it with ``support_ended`` once the
school's access is off. A ticket is good for :data:`TICKET_HOURS` at most,
never past the access itself, and only with the operator's own sign-in.
"""

from __future__ import annotations

import secrets
from datetime import timedelta
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.config import config
from core.db import safe_commit

from . import accounts
from .accounts import log
from .models import AccountState, TntAccount

HEADER = "X-Support-Ticket"
TICKET_TYPE = "support"
ACCESS_HOURS = 24
TICKET_HOURS = 4
ENDED_CODE = "support_ended"
ALGORITHM = "HS256"


def _key() -> str:
    # Derived, so a ticket is never mistaken for an access token or the
    # reverse (each is checked with its own key).
    return f"{config.SECRET_KEY}:support-ticket"


def _ended(message: str) -> HTTPException:
    return HTTPException(
        status.HTTP_403_FORBIDDEN, detail={"code": ENDED_CODE, "message": message}
    )


# ── The school's switch ───────────────────────────────────────────────────────


def is_on(account: TntAccount) -> bool:
    return bool(account.support_until and account.support_until > accounts.now())


def allow(db: Session, account: TntAccount, *, actor_id: UUID) -> TntAccount:
    """On for the next 24 hours (again from now, when already on)."""
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is closed.")
    account.support_until = accounts.now() + timedelta(hours=ACCESS_HOURS)
    log(
        db,
        account,
        "support",
        f"Support access turned on for {ACCESS_HOURS} hours.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    accounts.forget(account.school_id)
    return account


def withdraw(db: Session, account: TntAccount, *, actor_id: UUID | None) -> TntAccount:
    if not is_on(account):
        raise HTTPException(status.HTTP_409_CONFLICT, "Support access is already off.")
    account.support_until = None
    log(
        db,
        account,
        "support",
        "Support access turned off.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    accounts.forget(account.school_id)
    return account


# ── The hidden account ────────────────────────────────────────────────────────


def support_user(db: Session, account: TntAccount) -> User:
    """The school's support account, made the first time it is needed."""
    user = (
        db.query(User)
        .filter(User.company_id == account.school_id, User.is_support.is_(True))
        .first()
    )
    if user is not None:
        if not user.active:
            user.active = True
            safe_commit(db)
        return user
    from api.v1.users.services import create_user_profile
    from core.security import create_new_user_secret, encrypt_secret, hash_password

    user = User(
        id=uuid4(),
        # Never mailed: every list of people to email leaves support out.
        email=f"support-{account.school_id.hex}@support.example.com",
        # A password no one knows; sign-in refuses support accounts anyway.
        password=hash_password(secrets.token_urlsafe(48)),
        secret=encrypt_secret(create_new_user_secret()),
        email_verified=True,
        active=True,
        is_admin=True,
        is_support=True,
        company_id=account.school_id,
    )
    db.add(user)
    safe_commit(db)
    create_user_profile(
        db,
        {
            "user_id": user.id,
            # "Support" first: the header and the greeting use the first word.
            "full_name": f"Support ({config.APP_NAME})",
            "picture": None,
        },
    )
    return user


# ── Opening the school ────────────────────────────────────────────────────────


def open_session(db: Session, account: TntAccount, *, operator_id: UUID) -> dict:
    """Log the visit and return ``{"ticket", "until"}``."""
    if account.school_id is None or account.deleted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school's data is deleted.")
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is closed.")
    if not is_on(account):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The school hasn't turned support access on. Ask one of its "
            "administrators to turn it on in Settings → Subscription.",
        )
    user = support_user(db, account)
    until = min(account.support_until, accounts.now() + timedelta(hours=TICKET_HOURS))
    ticket = jwt.encode(
        {
            "typ": TICKET_TYPE,
            "op": str(operator_id),
            "uid": str(user.id),
            "email": user.email,
            "school": str(account.school_id),
            "exp": until,
        },
        _key(),
        algorithm=ALGORITHM,
    )
    log(
        db,
        account,
        "support_visit",
        "Support opened the school (read-only).",
        actor_id=operator_id,
        visible_to_school=True,
    )
    safe_commit(db)
    return {"ticket": ticket, "until": until}


# ── Every request ─────────────────────────────────────────────────────────────


def _auth_route(request: Request) -> bool:
    """Sign-in's own routes (refresh, sign-out, activity, the session's
    events) stay the operator's: the ticket never changes who is signed in."""
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    return path == "/auth" or path.startswith("/auth/")


def resolve(request: Request, data):
    """The identity a request acts as: the school's support account when it
    carries a valid ticket for the signed-in operator, else ``data`` as is.
    Raises 403 ``support_ended`` for a ticket that no longer holds."""
    ticket = request.headers.get(HEADER)
    if not ticket or data is None or data.user_id is None or _auth_route(request):
        return data
    try:
        payload = jwt.decode(ticket, _key(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise _ended(
            "This support session has ended. Open the school again from the console."
        ) from None
    except jwt.PyJWTError:
        raise _ended("This support session isn't valid.") from None
    if payload.get("typ") != TICKET_TYPE or payload.get("op") != str(data.user_id):
        raise _ended("This support session isn't valid.")

    from core.db import SessionLocal

    db = SessionLocal()
    try:
        operator = (
            db.query(User.is_operator, User.active)
            .filter(User.id == data.user_id)
            .first()
        )
        if operator is None or not operator.is_operator or not operator.active:
            raise _ended("Only operators can open a school.")
        _, support_on = accounts.state_of(db, UUID(payload["school"]))
    finally:
        db.close()
    if not support_on:
        raise _ended(
            "The school's support access has ended. Ask them to turn it on again."
        )
    from api.v1.auth.schemas import TokenData

    return TokenData(user_id=UUID(payload["uid"]), email=payload["email"])
