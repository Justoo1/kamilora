from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import MtRequest, MtStage
from ..schemas import StageCreate, StageUpdate


def _get_or_404(db: Session, stage_id: UUID, *, company_id: UUID) -> MtStage:
    stage = (
        db.query(MtStage)
        .filter(MtStage.id == stage_id, MtStage.company_id == company_id)
        .first()
    )
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found.")
    return stage


def list_stages(db: Session, *, company_id: UUID) -> list[MtStage]:
    return (
        db.query(MtStage)
        .filter(MtStage.company_id == company_id)
        .order_by(MtStage.sequence.asc())
        .all()
    )


def create_stage(db: Session, data: StageCreate, *, company_id: UUID) -> MtStage:
    stage = MtStage(**data.model_dump(), company_id=company_id)
    db.add(stage)
    safe_commit(db)
    db.refresh(stage)
    return stage


def update_stage(
    db: Session, stage_id: UUID, data: StageUpdate, *, company_id: UUID
) -> MtStage:
    stage = _get_or_404(db, stage_id, company_id=company_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(stage, key, value)
    safe_commit(db)
    db.refresh(stage)
    return stage


def delete_stage(db: Session, stage_id: UUID, *, company_id: UUID) -> None:
    stage = _get_or_404(db, stage_id, company_id=company_id)
    in_use = (
        db.query(MtRequest.id)
        .filter(MtRequest.stage_id == stage_id, MtRequest.company_id == company_id)
        .first()
        is not None
    )
    if in_use:
        raise HTTPException(
            status_code=409,
            detail="You cannot delete a stage that has maintenance requests in it.",
        )
    db.delete(stage)
    safe_commit(db)
