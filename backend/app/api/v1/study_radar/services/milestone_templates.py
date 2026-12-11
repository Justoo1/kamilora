"""Milestone templates — the catalogue a study's default schedule is built from.

A template is created with its lines in one call, because a template with no
lines generates no milestones and is therefore never what the caller meant.
Lines are then edited individually.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit
from core.delete_guard import assert_not_referenced

from ..models import (
    MilestoneTemplate,
    MilestoneTemplateLine,
    ReferenceDomain,
    ReferenceValue,
    StudyActivity,
)
from ..schemas import (
    MilestoneTemplateCreate,
    MilestoneTemplateLineCreate,
    MilestoneTemplateLineUpdate,
    MilestoneTemplateUpdate,
)
from ._scope import get_or_404, scoped


def _with_lines(db: Session, company_id: UUID):
    return scoped(db, MilestoneTemplate, company_id).options(
        selectinload(MilestoneTemplate.lines)
    )


def list_templates(
    db: Session,
    *,
    company_id: UUID,
    study_type_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[MilestoneTemplate]:
    query = _with_lines(db, company_id)
    if study_type_id is not None:
        query = query.filter(MilestoneTemplate.study_type_id == study_type_id)
    if not include_inactive:
        query = query.filter(MilestoneTemplate.is_active.is_(True))
    return query.order_by(MilestoneTemplate.name).all()


def get_template(
    db: Session, template_id: UUID, *, company_id: UUID
) -> MilestoneTemplate:
    record = (
        _with_lines(db, company_id).filter(MilestoneTemplate.id == template_id).first()
    )
    if record is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Milestone template not found"},
        )
    return record


def default_for_study_type(
    db: Session, *, company_id: UUID, study_type_id: UUID | None
) -> MilestoneTemplate | None:
    """The template a new study of this type should use, if one is marked.

    A partial unique index guarantees at most one per type, so this cannot
    silently pick between two.
    """
    if study_type_id is None:
        return None
    return (
        _with_lines(db, company_id)
        .filter(
            MilestoneTemplate.study_type_id == study_type_id,
            MilestoneTemplate.is_default_for_type.is_(True),
            MilestoneTemplate.is_active.is_(True),
        )
        .first()
    )


def _assert_activities_exist(
    db: Session, *, company_id: UUID, activity_ids: set[UUID]
) -> None:
    """Check every referenced activity in one query rather than N.

    A template can carry two dozen lines; validating each with its own SELECT
    turns one request into two dozen round trips.
    """
    wanted = {a for a in activity_ids if a is not None}
    if not wanted:
        return
    found = {
        row.id
        for row in scoped(db, StudyActivity, company_id)
        .filter(StudyActivity.id.in_(wanted))
        .all()
    }
    missing = wanted - found
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone_template.unknown_activity",
                "message": f"{len(missing)} referenced activity/activities not found",
                "activity_ids": [str(a) for a in sorted(missing, key=str)],
            },
        )


def _assert_study_type(
    db: Session, *, company_id: UUID, study_type_id: UUID | None
) -> None:
    if study_type_id is None:
        return
    value = get_or_404(
        db, ReferenceValue, study_type_id, company_id, label="Study type"
    )
    if value.domain != ReferenceDomain.study_type.value:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone_template.not_a_study_type",
                "message": (
                    f"study_type_id must reference a 'study_type' value, "
                    f"got '{value.domain}'"
                ),
            },
        )


def create_template(
    db: Session, data: MilestoneTemplateCreate, *, company_id: UUID
) -> MilestoneTemplate:
    _assert_study_type(db, company_id=company_id, study_type_id=data.study_type_id)
    referenced = {line.activity_id for line in data.lines} | {
        line.previous_activity_id for line in data.lines if line.previous_activity_id
    }
    _assert_activities_exist(db, company_id=company_id, activity_ids=referenced)

    template = MilestoneTemplate(
        company_id=company_id,
        code=data.code,
        name=data.name,
        study_type_id=data.study_type_id,
        is_default_for_type=data.is_default_for_type,
        is_active=data.is_active,
    )
    template.lines = [
        MilestoneTemplateLine(company_id=company_id, **line.model_dump())
        for line in data.lines
    ]
    db.add(template)
    # Template and lines commit together: a template that half-exists would
    # generate a half-schedule (spec 9.7, "never partially commit").
    safe_commit(db)
    db.refresh(template)
    return template


def update_template(
    db: Session, template_id: UUID, data: MilestoneTemplateUpdate, *, company_id: UUID
) -> MilestoneTemplate:
    template = get_template(db, template_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    if "study_type_id" in payload:
        _assert_study_type(
            db, company_id=company_id, study_type_id=payload["study_type_id"]
        )
    for field, value in payload.items():
        setattr(template, field, value)
    safe_commit(db)
    db.refresh(template)
    return template


def delete_template(db: Session, template_id: UUID, *, company_id: UUID) -> None:
    template = get_template(db, template_id, company_id=company_id)
    # Lines cascade (owned composition). StudySchedule.milestone_template_id
    # is SET NULL though -- a study that already used this template to build
    # its schedule would otherwise silently lose that record.
    assert_not_referenced(
        db, "sr_milestone_template", template.id, label="This milestone template"
    )
    db.delete(template)  # lines cascade
    safe_commit(db)


# ── Lines ─────────────────────────────────────────────────────────────────────


def add_line(
    db: Session,
    template_id: UUID,
    data: MilestoneTemplateLineCreate,
    *,
    company_id: UUID,
) -> MilestoneTemplateLine:
    template = get_template(db, template_id, company_id=company_id)
    referenced = {data.activity_id}
    if data.previous_activity_id:
        referenced.add(data.previous_activity_id)
    _assert_activities_exist(db, company_id=company_id, activity_ids=referenced)

    line = MilestoneTemplateLine(
        company_id=company_id, template_id=template.id, **data.model_dump()
    )
    db.add(line)
    safe_commit(db)
    db.refresh(line)
    return line


def update_line(
    db: Session,
    template_id: UUID,
    line_id: UUID,
    data: MilestoneTemplateLineUpdate,
    *,
    company_id: UUID,
) -> MilestoneTemplateLine:
    line = get_or_404(
        db, MilestoneTemplateLine, line_id, company_id, label="Template line"
    )
    if line.template_id != template_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Template line not found on this template",
            },
        )

    payload = data.model_dump(exclude_unset=True)
    previous = payload.get("previous_activity_id")
    if previous is not None:
        if previous == line.activity_id:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "milestone_template.self_dependency",
                    "message": "a line cannot depend on its own activity",
                },
            )
        _assert_activities_exist(db, company_id=company_id, activity_ids={previous})

    for field, value in payload.items():
        setattr(line, field, value)
    safe_commit(db)
    db.refresh(line)
    return line


def delete_line(
    db: Session, template_id: UUID, line_id: UUID, *, company_id: UUID
) -> None:
    line = get_or_404(
        db, MilestoneTemplateLine, line_id, company_id, label="Template line"
    )
    if line.template_id != template_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Template line not found on this template",
            },
        )
    db.delete(line)
    safe_commit(db)
