"""The status ladder — the ordered stages that drive revenue and the kanban.

Two things this service protects that the legacy system did not:

* **Sequence uniqueness.** ``domain/status_derivation.py`` picks "the
  earliest-sequenced incomplete milestone", so two statuses sharing a sequence
  makes the derived status ambiguous. The database enforces it; this service
  makes a reorder possible without tripping over it mid-way.
* **The percentages.** They are what ``domain/revenue.py`` sums, so a ladder
  that no longer totals 100 quietly misstates every study's recognised revenue.
  It is reported (spec 9.10) rather than rejected, because a ladder is
  necessarily unbalanced part-way through being edited.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.delete_guard import assert_not_referenced

from ..models import (
    InvoiceScheduleTemplate,
    Study,
    StudyActivity,
    StudyInvoiceSchedule,
    StudyMilestone,
    StudyStatus,
)
from ..schemas import StatusLadderCheck, StudyStatusCreate, StudyStatusUpdate
from ._scope import get_or_404, scoped

HUNDRED = Decimal("100")


def list_statuses(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[StudyStatus]:
    query = scoped(db, StudyStatus, company_id)
    if not include_inactive:
        query = query.filter(StudyStatus.is_active.is_(True))
    return query.order_by(StudyStatus.sequence).all()


def get_status(db: Session, status_id: UUID, *, company_id: UUID) -> StudyStatus:
    return get_or_404(db, StudyStatus, status_id, company_id, label="Status")


def resolve_by_code(db: Session, *, company_id: UUID, code: str) -> StudyStatus | None:
    """Look a status up by its stable code, never by its display name.

    The legacy code matched ``status.name like 'Experimental'``; the revenue
    engine keys on ``code`` for exactly this reason (spec 9.5).
    """
    return scoped(db, StudyStatus, company_id).filter(StudyStatus.code == code).first()


def create_status(
    db: Session, data: StudyStatusCreate, *, company_id: UUID
) -> StudyStatus:
    record = StudyStatus(
        company_id=company_id,
        code=data.code,
        name=data.name,
        sequence=data.sequence,
        percentage=Decimal(str(data.percentage)),
        operation=data.operation.value,
        state_association=data.state_association,
        valid_for_reporting=data.valid_for_reporting,
        is_active=data.is_active,
    )
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_status(
    db: Session, status_id: UUID, data: StudyStatusUpdate, *, company_id: UUID
) -> StudyStatus:
    record = get_status(db, status_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)

    for field in ("next_status_id", "previous_status_id"):
        target = payload.get(field)
        if target is not None:
            if target == record.id:
                raise HTTPException(
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "study_status.self_link",
                        "message": f"{field} cannot point at the status itself",
                    },
                )
            get_or_404(db, StudyStatus, target, company_id, label="Status")

    if "percentage" in payload and payload["percentage"] is not None:
        payload["percentage"] = Decimal(str(payload["percentage"]))
    if "operation" in payload and payload["operation"] is not None:
        payload["operation"] = payload["operation"].value

    for field, value in payload.items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_status(db: Session, status_id: UUID, *, company_id: UUID) -> None:
    """Delete a status, refusing while anything still points at it.

    Five tables carry a ``RESTRICT`` FK to ``sr_study_status``: activities,
    studies (their derived ``status_id``), milestones (denormalised from their
    activity), and both invoice-schedule tables' "bill when this status is
    reached" pointer. The database would refuse the delete regardless — but a
    409 naming what still depends on it is far more useful than the generic
    constraint-violation message ``safe_commit`` would otherwise surface, and
    this is a configuration screen where the person deleting can act on that
    list. All five are checked up front so one delete attempt surfaces every
    blocker at once, instead of the caller discovering them one FK at a time.
    """
    record = get_status(db, status_id, company_id=company_id)

    activities = (
        scoped(db, StudyActivity, company_id)
        .filter(StudyActivity.status_id == status_id)
        .all()
    )
    study_count = (
        scoped(db, Study, company_id).filter(Study.status_id == status_id).count()
    )
    milestone_count = (
        scoped(db, StudyMilestone, company_id)
        .filter(StudyMilestone.status_id == status_id)
        .count()
    )
    invoice_template_count = (
        scoped(db, InvoiceScheduleTemplate, company_id)
        .filter(InvoiceScheduleTemplate.status_to_invoice_at_id == status_id)
        .count()
    )
    invoice_schedule_count = (
        scoped(db, StudyInvoiceSchedule, company_id)
        .filter(StudyInvoiceSchedule.status_to_invoice_at_id == status_id)
        .count()
    )

    reasons: list[str] = []
    if activities:
        reasons.append(f"{len(activities)} activity/activities still use this status")
    if study_count:
        reasons.append(f"{study_count} study/studies are currently at this status")
    if milestone_count:
        reasons.append(
            f"{milestone_count} milestone(s) were generated against this status"
        )
    if invoice_template_count:
        reasons.append(
            f"{invoice_template_count} invoice schedule template(s) bill at this status"
        )
    if invoice_schedule_count:
        reasons.append(
            f"{invoice_schedule_count} invoice schedule container(s) bill at this status"
        )

    if reasons:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study_status.in_use",
                "message": (
                    "This status is still in use — "
                    + "; ".join(reasons)
                    + ". Reassign or remove them first."
                ),
                "activities": [a.code for a in activities],
            },
        )

    # The explicit checks above name the 5 RESTRICT dependents; this backstop
    # also catches the ladder's own next/previous SET NULL pointers and a
    # study's manual wip_status_id override, neither of which is RESTRICT.
    assert_not_referenced(db, "sr_study_status", status_id, label="This status")

    db.delete(record)
    safe_commit(db)


def check_ladder(db: Session, *, company_id: UUID) -> StatusLadderCheck:
    """Do the active statuses' percentages add up to 100? (spec 9.10)"""
    total = sum(
        (s.percentage or Decimal(0) for s in list_statuses(db, company_id=company_id)),
        Decimal(0),
    )
    balanced = total == HUNDRED
    return StatusLadderCheck(
        total_percentage=float(total),
        is_balanced=balanced,
        message=(
            "Status percentages sum to 100%."
            if balanced
            else (
                f"Status percentages sum to {total}%, not 100%. Revenue "
                "recognition will be understated or overstated until this is fixed."
            )
        ),
    )
