"""Generic "is this row still referenced?" check for delete endpoints.

Promoted from ``products/variant_engine.py``'s D-5 registry
(``_referencing_columns``/``_referenced_ids``, product_template.py 381-418's
``_unlink_or_archive``), which proved the approach for product variants: derive
every FK that could block a delete from live SQLAlchemy metadata instead of a
hand-maintained list, so a new module's reference is counted automatically.

That matters because the 2026-10 cross-module delete audit found the
hand-maintained alternative going stale repeatedly: a service's own pre-delete
check (or its docstring) naming only the FKs known when it was written, while
another module quietly added a new one later with no error, no warning, and no
test to catch it — a record would "delete successfully" while silently
cascading away, or silently orphaning, rows the deleting user never saw.

``ondelete="CASCADE"`` columns are skipped by default, on the assumption that a
CASCADE edge is the parent's own owned composition (line items, junction rows)
meant to disappear with it. Where the audit found that assumption false — a
CASCADE edge that actually reaches an independent business record (e.g. a
study's milestones) — the caller names that child table in ``include_cascade``
so it counts as "in use" too. For a table like ``users``, where *none* of its
CASCADE children are owned composition (they're independent records that
merely cite the user as an actor — a chatter message, a group membership, a
signed-off report), pass ``include_cascade="all"`` instead of enumerating every
one by hand.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .model import Base

GENERIC_IN_USE_MESSAGE = (
    "This record is used by other records and can't be deleted. Archive it instead."
)


def referencing_columns(
    target_table: str, *, include_cascade: Iterable[str] | Literal["all"] = ()
):
    """Every FK column, anywhere in the app's live metadata, pointing at
    ``<target_table>.id`` — minus CASCADE edges (unless named in
    ``include_cascade``, or every one is wanted via ``"all"``). Shared by both
    the single-id check below and ``products/variant_engine.py``'s batch
    ``referenced_ids``."""
    block_all_cascade = include_cascade == "all"
    cascade_names = set() if block_all_cascade else set(include_cascade)
    columns = []
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            if fk.column.table.name != target_table or fk.column.name != "id":
                continue
            is_cascade = (fk.ondelete or "").upper() == "CASCADE"
            if is_cascade and not block_all_cascade and table.name not in cascade_names:
                continue
            columns.append(fk.parent)
    return columns


def referenced_ids(
    db: Session,
    target_table: str,
    ids: Iterable[Any],
    *,
    include_cascade: Iterable[str] | Literal["all"] = (),
) -> set:
    """Which of ``ids`` (rows of ``target_table``) are still referenced —
    batched, for a delete-or-archive sweep over many candidates at once."""
    ids = list(ids)
    if not ids:
        return set()
    found: set = set()
    for column in referencing_columns(target_table, include_cascade=include_cascade):
        remaining = [i for i in ids if i not in found]
        if not remaining:
            break
        rows = db.execute(
            select(column).where(column.in_(remaining)).distinct()
        ).fetchall()
        found |= {row[0] for row in rows}
    return found


def is_referenced(
    db: Session,
    target_table: str,
    record_id: Any,
    *,
    include_cascade: Iterable[str] | Literal["all"] = (),
) -> bool:
    """True if any other table still has a row pointing at ``record_id``."""
    for column in referencing_columns(target_table, include_cascade=include_cascade):
        if (
            db.execute(select(column).where(column == record_id).limit(1)).first()
            is not None
        ):
            return True
    return False


def assert_not_referenced(
    db: Session,
    target_table: str,
    record_id: Any,
    *,
    label: str | None = None,
    include_cascade: Iterable[str] | Literal["all"] = (),
) -> None:
    """Raise 409 if ``record_id`` (a row in ``target_table``) is still in use.

    ``label`` names the record in the message ("This user", "This study"). Call
    this before ``db.delete(obj)`` wherever a delete's own pre-checks can't
    name every FK that could point at it — it supersedes a bespoke check only
    where that check would just be re-deriving the same thing by hand; keep a
    specific, record-naming check (CB-19: "used by 3 studies") wherever one
    already exists, since it tells the caller more than this generic backstop
    can.

    Does not know about rows being deleted together in the same operation: a
    bulk/cascading delete (e.g. a warehouse deleting its own location subtree)
    can false-positive on the parent's own FK into a sibling row that's being
    removed in the same transaction — ``inventory/warehouses.py::delete_warehouse``
    hit exactly this against ``StockWarehouse.view_location_id``/``lot_stock_id``
    pointing into the very subtree it was deleting. Write a targeted check
    instead for that shape, rather than this generic one.
    """
    if is_referenced(db, target_table, record_id, include_cascade=include_cascade):
        subject = label or "This record"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{subject} is used by other records and can't be deleted. Archive it instead.",
        )
