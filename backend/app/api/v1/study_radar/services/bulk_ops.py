"""Bulk edits, previewed and audited (spec 9.8).

Three rules, and they are the whole module:

1. **Preview before apply.** The rows a batch would touch and the values it
   would write are computed and stored first. Confirming replays that plan
   rather than re-deriving it, so what lands is what was shown — even if
   something else moved in between.
2. **Never a Core bulk UPDATE.** Every row is loaded and mutated with
   ``setattr``. ``query(...).update({...})`` would be faster and would bypass
   the ORM's attribute history entirely, which means no audit event and no
   chatter entry — spec 9.8 calls this out because it is the obvious shortcut.
   ``test_bulk_update_never_uses_core_update`` greps this package to keep it so.
3. **One ``batch_id`` per batch.** Every audit event the apply writes carries
   it, so "what did that bulk edit do" is one query instead of a guess based on
   timestamps.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from datetime import date as date_type
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..models import (
    BulkOperation,
    BulkOperationKind,
    BulkOperationStatus,
    Study,
    StudyMilestone,
)
from . import chatter_log
from ._scope import get_or_404, scoped

logger = logging.getLogger(__name__)

ENTITY = "sr_bulk_operation"
MILESTONE_ENTITY = "sr_study_milestone"
STUDY_ENTITY = "sr_study"

#: How long a preview is honoured. A plan is a promise about rows as they were;
#: applying an hour-old one would write values computed against a world that has
#: moved. Short enough to mean something, long enough to read the preview.
PREVIEW_TTL = timedelta(minutes=30)

#: The most rows one batch may touch. Not a technical limit -- a blast radius.
#: A mistake in a 50-row batch is a bad afternoon; in a 50,000-row batch it is
#: a restore from backup.
MAX_BATCH_ROWS = 500

#: Study fields a bulk edit may set. Deliberately tiny: `state` moves only
#: through the transition endpoint, and the regulated fields need a reason each.
BULK_STUDY_FIELDS = frozenset(
    {"study_coordinator_id", "lead_technician_id", "wip_status_id"}
)


def _expired(operation: BulkOperation) -> bool:
    return datetime.now(UTC) - operation.previewed_at > PREVIEW_TTL


# ── Preview ───────────────────────────────────────────────────────────────────


def _plan_milestone_date_shift(
    db: Session, *, company_id: UUID, params: dict
) -> list[dict]:
    """Shift estimated dates on the named milestones by N days.

    Milestones with an actual date are skipped, not shifted: those dates are
    evidence of what happened, and a bulk edit is not the place to rewrite them.
    """
    days = int(params.get("days", 0))
    if days == 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.no_change",
                "message": "A shift of zero days would change nothing.",
            },
        )

    milestone_ids = [UUID(str(x)) for x in params.get("milestone_ids", [])]
    study_ids = [UUID(str(x)) for x in params.get("study_ids", [])]
    if not milestone_ids and not study_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.nothing_selected",
                "message": "Name some milestones or some studies.",
            },
        )

    query = scoped(db, StudyMilestone, company_id)
    if milestone_ids:
        query = query.filter(StudyMilestone.id.in_(milestone_ids))
    if study_ids:
        query = query.filter(StudyMilestone.study_id.in_(study_ids))

    plan = []
    for milestone in query.order_by(StudyMilestone.study_id, StudyMilestone.sequence):
        if milestone.date_actual_start or milestone.date_actual_completion:
            continue
        if (
            not milestone.date_estimated_start
            and not milestone.date_estimated_completion
        ):
            continue

        changes = {}
        for field in ("date_estimated_start", "date_estimated_completion"):
            current = getattr(milestone, field)
            if current is not None:
                changes[field] = {
                    "from": current.isoformat(),
                    "to": (current + timedelta(days=days)).isoformat(),
                }
        plan.append(
            {
                "entity_type": MILESTONE_ENTITY,
                "id": str(milestone.id),
                "study_id": str(milestone.study_id),
                "label": f"Milestone {milestone.sequence}",
                "changes": changes,
            }
        )
    return plan


def _plan_milestone_responsible(
    db: Session, *, company_id: UUID, params: dict
) -> list[dict]:
    """Reassign who owns the named milestones."""
    new_owner = params.get("user_responsible_id")
    milestone_ids = [UUID(str(x)) for x in params.get("milestone_ids", [])]
    if not milestone_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.nothing_selected",
                "message": "Name some milestones.",
            },
        )

    plan = []
    for milestone in (
        scoped(db, StudyMilestone, company_id)
        .filter(StudyMilestone.id.in_(milestone_ids))
        .order_by(StudyMilestone.study_id, StudyMilestone.sequence)
    ):
        current = (
            str(milestone.user_responsible_id)
            if milestone.user_responsible_id
            else None
        )
        if current == (str(new_owner) if new_owner else None):
            continue
        plan.append(
            {
                "entity_type": MILESTONE_ENTITY,
                "id": str(milestone.id),
                "study_id": str(milestone.study_id),
                "label": f"Milestone {milestone.sequence}",
                "changes": {
                    "user_responsible_id": {
                        "from": current,
                        "to": str(new_owner) if new_owner else None,
                    }
                },
            }
        )
    return plan


def _plan_study_field_update(
    db: Session, *, company_id: UUID, params: dict
) -> list[dict]:
    """Set one allowed field across several studies."""
    field = str(params.get("field", ""))
    if field not in BULK_STUDY_FIELDS:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.field_not_allowed",
                "message": (
                    f"{field!r} cannot be set in bulk. Allowed: "
                    + ", ".join(sorted(BULK_STUDY_FIELDS))
                    + ". State moves through the transition endpoint, and the "
                    "regulated fields need a reason each."
                ),
                "allowed": sorted(BULK_STUDY_FIELDS),
            },
        )

    value = params.get("value")
    study_ids = [UUID(str(x)) for x in params.get("study_ids", [])]
    if not study_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bulk.nothing_selected", "message": "Name some studies."},
        )

    plan = []
    for study in (
        scoped(db, Study, company_id)
        .filter(Study.id.in_(study_ids))
        .order_by(Study.study_number)
    ):
        current = getattr(study, field)
        current_str = str(current) if current is not None else None
        target_str = str(value) if value is not None else None
        if current_str == target_str:
            continue
        plan.append(
            {
                "entity_type": STUDY_ENTITY,
                "id": str(study.id),
                "study_id": str(study.id),
                "label": study.study_number or study.title,
                "changes": {field: {"from": current_str, "to": target_str}},
            }
        )
    return plan


PLANNERS = {
    BulkOperationKind.milestone_date_shift: _plan_milestone_date_shift,
    BulkOperationKind.milestone_responsible: _plan_milestone_responsible,
    BulkOperationKind.study_field_update: _plan_study_field_update,
}


def preview(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> BulkOperation:
    """Work out what a batch would do, and store the answer.

    Nothing is written to the target rows. The plan is what ``apply`` replays,
    which is why a caller can trust the preview they were shown.
    """
    planner = PLANNERS.get(data.kind)
    if planner is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.kind_not_supported",
                "message": f"{data.kind.value} has no planner.",
            },
        )

    plan = planner(db, company_id=company_id, params=dict(data.params or {}))

    if len(plan) > MAX_BATCH_ROWS:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.too_many_rows",
                "message": (
                    f"This would change {len(plan)} rows; the limit is "
                    f"{MAX_BATCH_ROWS}. Narrow the selection — a mistake at this "
                    "size is a restore from backup, not an undo."
                ),
                "affected": len(plan),
                "limit": MAX_BATCH_ROWS,
            },
        )

    operation = BulkOperation(
        company_id=company_id,
        kind=data.kind,
        status=BulkOperationStatus.previewed,
        params=dict(data.params or {}),
        plan=plan,
        batch_id=uuid4(),
        requested_by_id=actor_id,
        affected_count=len(plan),
        reason=data.reason,
    )
    db.add(operation)
    safe_flush(db)

    # A preview changes nothing, so nothing is posted to any study's thread.
    # The operation row itself is the record that somebody looked.
    safe_commit(db)
    db.refresh(operation)
    return operation


# ── Apply ─────────────────────────────────────────────────────────────────────


def _render_movement(db: Session, row: object, field: str, raw: str | None) -> str:
    """A plan's raw JSON value, rendered for the batch note.

    The plan stores ``_id`` fields as plain id strings -- ``_apply_entry``
    needs exactly that to set the column -- so by the time the note is built
    there is no UUID *instance* left to catch, only a string that looks like
    one. For those fields this names the row ``field`` points at, the same
    way ``chatter_log.resolve`` would if the plan still held a real UUID.
    """
    if raw and field.endswith("_id"):
        from api.v1.chatter.tracking import _display_name, _fk_target

        target = _fk_target(row, field)
        if target is not None:
            try:
                return _display_name(db, target, UUID(raw))
            except (TypeError, ValueError):
                pass
    return chatter_log.render(raw)


def _apply_entry(db: Session, entry: dict, *, company_id: UUID) -> object | None:
    """Load one row and mutate it with ``setattr``.

    Never ``query(...).update({...})``. A Core bulk UPDATE bypasses the ORM's
    attribute history, which means no audit event and no chatter entry -- and
    the whole point of a bulk operation being auditable is that it leaves the
    same trail a hand edit would.
    """
    model = StudyMilestone if entry["entity_type"] == MILESTONE_ENTITY else Study
    row = (
        db.query(model)
        .filter(model.id == UUID(entry["id"]), model.company_id == company_id)
        .first()
    )
    if row is None:
        return None

    for field, movement in entry["changes"].items():
        target = movement["to"]
        current = getattr(row, field)

        # The plan holds JSON; the column wants a date or a UUID.
        if isinstance(current, date_type) or field.startswith("date_"):
            target = date_type.fromisoformat(target) if target else None
        elif field.endswith("_id"):
            target = UUID(target) if target else None

        setattr(row, field, target)

    if hasattr(row, "version") and row.version is not None:
        row.version += 1
    return row


def apply(
    db: Session, operation_id: UUID, *, company_id: UUID, actor_id: UUID
) -> BulkOperation:
    """Replay a preview's plan, in one transaction.

    Either every row in the batch changes or none does. A half-applied bulk edit
    is worse than a refused one: nobody can tell which half.
    """
    operation = get_or_404(
        db, BulkOperation, operation_id, company_id, label="Bulk operation"
    )

    if operation.status is not BulkOperationStatus.previewed:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "bulk.already_decided",
                "message": (
                    f"This batch is already {operation.status.value}. Preview a "
                    "new one rather than re-applying a finished batch."
                ),
            },
        )

    if _expired(operation):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "bulk.preview_expired",
                "message": (
                    "This preview is more than 30 minutes old. Take a fresh one "
                    "-- applying a stale plan would write values computed "
                    "against a world that has moved."
                ),
            },
        )

    plan = list(operation.plan or [])
    if not plan:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "bulk.nothing_to_do",
                "message": "This preview found no rows to change.",
            },
        )

    applied = 0
    by_study: dict[UUID, list[str]] = {}
    try:
        for entry in plan:
            row = _apply_entry(db, entry, company_id=company_id)
            if row is None:
                # Deleted since the preview. Skipped rather than failing the
                # batch: the caller asked for this row to change, and it is
                # gone, which is a weaker version of the same outcome.
                continue

            # Gathered per study rather than posted per row. Chatter's listener
            # is blind to this path anyway -- `_apply_entry` writes through the
            # ORM, but a forty-row date shift posted as forty separate notes
            # would bury the one fact worth reading, which is that a batch ran.
            by_study.setdefault(UUID(entry["study_id"]), []).append(
                entry["label"]
                + ": "
                + ", ".join(
                    f"{field} {_render_movement(db, row, field, movement['from'])} → "
                    f"{_render_movement(db, row, field, movement['to'])}"
                    for field, movement in entry["changes"].items()
                )
            )
            applied += 1

        operation.status = BulkOperationStatus.applied
        operation.applied_at = datetime.now(UTC)
        operation.applied_by_id = actor_id
        operation.affected_count = applied

        for study_id, lines in by_study.items():
            body = (
                f"Bulk operation — {operation.kind.value}: "
                f"{len(lines)} row(s) changed.\n"
                + "\n".join(f"· {line}" for line in lines)
                + f"\nBatch {operation.batch_id}"
            )
            if operation.reason:
                body += f"\nReason: {operation.reason}"
            chatter_log.log(
                db,
                company_id=company_id,
                res_id=study_id,
                actor_id=actor_id,
                body=body,
            )
        safe_commit(db)

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 -- the batch records its own failure
        db.rollback()
        operation = get_or_404(
            db, BulkOperation, operation_id, company_id, label="Bulk operation"
        )
        operation.status = BulkOperationStatus.failed
        operation.error_message = f"{type(exc).__name__}: {exc}"[:4000]
        logger.exception("study_radar bulk operation %s failed", operation_id)
        safe_commit(db)

    db.refresh(operation)
    return operation


def cancel(
    db: Session, operation_id: UUID, *, company_id: UUID, actor_id: UUID
) -> BulkOperation:
    """Discard a preview. Nothing was written, so nothing is undone."""
    operation = get_or_404(
        db, BulkOperation, operation_id, company_id, label="Bulk operation"
    )
    if operation.status is not BulkOperationStatus.previewed:
        return operation

    # Cancelling a preview touches no study, so again nothing is posted.
    operation.status = BulkOperationStatus.cancelled
    safe_commit(db)
    db.refresh(operation)
    return operation


def list_operations(
    db: Session,
    *,
    company_id: UUID,
    status: BulkOperationStatus | None = None,
    limit: int = 50,
) -> list[BulkOperation]:
    query = scoped(db, BulkOperation, company_id)
    if status is not None:
        query = query.filter(BulkOperation.status == status)
    return query.order_by(BulkOperation.previewed_at.desc()).limit(limit).all()


def get_operation(
    db: Session, operation_id: UUID, *, company_id: UUID
) -> BulkOperation:
    return get_or_404(
        db, BulkOperation, operation_id, company_id, label="Bulk operation"
    )
