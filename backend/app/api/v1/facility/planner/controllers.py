"""Study planner routes, mounted under /facility by facility/controllers.py.

Reading follows Facility's own ``read``; changing the plan needs ``plan``;
approving a study model needs ``approve_plan``; the procedure library is
Facility configuration (``manage_config``). Reading a design is CPU work, so
those routes are plain ``def`` and run in the worker thread pool.
"""

from datetime import date
from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile
from fastapi.responses import Response

from core.dependencies import CurrentCompany, CurrentUser, DbSession

from ..dependencies import (
    require_facility_approve_plan,
    require_facility_manage_config,
    require_facility_plan,
    require_facility_read,
)
from . import (
    apply,
    config,
    design,
    people,
    progress,
    protocols,
    room_screens,
    start,
    views,
    work,
)
from .schemas import (
    ConsultantTermsSave,
    HolidayBulkDelete,
    HolidayCreate,
    HolidayUpdate,
    LibraryEntrySave,
    PlanApply,
    PlanCandidates,
    PlannerSettingsSave,
    PlanningStart,
    ProtocolApply,
    PublicHolidaysAdd,
    QuestionAnswer,
    RoomPinSet,
    RoomRuleBulkDelete,
    RoomRuleCreate,
    RoomRulesSet,
    RoomScreenCheckIn,
    RoomScreenCreate,
    RoomScreenEnrol,
    RoomScreenIds,
    SaleOrderDesignImport,
    StaffPreferenceBulkDelete,
    StaffPreferenceCreate,
    StudyModelApprove,
    StudyModelSave,
    TaskProgressIn,
    TaskReplace,
    TaskResponseIn,
    WaveSuggest,
    WorkKindCreate,
    WorkKindDelete,
    WorkKindSave,
    WorkPerson,
    WorkRange,
    WorkTaskIds,
    WorkTaskSave,
)

router = APIRouter()


