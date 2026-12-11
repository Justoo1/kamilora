"""Milestone date-change requests (spec 5.5).

The legacy version was three loose fields on the milestone —
``requested_date_estimated_start``, ``_completion`` and
``reason_for_requested_date_changes`` — and an ``approve_requested_dates``
method that copied them across and blanked them. That shape cannot record who
approved a change, when, or that a request was ever refused: a rejection simply
looked like a request that had never been made.

Here the request is the record. Approving it applies the dates and keeps the
row; rejecting it keeps the row too, with the reason it was refused.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..models import (
    ChangeRequestStatus,
    MilestoneDateChangeRequest,
    StudyMilestone,
)
from . import chatter_log
from ._scope import get_or_404, scoped
from .milestones import get_milestone

ENTITY = "sr_milestone_date_change_request"


def list_requests(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID | None = None,
    milestone_id: UUID | None = None,
    status: ChangeRequestStatus | None = None,
) -> list[MilestoneDateChangeRequest]:
    query = scoped(db, MilestoneDateChangeRequest, company_id)
    if milestone_id is not None:
        query = query.filter(MilestoneDateChangeRequest.milestone_id == milestone_id)
    if study_id is not None:
        query = query.join(
            StudyMilestone,
            MilestoneDateChangeRequest.milestone_id == StudyMilestone.id,
        ).filter(StudyMilestone.study_id == study_id)
    if status is not None:
        query = query.filter(MilestoneDateChangeRequest.status == status)
    return query.order_by(MilestoneDateChangeRequest.created_at.desc()).all()


def _open_request_for(
    db: Session, milestone_id: UUID, *, company_id: UUID
) -> MilestoneDateChangeRequest | None:
    return (
        scoped(db, MilestoneDateChangeRequest, company_id)
        .filter(
            MilestoneDateChangeRequest.milestone_id == milestone_id,
            MilestoneDateChangeRequest.status == ChangeRequestStatus.pending,
        )
        .first()
    )


def submit(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> MilestoneDateChangeRequest:
    """Ask for a milestone's estimated dates to be moved.

    One open request per milestone. Two people asking for different dates at
    once gives an approver no way to decide which they are agreeing to — the
    second asker is told to wait rather than silently queued.
    """
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)

    if milestone.date_actual_completion is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "change_request.milestone_complete",
                "message": (
                    "This milestone is already complete. Its estimated dates are "
                    "now history; correct the actual dates instead."
                ),
            },
        )

    if _open_request_for(db, milestone.id, company_id=company_id) is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "change_request.already_open",
                "message": (
                    "There is already an open date-change request on this "
                    "milestone. It has to be decided before another is raised."
                ),
            },
        )

    request = MilestoneDateChangeRequest(
        company_id=company_id,
        milestone_id=milestone.id,
        requested_by_id=actor_id,
        requested_estimated_start=data.requested_estimated_start,
        requested_estimated_completion=data.requested_estimated_completion,
        reason=data.reason,
    )
    db.add(request)
    safe_flush(db)

    chatter_log.log(
        db,
        company_id=company_id,
        res_id=milestone.study_id,
        actor_id=actor_id,
        body=(
            "Date change requested: "
            f"{chatter_log.render(request.requested_estimated_start)} → "
            f"{chatter_log.render(request.requested_estimated_completion)}"
            f"\nReason: {request.reason}"
        ),
    )
    safe_commit(db)
    db.refresh(request)
    return request


def _decide(
    db: Session,
    request_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    outcome: ChangeRequestStatus,
    note: str | None,
) -> MilestoneDateChangeRequest:
    request = get_or_404(
        db,
        MilestoneDateChangeRequest,
        request_id,
        company_id,
        label="Date change request",
    )
    if request.status is not ChangeRequestStatus.pending:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "change_request.already_decided",
                "message": (
                    f"This request was already {request.status.value}. Raise a "
                    "new one rather than overwriting the decision."
                ),
            },
        )

    request.status = outcome
    request.decided_by_id = actor_id
    request.decided_at = datetime.now(UTC)
    request.decision_note = note
    return request


def approve(
    db: Session,
    request_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    note: str | None = None,
) -> MilestoneDateChangeRequest:
    """Accept a request and apply its dates.

    The requester's reason travels onto the milestone's audit entry, so the
    trail says why the date moved without anyone having to open the request.
    """
    request = _decide(
        db,
        request_id,
        company_id=company_id,
        actor_id=actor_id,
        outcome=ChangeRequestStatus.approved,
        note=note,
    )
    milestone = get_or_404(
        db, StudyMilestone, request.milestone_id, company_id, label="Milestone"
    )

    changes: dict[str, tuple] = {}
    if request.requested_estimated_start is not None:
        changes["date_estimated_start"] = (
            milestone.date_estimated_start,
            request.requested_estimated_start,
        )
        milestone.date_estimated_start = request.requested_estimated_start
    if request.requested_estimated_completion is not None:
        changes["date_estimated_completion"] = (
            milestone.date_estimated_completion,
            request.requested_estimated_completion,
        )
        milestone.date_estimated_completion = request.requested_estimated_completion

    if changes:
        milestone.version += 1

    # Two reasons, and they belong to different people. The request's own was
    # written when it was raised; `note` is the approver's. Recording only one
    # would drop half the decision.
    body = "Date change approved.\n" + "\n".join(
        f"{field}: {chatter_log.render(old)} → {chatter_log.render(new)}"
        for field, (old, new) in changes.items()
    )
    body += f"\nRequested because: {request.reason}"
    if note:
        body += f"\nApprover's note: {note}"
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=milestone.study_id,
        actor_id=actor_id,
        body=body,
    )
    safe_commit(db)
    db.refresh(request)
    return request


def reject(
    db: Session,
    request_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    note: str,
) -> MilestoneDateChangeRequest:
    """Refuse a request, keeping the record of it.

    ``note`` is required. A refusal without a stated reason tells the requester
    nothing, and tells an inspector less.
    """
    request = _decide(
        db,
        request_id,
        company_id=company_id,
        actor_id=actor_id,
        outcome=ChangeRequestStatus.rejected,
        note=note,
    )
    milestone = db.get(StudyMilestone, request.milestone_id)
    if milestone is not None:
        body = f"Date change rejected.\nRequested because: {request.reason}"
        if note:
            body += f"\nApprover's note: {note}"
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=milestone.study_id,
            actor_id=actor_id,
            body=body,
        )
    safe_commit(db)
    db.refresh(request)
    return request
