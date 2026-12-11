"""Equipment register: CRUD, asset-number issuing, and the
next-preventive-maintenance-date computation (spec §3.1-§3.2)."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..models import (
    MaintenanceType,
    MtCategoryCounter,
    MtEquipment,
    MtEquipmentCategory,
    MtRequest,
    MtStage,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    EquipmentCreate,
    EquipmentOption,
    EquipmentResponse,
    EquipmentUpdate,
)

try:
    import psycopg.errors

    _PSYCOPG_LOCK_ERROR = psycopg.errors.LockNotAvailable
except ImportError:  # pragma: no cover - psycopg always present in prod/test images
    psycopg = None
    _PSYCOPG_LOCK_ERROR = None


def _get_or_404(db: Session, equipment_id: UUID, *, company_id: UUID) -> MtEquipment:
    equipment = (
        db.query(MtEquipment)
        .filter(MtEquipment.id == equipment_id, MtEquipment.company_id == company_id)
        .first()
    )
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return equipment


def _get_category_or_404(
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


# ── Asset numbers (spec §3.1) ───────────────────────────────────────────────


def _draw_category_counter(db: Session, category: MtEquipmentCategory) -> int:
    """Row-locked: return the next asset-number sequence value for this
    category, creating its counter row on first use. Mirrors
    `sequences/services.py::_draw_no_gap`'s FOR UPDATE NOWAIT pattern — never
    reuses a number, even after delete or archive.
    """
    counter = (
        db.query(MtCategoryCounter)
        .filter(MtCategoryCounter.category_id == category.id)
        .first()
    )
    if counter is None:
        counter = MtCategoryCounter(
            category_id=category.id, last_value=0, company_id=category.company_id
        )
        db.add(counter)
        safe_flush(db)

    try:
        row = db.execute(
            text(
                "SELECT last_value FROM mt_category_counters WHERE id = :id FOR UPDATE NOWAIT"
            ),
            {"id": counter.id},
        ).one()
    except OperationalError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate == "55P03" or (
            _PSYCOPG_LOCK_ERROR and isinstance(exc.orig, _PSYCOPG_LOCK_ERROR)
        ):
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Asset numbers for this category are being issued concurrently. Please retry.",
            ) from exc
        raise

    next_value = row.last_value + 1
    db.execute(
        text("UPDATE mt_category_counters SET last_value = :v WHERE id = :id"),
        {"v": next_value, "id": counter.id},
    )
    db.flush()
    return next_value


def _format_asset_number(category: MtEquipmentCategory, sequence_value: int) -> str:
    return f"AS-{category.code_variable}-{sequence_value:03d}"


def issue_asset_number(db: Session, category: MtEquipmentCategory) -> str:
    sequence_value = _draw_category_counter(db, category)
    return _format_asset_number(category, sequence_value)


def reassign_asset_number(
    db: Session, equipment_id: UUID, *, company_id: UUID
) -> MtEquipment:
    """Issue a fresh asset number from the equipment's CURRENT category and
    record the old one in chatter (spec §3.1: category changes never
    renumber automatically; this is the explicit opt-in action)."""
    from api.v1.chatter.schemas import MessageCreate
    from api.v1.chatter.services import post_message

    equipment = _get_or_404(db, equipment_id, company_id=company_id)
    category = _get_category_or_404(db, equipment.category_id, company_id=company_id)
    old_number = equipment.asset_number
    equipment.asset_number = issue_asset_number(db, category)
    safe_commit(db)
    db.refresh(equipment)
    post_message(
        db,
        res_model="maintenance_equipment",
        res_id=equipment.id,
        company_id=company_id,
        author_id=None,
        data=MessageCreate(
            body=f"Asset number reassigned: {old_number or '(none)'} -> {equipment.asset_number}"
        ),
        auto_follow=False,
    )
    return equipment


# ── Next preventive-maintenance date (spec §3.2) ────────────────────────────


def recompute_next_action_date(db: Session, equipment: MtEquipment) -> None:
    """Mutates `equipment.next_action_date` in place. Caller flushes/commits."""
    if not equipment.period or equipment.period <= 0:
        equipment.next_action_date = None
        return

    today = date.today()

    latest_done_close = (
        db.query(MtRequest.close_date)
        .join(MtStage, MtRequest.stage_id == MtStage.id)
        .filter(
            MtRequest.equipment_id == equipment.id,
            MtRequest.maintenance_type == MaintenanceType.preventive,
            MtStage.done.is_(True),
            MtRequest.close_date.isnot(None),
        )
        .order_by(MtRequest.close_date.desc())
        .first()
    )
    candidates = [equipment.date_of_calibration]
    if latest_done_close:
        candidates.append(latest_done_close[0])
    candidates = [c for c in candidates if c is not None]
    anchor = max(candidates) if candidates else equipment.effective_date
    next_due = anchor + timedelta(days=equipment.period)

    earliest_open = (
        db.query(MtRequest.request_date)
        .join(MtStage, MtRequest.stage_id == MtStage.id)
        .filter(
            MtRequest.equipment_id == equipment.id,
            MtRequest.maintenance_type == MaintenanceType.preventive,
            MtRequest.archive.is_(False),
            MtStage.done.is_(False),
            MtRequest.close_date.is_(None),
        )
        .order_by(MtRequest.request_date.asc())
        .first()
    )

    if earliest_open:
        next_date = earliest_open[0]
        if next_date > today and (next_date - today).days > 2 * equipment.period:
            next_date = today + timedelta(days=equipment.period)
    else:
        next_date = next_due

    if next_date < today:
        next_date = today

    equipment.next_action_date = next_date


# ── CRUD ─────────────────────────────────────────────────────────────────


def _maintenance_counts(db: Session, equipment_id: UUID) -> tuple[int, int]:
    total = (
        db.query(MtRequest.id).filter(MtRequest.equipment_id == equipment_id).count()
    )
    open_count = (
        db.query(MtRequest.id)
        .join(MtStage, MtRequest.stage_id == MtStage.id)
        .filter(MtRequest.equipment_id == equipment_id, MtStage.done.is_(False))
        .count()
    )
    return total, open_count


def _to_response(
    db: Session, equipment: MtEquipment, *, can_read_cost: bool
) -> EquipmentResponse:
    total, open_count = _maintenance_counts(db, equipment.id)
    data = EquipmentResponse.model_validate(equipment)
    data.maintenance_count = total
    data.maintenance_open_count = open_count
    if not can_read_cost:
        data.cost = None
    return data


#: Sortable columns for `list_equipment`, keyed by the frontend's field name.
#: A `sort` value of `"-name"` means descending; an unrecognized key falls
#: back to the default (`asset_number`), matching `chem_inventory`'s own
#: convention (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`).
EQUIPMENT_SORT_COLUMNS = {
    "asset_number": MtEquipment.asset_number,
    "name": MtEquipment.name,
    "model": MtEquipment.model,
    "serial_no": MtEquipment.serial_no,
    "location": MtEquipment.location,
    "effective_date": MtEquipment.effective_date,
    "warranty_date": MtEquipment.warranty_date,
    "date_of_calibration": MtEquipment.date_of_calibration,
    "next_action_date": MtEquipment.next_action_date,
    "active": MtEquipment.active,
}


def list_equipment(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    category_id: UUID | None = None,
    owner_user_id: UUID | None = None,
    technician_user_id: UUID | None = None,
    team_id: UUID | None = None,
    use_in_pharmacy: bool | None = None,
    status: str | None = None,  # "in_service" | "out_of_service" | "all"
    calibration_due_before: date | None = None,
    can_read_cost: bool = False,
    sort: str | None = None,
) -> list[EquipmentResponse]:
    query = db.query(MtEquipment).filter(MtEquipment.company_id == company_id)

    if status == "out_of_service":
        query = query.filter(MtEquipment.active.is_(False))
    elif status != "all":
        query = query.filter(MtEquipment.active.is_(True))

    if search:
        like = f"%{search}%"
        query = query.filter(
            (MtEquipment.asset_number.ilike(like))
            | (MtEquipment.name.ilike(like))
            | (MtEquipment.serial_no.ilike(like))
            | (MtEquipment.model.ilike(like))
        )
    if category_id:
        query = query.filter(MtEquipment.category_id == category_id)
    if owner_user_id:
        query = query.filter(MtEquipment.owner_user_id == owner_user_id)
    if technician_user_id:
        query = query.filter(MtEquipment.technician_user_id == technician_user_id)
    if team_id:
        query = query.filter(MtEquipment.maintenance_team_id == team_id)
    if use_in_pharmacy is not None:
        query = query.filter(MtEquipment.use_in_pharmacy.is_(use_in_pharmacy))
    if calibration_due_before:
        query = query.filter(MtEquipment.next_action_date <= calibration_due_before)

    if sort:
        key = sort.lstrip("-")
        column = EQUIPMENT_SORT_COLUMNS.get(key, MtEquipment.asset_number)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `MtEquipment.id` is the deterministic tie-breaker: without one, two
        # rows sharing a sort value can swap positions across a page
        # boundary, duplicating or hiding a row.
        query = query.order_by(direction.nulls_last(), MtEquipment.id)
    else:
        query = query.order_by(MtEquipment.asset_number.asc().nulls_last())

    items = query.all()
    return [_to_response(db, e, can_read_cost=can_read_cost) for e in items]


def list_equipment_options(
    db: Session,
    *,
    company_id: UUID,
    usage: str | None = None,
    use_in_pharmacy: bool | None = None,
    q: str | None = None,
    limit: int = 20,
) -> list[EquipmentOption]:
    query = (
        db.query(MtEquipment)
        .join(MtEquipmentCategory, MtEquipment.category_id == MtEquipmentCategory.id)
        .filter(MtEquipment.company_id == company_id, MtEquipment.active.is_(True))
    )
    if usage:
        query = query.filter(MtEquipmentCategory.usage_key == usage)
    if use_in_pharmacy is not None:
        query = query.filter(MtEquipment.use_in_pharmacy.is_(use_in_pharmacy))
    if q:
        like = f"%{q}%"
        query = query.filter(
            (MtEquipment.asset_number.ilike(like)) | (MtEquipment.name.ilike(like))
        )
    items = (
        query.order_by(MtEquipment.asset_number.asc().nulls_last()).limit(limit).all()
    )
    return [
        EquipmentOption(
            id=e.id,
            asset_number=e.asset_number,
            name=e.name,
            serial_no=e.serial_no,
            category=e.category.name if e.category else None,
        )
        for e in items
    ]


def get_equipment(
    db: Session, equipment_id: UUID, *, company_id: UUID, can_read_cost: bool = False
) -> EquipmentResponse:
    equipment = _get_or_404(db, equipment_id, company_id=company_id)
    return _to_response(db, equipment, can_read_cost=can_read_cost)


def create_equipment(
    db: Session, data: EquipmentCreate, *, company_id: UUID, can_read_cost: bool = False
) -> EquipmentResponse:
    category = _get_category_or_404(db, data.category_id, company_id=company_id)
    if data.period and data.period > 0 and data.maintenance_team_id is None:
        raise HTTPException(
            status_code=422,
            detail="A maintenance team is required when preventive maintenance is scheduled.",
        )

    equipment = MtEquipment(**data.model_dump(), company_id=company_id)
    if equipment.technician_user_id is None:
        equipment.technician_user_id = category.technician_user_id
    equipment.asset_number = issue_asset_number(db, category)
    db.add(equipment)
    safe_flush(db)
    recompute_next_action_date(db, equipment)
    safe_commit(db)
    db.refresh(equipment)
    return _to_response(db, equipment, can_read_cost=can_read_cost)


def update_equipment(
    db: Session,
    equipment_id: UUID,
    data: EquipmentUpdate,
    *,
    company_id: UUID,
    can_read_cost: bool = False,
) -> EquipmentResponse:
    equipment = _get_or_404(db, equipment_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True)

    if "category_id" in updates:
        _get_category_or_404(db, updates["category_id"], company_id=company_id)

    new_period = updates.get("period", equipment.period)
    new_team = updates.get("maintenance_team_id", equipment.maintenance_team_id)
    if new_period and new_period > 0 and new_team is None:
        raise HTTPException(
            status_code=422,
            detail="A maintenance team is required when preventive maintenance is scheduled.",
        )

    for key, value in updates.items():
        setattr(equipment, key, value)

    recompute_next_action_date(db, equipment)
    safe_commit(db)
    db.refresh(equipment)
    return _to_response(db, equipment, can_read_cost=can_read_cost)


def set_in_service(
    db: Session, equipment_id: UUID, *, company_id: UUID, in_service: bool
) -> MtEquipment:
    equipment = _get_or_404(db, equipment_id, company_id=company_id)
    equipment.active = in_service
    safe_commit(db)
    db.refresh(equipment)
    return equipment


def delete_equipment(db: Session, equipment_id: UUID, *, company_id: UUID) -> None:
    equipment = _get_or_404(db, equipment_id, company_id=company_id)
    has_requests = (
        db.query(MtRequest.id).filter(MtRequest.equipment_id == equipment_id).first()
        is not None
    )
    if has_requests:
        raise HTTPException(
            status_code=409,
            detail="This equipment has maintenance requests and cannot be deleted. Mark it Out of Service instead.",
        )
    db.delete(equipment)
    safe_commit(db)


def bulk_delete_equipment(
    db: Session, equipment_ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted_ids: list[UUID] = []
    failed: list[BulkDeleteFailure] = []
    for equipment_id in equipment_ids:
        try:
            delete_equipment(db, equipment_id, company_id=company_id)
            deleted_ids.append(equipment_id)
        except HTTPException as exc:
            db.rollback()
            reason = exc.detail if isinstance(exc.detail, str) else "Failed to delete"
            failed.append(BulkDeleteFailure(id=equipment_id, reason=reason))
    return BulkDeleteResult(deleted_ids=deleted_ids, failed=failed)
