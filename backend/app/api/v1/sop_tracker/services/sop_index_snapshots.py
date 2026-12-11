"""SOP index snapshots — a frozen, named copy of the SOP index report
(Reports > SOP index > Snapshots), generated on demand by an admin. See
docs/SOP_INDEX_SNAPSHOTS_DESIGN.md.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import extract
from sqlalchemy.orm import Session, joinedload

from core.db import safe_commit

from ..models import (
    SopIndexSnapshot,
    SopIndexSnapshotCategory,
    SopIndexSnapshotDocument,
)
from .reports import sop_index_report

# Cleanup policy (see design doc §Decisions): snapshots older than this are
# pruned by the daily reconciliation task. Hardcoded — nothing today calls
# for per-tenant configurability.
SNAPSHOT_RETENTION_MONTHS = 24


def _default_snapshot_name() -> str:
    """'<Month> <Year> SOP Index' — no admin input needed, matching the old
    Odoo generator which never prompted for a name either."""
    return f"{datetime.now(UTC):%B %Y} SOP Index"


def _build_categories(
    db: Session, *, snapshot: SopIndexSnapshot, company_id: UUID
) -> None:
    """(Re)populate `snapshot.categories` from the live index report. Caller
    flushes/commits."""
    snapshot.categories = []
    for cat in sop_index_report(
        db, company_id=company_id, include_internal=snapshot.include_internal
    ):
        snapshot_cat = SopIndexSnapshotCategory(
            company_id=company_id,
            type_id=cat["type_id"],
            type_name=cat["type_name"],
            code_prefix=cat["code_prefix"],
            is_internal=cat["is_internal"],
        )
        snapshot_cat.documents = [
            SopIndexSnapshotDocument(
                company_id=company_id,
                document_id=doc["id"],
                name=doc["name"],
                code=doc["code"],
            )
            for doc in cat["documents"]
        ]
        snapshot.categories.append(snapshot_cat)


def _find_snapshot_for_current_month(
    db: Session, *, company_id: UUID
) -> SopIndexSnapshot | None:
    now = datetime.now(UTC)
    return (
        db.query(SopIndexSnapshot)
        .filter(
            SopIndexSnapshot.company_id == company_id,
            extract("year", SopIndexSnapshot.created_at) == now.year,
            extract("month", SopIndexSnapshot.created_at) == now.month,
        )
        .order_by(SopIndexSnapshot.created_at.desc())
        .first()
    )


def create_sop_index_snapshot(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    name: str | None,
    include_internal: bool,
) -> SopIndexSnapshot:
    """Auto-named calls (name=None, the only path the UI uses) upsert: a
    second "Generate" in the same month updates that month's existing
    snapshot in place rather than creating a duplicate — matching the old
    Odoo generator's one-record-per-month behavior. An explicit name always
    creates a new record."""
    if name is None:
        existing = _find_snapshot_for_current_month(db, company_id=company_id)
        if existing is not None:
            existing.include_internal = include_internal
            existing.generated_by_id = user_id
            _build_categories(db, snapshot=existing, company_id=company_id)
            safe_commit(db)
            db.refresh(existing)
            return existing
        name = _default_snapshot_name()

    snapshot = SopIndexSnapshot(
        company_id=company_id,
        name=name,
        include_internal=include_internal,
        generated_by_id=user_id,
    )
    db.add(snapshot)
    db.flush()
    _build_categories(db, snapshot=snapshot, company_id=company_id)
    safe_commit(db)
    db.refresh(snapshot)
    return snapshot


def _get_snapshot(
    db: Session, *, snapshot_id: UUID, company_id: UUID
) -> SopIndexSnapshot:
    row = (
        db.query(SopIndexSnapshot)
        .options(
            joinedload(SopIndexSnapshot.categories).joinedload(
                SopIndexSnapshotCategory.documents
            )
        )
        .filter(
            SopIndexSnapshot.id == snapshot_id,
            SopIndexSnapshot.company_id == company_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return row


def get_sop_index_snapshot(
    db: Session, *, snapshot_id: UUID, company_id: UUID
) -> SopIndexSnapshot:
    return _get_snapshot(db, snapshot_id=snapshot_id, company_id=company_id)


def list_sop_index_snapshots(db: Session, *, company_id: UUID) -> list[dict]:
    rows = (
        db.query(SopIndexSnapshot)
        .options(joinedload(SopIndexSnapshot.categories))
        .filter(SopIndexSnapshot.company_id == company_id)
        .order_by(SopIndexSnapshot.created_at.desc())
        .all()
    )
    items = []
    for row in rows:
        items.append(
            {
                "id": row.id,
                "name": row.name,
                "include_internal": row.include_internal,
                "category_count": len(row.categories),
                "document_count": sum(len(c.documents) for c in row.categories),
                "generated_by_id": row.generated_by_id,
                "last_printed_at": row.last_printed_at,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
        )
    return items


def regenerate_sop_index_snapshot(
    db: Session, *, snapshot_id: UUID, company_id: UUID
) -> SopIndexSnapshot:
    snapshot = _get_snapshot(db, snapshot_id=snapshot_id, company_id=company_id)
    _build_categories(db, snapshot=snapshot, company_id=company_id)
    safe_commit(db)
    db.refresh(snapshot)
    return snapshot


def mark_sop_index_snapshot_printed(
    db: Session, *, snapshot_id: UUID, company_id: UUID
) -> SopIndexSnapshot:
    snapshot = _get_snapshot(db, snapshot_id=snapshot_id, company_id=company_id)
    snapshot.last_printed_at = datetime.now(UTC)
    safe_commit(db)
    db.refresh(snapshot)
    return snapshot


def delete_sop_index_snapshot(
    db: Session, *, snapshot_id: UUID, company_id: UUID
) -> None:
    snapshot = _get_snapshot(db, snapshot_id=snapshot_id, company_id=company_id)
    db.delete(snapshot)
    safe_commit(db)


def prune_expired_sop_index_snapshots(db: Session) -> int:
    """Delete snapshots older than SNAPSHOT_RETENTION_MONTHS, across all
    tenants. Called from the daily reconciliation task. Returns the count
    deleted."""
    cutoff = datetime.now(UTC) - timedelta(days=SNAPSHOT_RETENTION_MONTHS * 30)
    deleted = (
        db.query(SopIndexSnapshot)
        .filter(SopIndexSnapshot.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    return deleted