@router.get("/reservations/{reservation_id}/plan")
def get_plan(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    return design.get_plan(db, company_id=company_id, reservation_id=reservation_id)


@router.get("/reservations/{reservation_id}/plan/history")
def get_plan_history(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return design.history(db, company_id=company_id, reservation_id=reservation_id)


@router.get("/reservations/{reservation_id}/plan/sale-order")
def get_plan_sale_order(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """The parts of the study's confirmed sales order that can be the design."""
    return design.get_sale_order_source(
        db, company_id=company_id, reservation_id=reservation_id
    )


@router.post("/reservations/{reservation_id}/plan/design/upload")
def upload_plan_design(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    data = file.file.read(design.MAX_DESIGN_BYTES + 1)
    return design.import_upload(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        filename=file.filename or "design",
        data=data,
    )


@router.post("/reservations/{reservation_id}/plan/design/sale-order")
def import_plan_design_from_sale_order(
    reservation_id: UUID,
    payload: SaleOrderDesignImport,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return design.import_sale_order(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        additional_info=payload.additional_info,
        line_ids=payload.line_ids,
    )


@router.get("/reservations/{reservation_id}/plan/design/file")
def download_plan_design(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> Response:
    """The design file as uploaded, byte for byte (checked against its SHA-256)."""
    row, data = design.design_file(
        db, company_id=company_id, reservation_id=reservation_id
    )
    name = row.filename or "design"
    ascii_name = (
        name.encode("ascii", "replace").decode().replace('"', "'").replace("\r", "")
    ).replace("\n", "")
    return Response(
        content=data,
        media_type=row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/reservations/{reservation_id}/plan/reread")
def reread_plan_design(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return design.reread(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
    )


@router.put("/reservations/{reservation_id}/plan/model")
def save_plan_model(
    reservation_id: UUID,
    payload: StudyModelSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return design.save_model(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        model=payload.model,
        version=payload.version,
        note=payload.note,
    )


@router.post("/reservations/{reservation_id}/plan/answers")
def answer_plan_question(
    reservation_id: UUID,
    payload: QuestionAnswer,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return design.answer(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        question_id=payload.question_id,
        text_=payload.answer,
        version=payload.version,
    )


@router.post("/reservations/{reservation_id}/plan/accept-defaults")
def accept_plan_defaults(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return design.accept_defaults(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
    )


@router.post("/reservations/{reservation_id}/plan/approve")
def approve_plan_model(
    reservation_id: UUID,
    payload: StudyModelApprove,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_approve_plan),
) -> dict[str, Any]:
    return design.approve(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        version=payload.version,
    )


@router.get("/planner/library")
def list_procedure_library(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return design.list_library(db, company_id)


@router.put("/planner/library/{key}")
def save_procedure_library_entry(
    key: str,
    payload: LibraryEntrySave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return design.put_library_entry(
        db, company_id, current_user.user_id, key, payload.entry
    )


@router.delete("/planner/library/{key}", status_code=204)
def reset_procedure_library_entry(
    key: str,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> None:
    design.reset_library_entry(db, company_id, key)


# ── Phase 2: dates and applying the plan ────────────────────────────────────


@router.post("/reservations/{reservation_id}/plan/preview")
def preview_plan(
    reservation_id: UUID,
    payload: PlanApply,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """The dated plan for a first dose: every task, the schedules it makes,
    the necropsy check and anything in the way of applying it. Saves nothing."""
    return apply.preview(
        db, company_id=company_id, reservation_id=reservation_id, body=payload.as_body()
    )


@router.post("/reservations/{reservation_id}/plan/apply")
def apply_plan(
    reservation_id: UUID,
    payload: PlanApply,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """Write the plan into the reservation's schedules, tasks and calendar."""
    return apply.apply_plan(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        body=payload.as_body(),
    )


@router.get("/reservations/{reservation_id}/plan/plans")
def list_study_plans(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return apply.list_plans(db, company_id=company_id, reservation_id=reservation_id)


@router.get("/planner/work-kinds")
def list_work_kinds(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return config.list_work_kinds(db, company_id)


@router.put("/planner/work-kinds")
def save_work_kind(
    payload: WorkKindSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return config.save_work_kind(
        db,
        company_id,
        current_user.user_id,
        skill=payload.skill,
        task_type_id=payload.task_type_id,
        default_room_id=payload.default_room_id,
        no_training=payload.no_training,
        any_species=payload.any_species,
        training_skill_id=payload.training_skill_id,
    )


@router.post("/planner/work-kinds", status_code=201)
def create_work_kind(
    payload: WorkKindCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    """A kind of work made by hand; the Procedure Library assigns procedures to it."""
    return config.create_work_kind(
        db,
        company_id,
        current_user.user_id,
        skill=payload.skill,
        training_skill_id=payload.training_skill_id,
        default_room_id=payload.default_room_id,
        no_training=payload.no_training,
        any_species=payload.any_species,
        procedure_keys=payload.procedure_keys,
    )


@router.post("/planner/work-kinds/delete")
def delete_work_kinds(
    payload: WorkKindDelete,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    """Delete kinds of work made by hand (not ones a procedure or the planner uses)."""
    return {"deleted": config.delete_work_kinds(db, company_id, payload.skills)}


@router.post("/planner/work-kinds/use-suggestions")
def use_work_kind_suggestions(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    """Save every kind of work not set yet as its suggested Training Skill
    (making its Task Type when needed)."""
    return config.use_suggestions(db, company_id, current_user.user_id)


@router.get("/planner/holidays")
def list_holidays(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return config.list_holidays(db, company_id)


@router.get("/planner/holidays/public")
def list_public_holidays(
    db: DbSession,
    company_id: CurrentCompany,
    year: int | None = Query(None),
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    """This region's public holidays for a year (default this year), each
    marked with what is already listed on that day."""
    return config.public_holidays(db, company_id, year)


@router.post("/planner/holidays/public")
def add_public_holidays(
    payload: PublicHolidaysAdd,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    """Add this region's public holidays for the year, skipping days already
    listed."""
    return config.add_public_holidays(db, company_id, payload.year)


@router.post("/planner/holidays", status_code=201)
def create_holiday(
    payload: HolidayCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return config.create_holiday(db, company_id, day=payload.day, name=payload.name)


@router.patch("/planner/holidays/{holiday_id}")
def update_holiday(
    holiday_id: UUID,
    payload: HolidayUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return config.update_holiday(
        db, company_id, holiday_id, day=payload.day, name=payload.name
    )


@router.post("/planner/holidays/bulk-delete")
def delete_holidays(
    payload: HolidayBulkDelete,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    return {"deleted": config.delete_holidays(db, company_id, payload.ids)}


@router.post("/reservations/{reservation_id}/plan/waves/suggest")
def suggest_plan_waves(
    reservation_id: UUID,
    payload: WaveSuggest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """Waves for a wave size and limits, with what they mean on site. Saves nothing."""
    return apply.suggest_waves(
        db,
        company_id=company_id,
        reservation_id=reservation_id,
        body=payload.model_dump(mode="json"),
    )


# ── Phase 3: rooms and staff ────────────────────────────────────────────────


@router.post("/reservations/{reservation_id}/plan/candidates")
def plan_candidates(
    reservation_id: UUID,
    payload: PlanCandidates,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> list[dict[str, Any]]:
    """Everyone, with whether they could take a slot of one task and why not."""
    body = payload.as_body() | {"event_key": payload.event_key, "role": payload.role}
    return apply.candidates(
        db, company_id=company_id, reservation_id=reservation_id, body=body
    )


@router.get("/planner/settings")
def get_planner_settings(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    return config.planner_settings(db, company_id)


@router.put("/planner/settings")
def save_planner_settings(
    payload: PlannerSettingsSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return config.save_planner_settings(
        db, company_id, current_user.user_id, payload.model_dump(exclude_none=True)
    )


@router.get("/planner/room-rules")
def list_room_rules(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    return config.list_room_rules(db, company_id)


@router.post("/planner/room-rules", status_code=201)
def create_room_rule(
    payload: RoomRuleCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> list[dict[str, Any]]:
    """Allow Task Types in a room; a room with no rules allows anything."""
    return config.create_room_rules(
        db,
        company_id,
        room_id=payload.room_id,
        task_type_ids=payload.task_type_ids,
    )


@router.put("/planner/room-rules/rooms/{room_id}")
def set_room_rules(
    room_id: UUID,
    payload: RoomRulesSet,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> list[dict[str, Any]]:
    """Edit a room's rules: they become exactly these Task Types (none: any work)."""
    return config.set_room_rules(
        db, company_id, room_id=room_id, task_type_ids=payload.task_type_ids
    )


@router.post("/planner/room-rules/bulk-delete")
def delete_room_rules(
    payload: RoomRuleBulkDelete,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    return {"deleted": config.delete_room_rules(db, company_id, payload.ids)}


# ── Phase 4: the technician side ────────────────────────────────────────────


@router.get("/tasks/{task_id}/plan-status")
def plan_task_status(
    task_id: UUID, db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
) -> dict[str, Any]:
    """A planned task as the person looking at it sees it (their answer, what
    they can record, its check-ins). The people on it need no Facility right."""
    return progress.my_task(
        db, company_id=company_id, user_id=current_user.user_id, task_id=task_id
    )


@router.get("/calendar-events/{event_id}/plan-task")
def plan_task_for_event(
    event_id: UUID, db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
) -> dict[str, Any]:
    """The planned task behind a calendar entry (for the calendar pop-up)."""
    task = progress.task_for_event(db, company_id, event_id)
    return progress.my_task(
        db, company_id=company_id, user_id=current_user.user_id, task_id=task.id
    )


@router.post("/tasks/{task_id}/respond")
def respond_to_plan_task(
    task_id: UUID,
    payload: TaskResponseIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Accept, or decline saying why, a planned task you are on."""
    return progress.respond(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        task_id=task_id,
        answer=payload.answer,
        reason=payload.reason,
        note=payload.note,
    )


@router.post("/tasks/{task_id}/progress")
def record_plan_task_progress(
    task_id: UUID,
    payload: TaskProgressIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Started, Done or Couldn't do: by the person on the task, or for them by
    someone with Facility update."""
    return progress.record(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        task_id=task_id,
        action=payload.action,
        reason=payload.reason,
        note=payload.note,
        person_id=payload.person_id,
    )


@router.get("/reservations/{reservation_id}/plan/progress")
def plan_progress(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    return progress.plan_progress(
        db, company_id=company_id, reservation_id=reservation_id
    )


@router.get("/reservations/{reservation_id}/plan/tasks/{task_id}/candidates")
def plan_replacement_candidates(
    reservation_id: UUID,
    task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    role: str | None = None,
    _=Depends(require_facility_plan),
) -> list[dict[str, Any]]:
    """Who could take the task instead, and why the others can't."""
    return progress.replacement_candidates(
        db,
        company_id=company_id,
        reservation_id=reservation_id,
        task_id=task_id,
        role=role,
    )


@router.post("/reservations/{reservation_id}/plan/replace")
def replace_on_plan_task(
    reservation_id: UUID,
    payload: TaskReplace,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return progress.replace(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        task_id=payload.task_id,
        out_user_id=payload.out_user_id,
        in_user_id=payload.in_user_id,
    )


# ── Phase 5: protocols and views ────────────────────────────────────────────


@router.get("/reservations/{reservation_id}/plan/protocols")
def list_plan_protocols(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    return protocols.list_protocols(
        db, company_id=company_id, reservation_id=reservation_id
    )


@router.post("/reservations/{reservation_id}/plan/protocols")
def upload_plan_protocol(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    kind: str = Form("protocol", max_length=16),
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """A protocol or amendment, read and compared with the study model (a plain
    def: reading a long PDF runs in the worker thread pool)."""
    data = file.file.read(protocols.MAX_BYTES + 1)
    return protocols.upload(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        filename=file.filename or "protocol",
        data=data,
        kind=kind,
    )


@router.post("/reservations/{reservation_id}/plan/protocols/{protocol_id}/apply")
def apply_plan_protocol(
    reservation_id: UUID,
    protocol_id: UUID,
    payload: ProtocolApply,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return protocols.apply(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        reservation_id=reservation_id,
        protocol_id=protocol_id,
        choices=payload.choices,
        version=payload.version,
    )


@router.get("/reservations/{reservation_id}/plan/protocols/{protocol_id}/file")
def download_plan_protocol(
    reservation_id: UUID,
    protocol_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
) -> Response:
    row, data = protocols.protocol_file(
        db,
        company_id=company_id,
        reservation_id=reservation_id,
        protocol_id=protocol_id,
    )
    ascii_name = (
        row.filename.encode("ascii", "replace")
        .decode()
        .replace('"', "'")
        .replace("\r", "")
    ).replace("\n", "")
    return Response(
        content=data,
        media_type=row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(row.filename)}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/planner/housing-finder")
def find_housing_room(
    db: DbSession,
    company_id: CurrentCompany,
    start: date,
    days: int,
    animals: int | None = None,
    species_id: UUID | None = None,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    """Housing rooms free for a new study's stay plus the room turnaround."""
    return views.housing_finder(
        db,
        company_id=company_id,
        start=start,
        days=days,
        animals=animals,
        species_id=species_id,
    )


@router.get("/planner/workload")
def planner_workload(
    db: DbSession,
    company_id: CurrentCompany,
    start: date,
    weeks: int = 8,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    """Booked hours of Facility work per person per week, against the hours they have."""
    return views.workload(db, company_id=company_id, start=start, weeks=weeks)


# ── Consultants and day preferences ─────────────────────────────────────────


@router.get("/planner/consultants")
def list_consultants(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> list[dict[str, Any]]:
    """Consultants (HR employment type Contractor) and when they can be booked."""
    return people.list_consultants(db, company_id)


@router.put("/planner/consultants/{user_id}")
def save_consultant(
    user_id: UUID,
    payload: ConsultantTermsSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return people.save_consultant(
        db,
        company_id,
        current_user.user_id,
        user_id,
        available_from=payload.available_from,
        available_to=payload.available_to,
        weekdays=payload.weekdays,
        last_resort=payload.last_resort,
        note=payload.note,
    )


@router.get("/planner/preferences")
def list_preferences(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """Days people prefer to work or asked to avoid, and the people to choose from."""
    return people.list_preferences(db, company_id)


@router.post("/planner/preferences", status_code=201)
def add_preference(
    payload: StaffPreferenceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    return people.add_preference(
        db,
        company_id,
        current_user.user_id,
        person=payload.user_id,
        kind=payload.kind,
        weekday=payload.weekday,
        day=payload.day,
        note=payload.note,
    )


@router.post("/planner/preferences/bulk-delete")
def delete_preferences(
    payload: StaffPreferenceBulkDelete,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    return {"deleted": people.delete_preferences(db, company_id, payload.ids)}


# ── Phase 6: general facility work ──────────────────────────────────────────


@router.get("/work/tasks")
def list_work_tasks(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=100),
    state: str = Query("active", pattern="^(active|retired|all)$"),
    sort: str | None = Query(None, max_length=40),
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    """Facility work tasks (the rota). Small lists: returned whole."""
    return work.list_tasks(db, company_id, q=q, state=state, sort=sort)


@router.post("/work/tasks", status_code=201)
def create_work_task(
    payload: WorkTaskSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return work.save_task(db, company_id, current_user.user_id, payload.model_dump())


@router.put("/work/tasks/{task_id}")
def update_work_task(
    task_id: UUID,
    payload: WorkTaskSave,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return work.save_task(
        db, company_id, current_user.user_id, payload.model_dump(), task_id
    )


@router.post("/work/tasks/retire")
def retire_work_tasks(
    payload: WorkTaskIds,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, int]:
    """Retire tasks: future assignments removed, future calendar entries cancelled."""
    return work.retire_tasks(db, company_id, current_user.user_id, payload.ids)


@router.get("/work/board")
def work_board(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    start: date,
    end: date,
    mine: bool = False,
    _=Depends(require_facility_read),
) -> dict[str, Any]:
    return work.board(
        db, company_id, start, end, user_id=current_user.user_id if mine else None
    )


@router.get("/work/tasks/{task_id}/days/{day}/people")
def work_candidates(
    task_id: UUID,
    day: date,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_plan),
) -> list[dict[str, Any]]:
    """Facility Work Staff, with whether each is free for that day of the task."""
    return work.candidates(db, company_id, task_id, day)


@router.post("/work/tasks/{task_id}/days/{day}/people")
def work_assign(
    task_id: UUID,
    day: date,
    payload: WorkPerson,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    return work.assign(
        db, company_id, current_user.user_id, task_id, day, payload.user_id
    )


@router.post("/work/tasks/{task_id}/days/{day}/people/remove")
def work_unassign(
    task_id: UUID,
    day: date,
    payload: WorkPerson,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, bool]:
    work.unassign(db, company_id, current_user.user_id, task_id, day, payload.user_id)
    return {"removed": True}


@router.post("/work/fill")
def work_fill(
    payload: WorkRange,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, int]:
    """Fill every gap between the dates with free Facility Work Staff, evenly."""
    return work.fill(db, company_id, current_user.user_id, payload.start, payload.end)


@router.post("/work/publish")
def work_publish(
    payload: WorkRange,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, int]:
    """Put the facility work between the dates into people's calendars."""
    return work.publish(
        db, company_id, current_user.user_id, payload.start, payload.end
    )


@router.get("/work/audit")
def work_audit(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=100),
    task_id: UUID | None = None,
    _=Depends(require_facility_read),
) -> list[dict[str, Any]]:
    """Facility work's audit trail (append-only), newest first."""
    return work.list_audit(db, company_id, q=q, task_id=task_id)


# ── New Planning ────────────────────────────────────────────────────────────


@router.post("/planning/start")
def start_planning(
    payload: PlanningStart,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_plan),
) -> dict[str, Any]:
    """Start a plan from a Study Radar study: its reservation is made at once,
    filled from the study, and its dates and rooms follow the plan."""
    return start.start_planning(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        study_id=payload.study_id,
    )


# ── Room screens ────────────────────────────────────────────────────────────
# Administrators enrol tablets; a tablet holds no Kamilora login, only a device key
# sent as X-Room-Screen-Token (room_screens.py says why).


@router.get("/room-screens")
def list_room_screens(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> list[dict[str, Any]]:
    return room_screens.list_screens(db, company_id)


@router.post("/room-screens", status_code=201)
def create_room_screen(
    payload: RoomScreenCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    """A screen for a room, with its one-time enrolment code (shown once)."""
    return room_screens.create_screen(
        db, company_id, current_user.user_id, room_id=payload.room_id, name=payload.name
    )


@router.post("/room-screens/{screen_id}/code")
def new_room_screen_code(
    screen_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, Any]:
    """A new one-time code; the tablet enrolled before must enrol again."""
    return room_screens.new_code(db, company_id, screen_id)


@router.post("/room-screens/revoke")
def revoke_room_screens(
    payload: RoomScreenIds,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
) -> dict[str, int]:
    return {"revoked": room_screens.revoke_screens(db, company_id, payload.ids)}


@router.post("/room-screen/enrol")
def enrol_room_screen(payload: RoomScreenEnrol, db: DbSession) -> dict[str, Any]:
    """On the tablet, no login: trade the one-time code for the device key."""
    return room_screens.enrol(db, payload.code)


@router.get("/room-screen/agenda")
def room_screen_agenda(
    db: DbSession,
    x_room_screen_token: str | None = Header(None),
) -> dict[str, Any]:
    """The tablet's room: today's planned tasks and the QR code for phones."""
    screen = room_screens.screen_for_token(db, x_room_screen_token)
    return room_screens.agenda(db, screen)


@router.post("/room-screen/check-in")
def room_screen_check_in(
    payload: RoomScreenCheckIn,
    db: DbSession,
    x_room_screen_token: str | None = Header(None),
) -> dict[str, Any]:
    """Started / Done / Couldn't do on the tablet, with the person's room PIN."""
    screen = room_screens.screen_for_token(db, x_room_screen_token)
    return room_screens.pin_check_in(
        db,
        screen,
        task_id=payload.task_id,
        user_id=payload.user_id,
        pin=payload.pin,
        action=payload.action,
        reason=payload.reason,
        note=payload.note,
    )


@router.get("/me/room-pin")
def my_room_pin(db: DbSession, current_user: CurrentUser) -> dict[str, Any]:
    return room_screens.room_pin_status(db, current_user.user_id)


@router.put("/me/room-pin")
def set_my_room_pin(
    payload: RoomPinSet,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """Set or change my room PIN (6 digits, not my e-signature PIN)."""
    return room_screens.set_room_pin(db, company_id, current_user.user_id, payload.pin)


@router.delete("/me/room-pin")
def remove_my_room_pin(db: DbSession, current_user: CurrentUser) -> dict[str, Any]:
    return room_screens.remove_room_pin(db, current_user.user_id)
