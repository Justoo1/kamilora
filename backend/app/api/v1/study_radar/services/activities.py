"""The activity catalogue — the kinds of work that become milestones."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import MilestoneTemplateLine, StudyActivity, StudyStatus
from ..schemas import StudyActivityCreate, StudyActivityUpdate
from ._scope import get_or_404, scoped


def list_activities(
    db: Session,
    *,
    company_id: UUID,
    status_id: UUID | None = None,
    default_only: bool = False,
    include_inactive: bool = False,
) -> list[StudyActivity]:
    query = scoped(db, StudyActivity, company_id)
    if status_id is not None:
        query = query.filter(StudyActivity.status_id == status_id)
    if default_only:
        query = query.filter(StudyActivity.is_default.is_(True))
    if not include_inactive:
        query = query.filter(StudyActivity.is_active.is_(True))
    return query.order_by(StudyActivity.sequence, StudyActivity.name).all()


def get_activity(db: Session, activity_id: UUID, *, company_id: UUID) -> StudyActivity:
    return get_or_404(db, StudyActivity, activity_id, company_id, label="Activity")


def resolve_by_code(
    db: Session, *, company_id: UUID, code: str
) -> StudyActivity | None:
    return (
        scoped(db, StudyActivity, company_id).filter(StudyActivity.code == code).first()
    )


def _validate_links(
    db: Session,
    *,
    company_id: UUID,
    status_id: UUID | None,
    related_activity_id: UUID | None,
    self_id: UUID | None,
) -> None:
    if status_id is not None:
        get_or_404(db, StudyStatus, status_id, company_id, label="Status")
    if related_activity_id is not None:
        if self_id is not None and related_activity_id == self_id:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "study_activity.self_relation",
                    "message": "an activity cannot be related to itself",
                },
            )
        get_or_404(db, StudyActivity, related_activity_id, company_id, label="Activity")


def create_activity(
    db: Session, data: StudyActivityCreate, *, company_id: UUID
) -> StudyActivity:
    _validate_links(
        db,
        company_id=company_id,
        status_id=data.status_id,
        related_activity_id=data.related_activity_id,
        self_id=None,
    )
    record = StudyActivity(company_id=company_id, **data.model_dump())
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_activity(
    db: Session, activity_id: UUID, data: StudyActivityUpdate, *, company_id: UUID
) -> StudyActivity:
    record = get_activity(db, activity_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    _validate_links(
        db,
        company_id=company_id,
        status_id=payload.get("status_id"),
        related_activity_id=payload.get("related_activity_id"),
        self_id=record.id,
    )
    for field, value in payload.items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_activity(db: Session, activity_id: UUID, *, company_id: UUID) -> None:
    """Delete an activity, refusing while a template still references it.

    Named here rather than left to the RESTRICT constraint for the same reason
    as statuses: the caller is on a configuration screen and can act on the
    list of templates they are told about.
    """
    record = get_activity(db, activity_id, company_id=company_id)

    lines = (
        scoped(db, MilestoneTemplateLine, company_id)
        .filter(MilestoneTemplateLine.activity_id == activity_id)
        .all()
    )
    if lines:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study_activity.in_use",
                "message": (
                    f"this activity is used by {len(lines)} milestone template "
                    "line(s); remove them first"
                ),
            },
        )

    db.delete(record)
    safe_commit(db)
