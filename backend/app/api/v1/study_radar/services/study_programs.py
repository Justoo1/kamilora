"""Client study programs — named packages of studies (config)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import StudyProgram
from ..schemas import StudyProgramCreate, StudyProgramUpdate
from ._scope import get_or_404, scoped


def list_study_programs(
    db: Session,
    *,
    company_id: UUID,
    client_partner_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[StudyProgram]:
    query = scoped(db, StudyProgram, company_id)
    if client_partner_id is not None:
        query = query.filter(StudyProgram.client_partner_id == client_partner_id)
    if not include_inactive:
        query = query.filter(StudyProgram.is_active.is_(True))
    return query.order_by(StudyProgram.name).all()


def get_study_program(
    db: Session, program_id: UUID, *, company_id: UUID
) -> StudyProgram:
    return get_or_404(db, StudyProgram, program_id, company_id, label="Study program")


def create_study_program(
    db: Session, data: StudyProgramCreate, *, company_id: UUID
) -> StudyProgram:
    record = StudyProgram(company_id=company_id, **data.model_dump())
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_study_program(
    db: Session, program_id: UUID, data: StudyProgramUpdate, *, company_id: UUID
) -> StudyProgram:
    record = get_study_program(db, program_id, company_id=company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_study_program(db: Session, program_id: UUID, *, company_id: UUID) -> None:
    record = get_study_program(db, program_id, company_id=company_id)
    db.delete(record)
    safe_commit(db)
