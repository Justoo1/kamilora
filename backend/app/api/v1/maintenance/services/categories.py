from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import MtEquipment, MtEquipmentCategory, MtRequest
from ..schemas import (
    EquipmentCategoryCreate,
    EquipmentCategoryResponse,
    EquipmentCategoryUpdate,
)


def _get_or_404(
    db: Session, category_id: UUID, *, company_id: UUID
) -> MtEquipmentCategory:
    category = (
        db.query(MtEquipmentCategory)
        .filter(
            MtEquipmentCategory.id == category_id,
            MtEquipmentCategory.company_id == company_id,
        )
        .first()
    )
    if category is None:
        raise HTTPException(status_code=404, detail="Equipment category not found.")
    return category


def _with_counts(
    db: Session, category: MtEquipmentCategory
) -> EquipmentCategoryResponse:
    equipment_count = (
        db.query(MtEquipment.id)
        .filter(MtEquipment.category_id == category.id, MtEquipment.active.is_(True))
        .count()
    )
    maintenance_count = (
        db.query(MtRequest.id).filter(MtRequest.category_id == category.id).count()
    )
    return EquipmentCategoryResponse(
        id=category.id,
        name=category.name,
        code_variable=category.code_variable,
        usage_key=category.usage_key,
        technician_user_id=category.technician_user_id,
        note=category.note,
        color=category.color,
        equipment_count=equipment_count,
        maintenance_count=maintenance_count,
    )


def list_categories(
    db: Session, *, company_id: UUID
) -> list[EquipmentCategoryResponse]:
    categories = (
        db.query(MtEquipmentCategory)
        .filter(MtEquipmentCategory.company_id == company_id)
        .order_by(MtEquipmentCategory.name.asc())
        .all()
    )
    return [_with_counts(db, c) for c in categories]


def get_category(
    db: Session, category_id: UUID, *, company_id: UUID
) -> EquipmentCategoryResponse:
    category = _get_or_404(db, category_id, company_id=company_id)
    return _with_counts(db, category)


def create_category(
    db: Session, data: EquipmentCategoryCreate, *, company_id: UUID
) -> EquipmentCategoryResponse:
    category = MtEquipmentCategory(**data.model_dump(), company_id=company_id)
    db.add(category)
    safe_commit(db)
    db.refresh(category)
    return _with_counts(db, category)


def update_category(
    db: Session,
    category_id: UUID,
    data: EquipmentCategoryUpdate,
    *,
    company_id: UUID,
) -> EquipmentCategoryResponse:
    category = _get_or_404(db, category_id, company_id=company_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(category, key, value)
    safe_commit(db)
    db.refresh(category)
    return _with_counts(db, category)


def delete_category(db: Session, category_id: UUID, *, company_id: UUID) -> None:
    category = _get_or_404(db, category_id, company_id=company_id)
    has_equipment = (
        db.query(MtEquipment.id).filter(MtEquipment.category_id == category_id).first()
        is not None
    )
    has_requests = (
        db.query(MtRequest.id).filter(MtRequest.category_id == category_id).first()
        is not None
    )
    if has_equipment or has_requests:
        raise HTTPException(
            status_code=409,
            detail=(
                "You cannot delete an equipment category containing equipments "
                "or maintenance requests"
            ),
        )
    db.delete(category)
    safe_commit(db)
