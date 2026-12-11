"""Company scoping, applied once.

Spec 3.7: "every query is scoped by ``company_id`` at the repository layer, not
left to individual endpoints to remember." These two helpers are that layer for
Study Radar — every service reads through them rather than writing its own
``filter(Model.company_id == company_id)``, so a forgotten scope is a missing
import rather than a silent cross-tenant read.
"""

from __future__ import annotations

from typing import TypeVar
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Query, Session

from core.model import BaseModel

T = TypeVar("T", bound=BaseModel)


def scoped(db: Session, model: type[T], company_id: UUID) -> Query[T]:
    """A query over ``model`` restricted to one tenant."""
    return db.query(model).filter(model.company_id == company_id)


def get_or_404(
    db: Session,
    model: type[T],
    record_id: UUID,
    company_id: UUID,
    *,
    label: str | None = None,
) -> T:
    """Fetch one row in this tenant, or 404.

    A row that exists in another company 404s rather than 403s: telling a caller
    "this exists but is not yours" leaks that it exists at all.
    """
    record = scoped(db, model, company_id).filter(model.id == record_id).first()
    if record is None:
        name = label or model.__name__
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": f"{name} not found"},
        )
    return record
