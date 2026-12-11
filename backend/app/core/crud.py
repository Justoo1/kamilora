"""Generic bulk CRUD helpers.

Reusable, model-agnostic operations that any feature module can call instead of
hand-rolling its own bulk insert / delete loop. They follow the same conventions
as the service layer:

  * keyword-only arguments after the model class
  * optional ``company_id`` for tenant scoping (see core.model.BaseModel)
  * commits go through ``core.db.safe_commit`` so DB errors become HTTP errors

Example
-------
    from core import crud
    from api.v1.partners.models import Partner

    rows = crud.bulk_create(
        db, Partner,
        [{"name": "Acme"}, {"name": "Globex"}],
        company_id=company_id,
    )
    deleted = crud.bulk_delete(
        db, Partner,
        [r.id for r in rows],
        company_id=company_id,
    )
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit
from core.model import Base

# Bound to the declarative Base so every ORM model in the platform qualifies,
# while the return type stays as specific as the model passed in.
ModelT = TypeVar("ModelT", bound=Base)


def bulk_create(
    db: Session,
    model: type[ModelT],
    records: Iterable[dict[str, Any]],
    *,
    company_id: UUID | None = None,
) -> list[ModelT]:
    """Insert many rows of ``model`` in one transaction and return them.

    Each item in ``records`` is a field→value mapping used to construct one
    instance. When ``company_id`` is given it is stamped onto every row (only if
    the model actually has that column), so callers don't have to repeat the
    tenant id in every dict and can't accidentally leave it off.

    The returned instances are refreshed after commit, so server-side defaults
    (``id``, ``created_at``, ``updated_at``) are populated. An empty ``records``
    iterable is a no-op that returns ``[]`` without touching the database.
    """
    scope_company = company_id is not None and hasattr(model, "company_id")

    instances: list[ModelT] = []
    for data in records:
        values = dict(data)
        if scope_company:
            values.setdefault("company_id", company_id)
        instances.append(model(**values))

    if not instances:
        return []

    db.add_all(instances)
    safe_commit(db)
    for obj in instances:
        db.refresh(obj)
    return instances


def bulk_delete(
    db: Session,
    model: type[ModelT],
    ids: Sequence[UUID],
    *,
    company_id: UUID | None = None,
) -> int:
    """Delete every ``model`` row whose id is in ``ids`` and return the count.

    Issues a single ``DELETE ... WHERE id IN (...)`` statement rather than
    loading and deleting rows one at a time. When ``company_id`` is given (and
    the model has that column) the delete is additionally scoped to that tenant,
    so ids belonging to another company are silently skipped instead of deleted.

    An empty ``ids`` sequence is a no-op that returns ``0``.
    """
    if not ids:
        return 0

    query = db.query(model).filter(model.id.in_(list(ids)))
    if company_id is not None and hasattr(model, "company_id"):
        query = query.filter(model.company_id == company_id)

    deleted = query.delete(synchronize_session=False)
    safe_commit(db)
    return deleted
