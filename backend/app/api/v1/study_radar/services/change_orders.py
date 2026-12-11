"""Change orders: work agreed after the study was won (spec 4.2).

The legacy model was a bare list of priced lines hanging off the study, summed
straight into its value. There was no status, so a half-written change order
moved recognised revenue the moment somebody added a line; and no approver, so
afterwards nothing recorded who had agreed to it.

Here a change order is ``draft`` until somebody with ``manage_costing``
approves it, and only approved orders reach ``study_value``. Approving is one
transaction: the order's status, the study's value and the audit entries either
all land or none do.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush

from ..models import (
    ChangeOrderStatus,
    Study,
    StudyChangeOrder,
    StudyChangeOrderLine,
)
from . import chatter_log, financials
from ._scope import get_or_404, scoped

ENTITY = "sr_study_change_order"
LINE_ENTITY = "sr_study_change_order_line"

#: Fields a PATCH may touch. `total_value` is absent: it is the sum of the
#: lines, and a caller who could set it directly could make it disagree with
#: them. `status` is absent because approval is its own audited endpoint.
CHANGE_ORDER_WRITABLE = frozenset({"name", "notes"})


def _query(db: Session, company_id: UUID):
    return scoped(db, StudyChangeOrder, company_id).options(
        selectinload(StudyChangeOrder.lines)
    )


def list_change_orders(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID | None = None,
    status: ChangeOrderStatus | None = None,
) -> list[StudyChangeOrder]:
    query = _query(db, company_id)
    if study_id is not None:
        query = query.filter(StudyChangeOrder.study_id == study_id)
    if status is not None:
        query = query.filter(StudyChangeOrder.status == status)
    return query.order_by(StudyChangeOrder.created_at).all()


def get_change_order(
    db: Session, change_order_id: UUID, *, company_id: UUID
) -> StudyChangeOrder:
    order = (
        _query(db, company_id).filter(StudyChangeOrder.id == change_order_id).first()
    )
    if order is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Change order not found"},
        )
    return order


def _recompute_total(order: StudyChangeOrder) -> Decimal:
    """Keep the header in step with its lines.

    Stored rather than summed on read because an invoice raised against a change
    order has to keep matching the figure that was approved, even if somebody
    later edits a line.
    """
    total = sum((Decimal(line.price or 0) for line in order.lines), Decimal("0"))
    order.total_value = total
    return total


def _assert_draft(order: StudyChangeOrder) -> None:
    """Refuse edits to a decided order.

    An approved change order is part of the study's agreed value. Changing it
    after the fact would move recognised revenue with no record of a decision;
    the answer is a new change order, which is what the sponsor signed anyway.
    """
    if order.status is not ChangeOrderStatus.draft:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "change_order.not_draft",
                "message": (
                    f"This change order is {order.status.value}. Raise a new one "
                    "rather than editing an agreed value."
                ),
            },
        )


def create_change_order(
    db: Session, study_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> StudyChangeOrder:
    study = get_or_404(db, Study, study_id, company_id, label="Study")

    order = StudyChangeOrder(
        company_id=company_id,
        study_id=study.id,
        name=data.name,
        notes=data.notes,
    )
    for index, line in enumerate(data.lines, start=1):
        order.lines.append(
            StudyChangeOrderLine(
                company_id=company_id,
                description=line.description,
                price=line.price,
                sequence=line.sequence or index * 10,
            )
        )
    _recompute_total(order)

    db.add(order)
    safe_flush(db)

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=order.study_id,
        actor_id=actor_id,
        what=f"Change order “{order.name}” ({order.total_value})",
    )
    safe_commit(db)
    db.refresh(order)
    return order


def update_change_order(
    db: Session,
    change_order_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyChangeOrder:
    order = get_change_order(db, change_order_id, company_id=company_id)
    _assert_draft(order)

    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    reason = payload.pop("reason", None)
    lines = payload.pop("lines", None)

    if expected_version is not None and order.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "change_order.version_conflict",
                "message": (
                    "This change order was changed by someone else while you "
                    "were editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": order.version,
            },
        )

    rejected = set(payload) - CHANGE_ORDER_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "change_order.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". The total is the sum of the lines; approval is its own "
                    "endpoint."
                ),
                "fields": sorted(rejected),
            },
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(order, field)
        if old != new:
            changes[field] = (old, new)
            setattr(order, field, new)

    if lines is not None:
        # Replaced wholesale rather than diffed: a change order's lines are one
        # agreed quotation, and a partial edit has no meaning the sponsor would
        # recognise.
        old_total = Decimal(order.total_value or 0)
        order.lines.clear()
        db.flush()
        for index, line in enumerate(lines, start=1):
            order.lines.append(
                StudyChangeOrderLine(
                    company_id=company_id,
                    description=line["description"],
                    price=line["price"],
                    sequence=line.get("sequence") or index * 10,
                )
            )
        new_total = _recompute_total(order)
        if old_total != new_total:
            changes["total_value"] = (old_total, new_total)

    if changes:
        order.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=order.study_id,
        changes=changes,
        actor_id=actor_id,
        what=f"Change order “{order.name}”",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(order)
    return order


def approve(
    db: Session,
    change_order_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    reason: str,
) -> StudyChangeOrder:
    """Agree a change order, and move the study's value with it.

    One transaction. The legacy code updated the study's value in a ``write()``
    override that could succeed while the rest of the request failed, so a study
    could carry a value no change order accounted for.
    """
    order = get_change_order(db, change_order_id, company_id=company_id)
    _assert_draft(order)

    if not order.lines:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "change_order.empty",
                "message": (
                    "A change order with no lines has nothing to approve. Its "
                    "value would be zero."
                ),
            },
        )

    study = get_or_404(db, Study, order.study_id, company_id, label="Study")

    order.status = ChangeOrderStatus.approved
    order.approved_by_id = actor_id
    order.approved_at = datetime.now(UTC)
    order.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=order.study_id,
        changes={"status": (ChangeOrderStatus.draft, ChangeOrderStatus.approved)},
        actor_id=actor_id,
        what=f"Change order “{order.name}”",
        reason=reason,
    )
    financials.apply_change_order_total(
        db, study, company_id=company_id, actor_id=actor_id, reason=reason
    )
    safe_commit(db)
    db.refresh(order)
    return order


def cancel(
    db: Session,
    change_order_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    reason: str,
) -> StudyChangeOrder:
    """Withdraw a change order, taking its value back out if it was approved.

    Cancelling is kept rather than deleting: "this was agreed and then undone"
    and "this never existed" are different facts, and only one of them explains
    a study whose value moved twice.
    """
    order = get_change_order(db, change_order_id, company_id=company_id)
    if order.status is ChangeOrderStatus.cancelled:
        return order

    was = order.status
    study = get_or_404(db, Study, order.study_id, company_id, label="Study")

    order.status = ChangeOrderStatus.cancelled
    # The CHECK insists a non-approved order carries no approver, so clearing
    # these is part of the transition rather than tidying.
    order.approved_by_id = None
    order.approved_at = None
    order.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=order.study_id,
        changes={"status": (was, ChangeOrderStatus.cancelled)},
        actor_id=actor_id,
        what=f"Change order “{order.name}”",
        reason=reason,
    )
    financials.apply_change_order_total(
        db, study, company_id=company_id, actor_id=actor_id, reason=reason
    )
    safe_commit(db)
    db.refresh(order)
    return order


def delete_change_order(
    db: Session,
    change_order_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> None:
    """Delete a draft change order.

    Only a draft. Anything that has been decided is history, and cancelling
    says so; deleting it would leave a study's value with an unexplained step.
    """
    order = get_change_order(db, change_order_id, company_id=company_id)
    _assert_draft(order)

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=order.study_id,
        actor_id=actor_id,
        what=f"Change order “{order.name}” ({order.total_value})",
        reason=reason,
    )
    db.delete(order)
    safe_commit(db)
