from typing import Annotated, TypeAlias
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from api.v1.auth.dependencies import CurrentUser
from api.v1.users.models import User
from core.db import get_async_db, get_db

AsyncDbSession: TypeAlias = Annotated[AsyncSession, Depends(get_async_db)]
DbSession: TypeAlias = Annotated[Session, Depends(get_db)]


def get_current_company(
    db: DbSession,
    current_user: CurrentUser,
) -> UUID:
    """The tenant behind the request.

    The two failures below look alike from here and are nothing alike to whoever
    hit them, so they answer differently. ``get_current_user`` only checks the
    JWT's signature — it never asks whether the account still exists — so a
    token can be perfectly valid and point at nobody.
    """
    user = db.query(User).filter(User.id == current_user.user_id).first()

    if user is None:
        # The account is gone: deleted, or the database rebuilt underneath a
        # live browser session. That is an authentication failure, and 401 is
        # what the client already knows how to handle — it refreshes, fails,
        # and sends the person to sign in. As a 403 it surfaced as "No tenant
        # company associated with the current user" printed over the page,
        # which names something the reader has no way to act on and hides the
        # one thing that fixes it. `require_permission` has always answered 401
        # here; this was the outlier.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account no longer exists. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.company_id:
        # The account is real but attached to no tenant, which is a genuine
        # configuration gap an administrator has to close. Signing out and back
        # in changes nothing, so this must not be a 401.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenant company associated with the current user",
        )

    return user.company_id


CurrentCompany: TypeAlias = Annotated[UUID, Depends(get_current_company)]
