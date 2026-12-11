"""Maintenance requests: CRUD and the workflow rules in spec §3.4."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Query, Session

from core.db import safe_commit

from ..models import (
    KanbanState,
    MaintenanceType,
    MtEquipment,
    MtRequest,
    MtStage,
    MtTeam,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    RequestCreate,
    RequestUpdate,
)


def _get_or_404(db: Session, request_id: UUID, *, company_id: UUID) -> MtRequest:
    request = (
        db.query(MtRequest)
        .filter(MtRequest.id == request_id, MtRequest.company_id == company_id)
        .first()
    )
    if request is None:
        raise HTTPException(status_code=404, detail="Maintenance request not found.")
    return request


def _get_equipment_or_404(
    db: Session, equipment_id: UUID, *, company_id: UUID
) -> MtEquipment:
    equipment = (
        db.query(MtEquipment)
        .filter(MtEquipment.id == equipment_id, MtEquipment.company_id == company_id)
        .first()
    )
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return equipment


def _first_stage(db: Session, *, company_id: UUID) -> MtStage:
    stage = (
        db.query(MtStage)
        .filter(MtStage.company_id == company_id)
        .order_by(MtStage.sequence.asc())
        .first()
    )
    if stage is None:
        raise HTTPException(
            status_code=409,
            detail="No maintenance stages configured for this company.",
        )
    return stage


def _first_team(db: Session, *, company_id: UUID) -> MtTeam | None:
    return (
        db.query(MtTeam)
        .filter(MtTeam.company_id == company_id, MtTeam.active.is_(True))
        .order_by(MtTeam.name.asc())
        .first()
    )


def _open_requests_query(db: Session, *, company_id: UUID) -> Query:
    """Stage not done, not cancelled — the "To do" universe requests, the
    dashboard, and preventive-generation idempotency checks all filter over.
    """
    return (
        db.query(MtRequest)
        .join(MtStage, MtRequest.stage_id == MtStage.id)
        .filter(
            MtRequest.company_id == company_id,
            MtRequest.archive.is_(False),
            MtStage.done.is_(False),
        )
    )


def _is_owner_or_assignee(request: MtRequest, user_id: UUID) -> bool:
    return request.owner_user_id == user_id or request.user_id == user_id


def _sync_schedule_reminder(
    db: Session, request: MtRequest, *, company_id: UUID, actor_user_id: UUID
) -> None:
    """Create/update/clear the calendar reminder backing `schedule_date`
    (spec §3.4). Best-effort: a calendar failure must not block saving the
    request itself."""
    from api.v1.calendar.models import CalendarEvent
    from api.v1.calendar.schemas import CalendarEventUpdate
    from api.v1.calendar.services.events import create_event_for_record, update_event

    attendees = [uid for uid in (request.user_id, request.owner_user_id) if uid]
    if not attendees:
        attendees = [actor_user_id]

    if request.schedule_date is None:
        if request.calendar_event_id is not None:
            event = (
                db.query(CalendarEvent)
                .filter(CalendarEvent.id == request.calendar_event_id)
                .first()
            )
            if event is not None:
                event.is_cancelled = True
        return

    duration_hours = float(request.duration) if request.duration else 1.0
    end_at = request.schedule_date.replace(microsecond=0) + timedelta(
        hours=duration_hours
    )

    if request.calendar_event_id is None:
        event = create_event_for_record(
            db,
            company_id=company_id,
            res_model="maintenance_request",
            res_id=request.id,
            title=request.name,
            start_at=request.schedule_date,
            end_at=end_at,
            attendee_user_ids=attendees,
            owner_id=actor_user_id,
        )
        request.calendar_event_id = event.id
    else:
        update_event(
            db,
            request.calendar_event_id,
            CalendarEventUpdate(
                title=request.name, start_at=request.schedule_date, end_at=end_at
            ),
            company_id=company_id,
            actor_user_id=actor_user_id,
            enforce_ownership=False,
        )


#: Sortable columns for `list_requests`, keyed by the frontend's field name.
#: A `sort` value of `"-name"` means descending; an unrecognized key falls
#: back to the default (`request_date`), matching `chem_inventory`'s own
#: convention (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`).
REQUEST_SORT_COLUMNS = {
    "name": MtRequest.name,
    "maintenance_type": MtRequest.maintenance_type,
    "priority": MtRequest.priority,
    "request_date": MtRequest.request_date,
    "schedule_date": MtRequest.schedule_date,
    "close_date": MtRequest.close_date,
    "kanban_state": MtRequest.kanban_state,
}


def list_requests(
    db: Session,
    *,
    company_id: UUID,
    mine_user_id: UUID | None = None,
    to_do: bool = False,
    blocked: bool = False,
    ready: bool = False,
    high_priority: bool = False,
    unscheduled: bool = False,
    cancelled: bool | None = None,
    equipment_id: UUID | None = None,
    category_id: UUID | None = None,
    team_id: UUID | None = None,
    technician_user_id: UUID | None = None,
    stage_id: UUID | None = None,
    maintenance_type: MaintenanceType | None = None,
    sort: str | None = None,
) -> list[MtRequest]:
    query = db.query(MtRequest).filter(MtRequest.company_id == company_id)

    if cancelled is True:
        query = query.filter(MtRequest.archive.is_(True))
    elif cancelled is not True:
        query = query.filter(MtRequest.archive.is_(False))

    if mine_user_id:
        query = query.filter(
            (MtRequest.owner_user_id == mine_user_id)
            | (MtRequest.user_id == mine_user_id)
        )
    if to_do:
        # "To do": still in a non-terminal stage — the default open-work view.
        query = query.join(MtStage, MtRequest.stage_id == MtStage.id).filter(
            MtStage.done.is_(False)
        )
    if blocked:
        query = query.filter(MtRequest.kanban_state == KanbanState.blocked)
    if ready:
        # "Ready": flagged ready for its next stage (kanban_state), distinct
        # from the stage itself being terminal (MtStage.done).
        query = query.filter(MtRequest.kanban_state == KanbanState.done)
    if high_priority:
        query = query.filter(MtRequest.priority == 3)
    if unscheduled:
        query = query.filter(MtRequest.schedule_date.is_(None))
    if equipment_id:
        query = query.filter(MtRequest.equipment_id == equipment_id)
    if category_id:
        query = query.filter(MtRequest.category_id == category_id)
    if team_id:
        query = query.filter(MtRequest.maintenance_team_id == team_id)
    if technician_user_id:
        query = query.filter(MtRequest.user_id == technician_user_id)
    if stage_id:
        query = query.filter(MtRequest.stage_id == stage_id)
    if maintenance_type:
        query = query.filter(MtRequest.maintenance_type == maintenance_type)

    if sort:
        key = sort.lstrip("-")
        column = REQUEST_SORT_COLUMNS.get(key, MtRequest.request_date)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `MtRequest.id` is the deterministic tie-breaker: without one, two
        # rows sharing a sort value can swap positions across a page
        # boundary, duplicating or hiding a row.
        query = query.order_by(direction.nulls_last(), MtRequest.id)
    else:
        query = query.order_by(MtRequest.request_date.desc())

    return query.all()


def get_request(db: Session, request_id: UUID, *, company_id: UUID) -> MtRequest:
    return _get_or_404(db, request_id, company_id=company_id)


def create_request(
    db: Session, data: RequestCreate, *, company_id: UUID, current_user_id: UUID
) -> MtRequest:
    equipment = _get_equipment_or_404(db, data.equipment_id, company_id=company_id)

    technician = data.user_id or equipment.technician_user_id
    if technician is None and equipment.category is not None:
        technician = equipment.category.technician_user_id

    team_id = data.maintenance_team_id or equipment.maintenance_team_id
    if team_id is None:
        default_team = _first_team(db, company_id=company_id)
        team_id = default_team.id if default_team else None
    if team_id is None:
        raise HTTPException(
            status_code=422,
            detail="No maintenance team available — configure one before raising a request.",
        )

    request = MtRequest(
        name=data.name,
        equipment_id=equipment.id,
        category_id=equipment.category_id,
        maintenance_type=data.maintenance_type,
        stage_id=_first_stage(db, company_id=company_id).id,
        kanban_state=KanbanState.normal,
        priority=data.priority,
        request_date=data.request_date or date.today(),
        schedule_date=data.schedule_date,
        duration=data.duration,
        user_id=technician,
        owner_user_id=data.owner_user_id or current_user_id,
        maintenance_team_id=team_id,
        description=data.description,
        email_cc=data.email_cc,
        company_id=company_id,
    )
    db.add(request)
    db.flush()
    _sync_schedule_reminder(
        db, request, company_id=company_id, actor_user_id=current_user_id
    )
    safe_commit(db)
    db.refresh(request)
    return request


def update_request(
    db: Session,
    request_id: UUID,
    data: RequestUpdate,
    *,
    company_id: UUID,
    actor_user_id: UUID,
    is_manager: bool,
) -> MtRequest:
    request = _get_or_404(db, request_id, company_id=company_id)
    if not is_manager and not _is_owner_or_assignee(request, actor_user_id):
        raise HTTPException(
            status_code=403,
            detail="You can only edit a maintenance request you requested or are assigned to.",
        )

    updates = data.model_dump(exclude_unset=True)

    if "equipment_id" in updates:
        equipment = _get_equipment_or_404(
            db, updates["equipment_id"], company_id=company_id
        )
        request.category_id = equipment.category_id
        if "user_id" not in updates:
            request.user_id = equipment.technician_user_id
        if "maintenance_team_id" not in updates and equipment.maintenance_team_id:
            request.maintenance_team_id = equipment.maintenance_team_id

    for key, value in updates.items():
        setattr(request, key, value)

    if "schedule_date" in updates or "duration" in updates or "name" in updates:
        _sync_schedule_reminder(
            db, request, company_id=company_id, actor_user_id=actor_user_id
        )

    safe_commit(db)
    db.refresh(request)
    if request.maintenance_type == MaintenanceType.preventive:
        from .equipment import recompute_next_action_date

        equipment = _get_equipment_or_404(
            db, request.equipment_id, company_id=company_id
        )
        recompute_next_action_date(db, equipment)
        safe_commit(db)
    return request


def change_stage(
    db: Session, request_id: UUID, stage_id: UUID, *, company_id: UUID
) -> MtRequest:
    request = _get_or_404(db, request_id, company_id=company_id)
    stage = (
        db.query(MtStage)
        .filter(MtStage.id == stage_id, MtStage.company_id == company_id)
        .first()
    )
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found.")

    request.stage_id = stage.id
    request.kanban_state = KanbanState.normal
    request.close_date = date.today() if stage.done else None
    safe_commit(db)
    db.refresh(request)

    if request.maintenance_type == MaintenanceType.preventive:
        from .equipment import recompute_next_action_date

        equipment = _get_equipment_or_404(
            db, request.equipment_id, company_id=company_id
        )
        recompute_next_action_date(db, equipment)
        safe_commit(db)
    return request


def cancel_request(db: Session, request_id: UUID, *, company_id: UUID) -> MtRequest:
    request = _get_or_404(db, request_id, company_id=company_id)
    request.archive = True
    safe_commit(db)
    db.refresh(request)
    return request


def reopen_request(db: Session, request_id: UUID, *, company_id: UUID) -> MtRequest:
    request = _get_or_404(db, request_id, company_id=company_id)
    request.archive = False
    request.stage_id = _first_stage(db, company_id=company_id).id
    request.kanban_state = KanbanState.normal
    request.close_date = None
    safe_commit(db)
    db.refresh(request)
    return request


def delete_request(db: Session, request_id: UUID, *, company_id: UUID) -> None:
    request = _get_or_404(db, request_id, company_id=company_id)
    db.delete(request)
    safe_commit(db)


def bulk_delete_requests(
    db: Session, request_ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted_ids: list[UUID] = []
    failed: list[BulkDeleteFailure] = []
    for request_id in request_ids:
        try:
            delete_request(db, request_id, company_id=company_id)
            deleted_ids.append(request_id)
        except HTTPException as exc:
            db.rollback()
            reason = exc.detail if isinstance(exc.detail, str) else "Failed to delete"
            failed.append(BulkDeleteFailure(id=request_id, reason=reason))
    return BulkDeleteResult(deleted_ids=deleted_ids, failed=failed)


def calendar_window(
    db: Session, *, company_id: UUID, date_from: datetime, date_to: datetime
) -> list[MtRequest]:
    return (
        db.query(MtRequest)
        .filter(
            MtRequest.company_id == company_id,
            MtRequest.archive.is_(False),
            MtRequest.schedule_date.isnot(None),
            MtRequest.schedule_date >= date_from,
            MtRequest.schedule_date <= date_to,
        )
        .order_by(MtRequest.schedule_date.asc())
        .all()
    )


def generate_preventive_request_if_due(
    db: Session, equipment: MtEquipment, *, company_id: UUID
) -> MtRequest | None:
    """One idempotent step of the daily preventive-generation job (spec
    §3.3): create the next preventive request for `equipment` unless one
    already exists for its current `next_action_date`."""
    if not equipment.active or not equipment.next_action_date:
        return None

    existing = (
        _open_requests_query(db, company_id=company_id)
        .filter(
            MtRequest.equipment_id == equipment.id,
            MtRequest.maintenance_type == MaintenanceType.preventive,
            MtRequest.request_date == equipment.next_action_date,
        )
        .first()
    )
    if existing is not None:
        return None

    team_id = equipment.maintenance_team_id
    if team_id is None:
        default_team = _first_team(db, company_id=company_id)
        team_id = default_team.id if default_team else None
    if team_id is None:
        return None

    technician = equipment.technician_user_id
    if technician is None and equipment.category is not None:
        technician = equipment.category.technician_user_id

    request = MtRequest(
        name=f"Preventive Maintenance - {equipment.name}",
        equipment_id=equipment.id,
        category_id=equipment.category_id,
        maintenance_type=MaintenanceType.preventive,
        stage_id=_first_stage(db, company_id=company_id).id,
        kanban_state=KanbanState.normal,
        priority=2,
        request_date=equipment.next_action_date,
        schedule_date=datetime.combine(equipment.next_action_date, datetime.min.time()),
        duration=equipment.maintenance_duration,
        user_id=technician,
        owner_user_id=equipment.owner_user_id,
        maintenance_team_id=team_id,
        company_id=company_id,
    )
    db.add(request)
    safe_commit(db)
    db.refresh(request)
    return request
