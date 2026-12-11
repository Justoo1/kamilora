import asyncio
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi_pagination import Page, paginate
from starlette import status

from core.dependencies import CurrentCompany, CurrentUser, DbSession
from core.report_engine import pdf_response, render_pdf

from .dependencies import (
    require_accounting_invoice,
    require_facility_create,
    require_facility_delete,
    require_facility_delete_config,
    require_facility_manage_config,
    require_facility_read,
    require_facility_update,
    require_own_alert_or_facility_manager,
    require_own_child_task_assignment_or_facility_update,
    require_own_task_assignment_or_facility_update,
)
from .filters import AlertFilter, ReservationFilter, RoomFilter
from .report_contexts import (
    calendar_print_pdf_ctx,
    checkin_detail_pdf_ctx,
    checkout_detail_pdf_ctx,
    room_detail_pdf_ctx,
    room_usage_pdf_ctx,
)
from .reports import get_activity_analytics, get_activity_detail_rows
from .schemas import (
    ActivityAnalyticsResponse,
    ActivityDetailResponse,
    ActivityGroupBy,
    AlertResponse,
    AlertStateUpdate,
    AmenityCreate,
    AmenityResponse,
    AmenityUpdate,
    BulkDeleteResult,
    CatalogRef,
    ChildTaskCreate,
    ChildTaskResponse,
    ChildTaskSummary,
    ColorSchemeCreate,
    FloorCreate,
    FloorLayoutResponse,
    FloorResponse,
    FloorUpdate,
    LineOccupancyItem,
    LineOccupancyUpdate,
    NecropsyCreate,
    NecropsyResponse,
    OpenTaskItem,
    PersonnelAvailabilityCheckRequest,
    PersonnelScheduleItem,
    ReservationBulkDeleteRequest,
    ReservationCreate,
    ReservationInvoiceCreate,
    ReservationListItem,
    ReservationResponse,
    ReservationServiceLinkCreate,
    ReservationSummary,
    ReservationUpdate,
    RoomAvailabilityItem,
    RoomConnectionCreate,
    RoomConnectionResponse,
    RoomCreate,
    RoomGridRow,
    RoomLayoutResponse,
    RoomLayoutUpdate,
    RoomReservationsWindowResponse,
    RoomResponse,
    RoomSpeciesCapacityCreate,
    RoomSpeciesCapacityResponse,
    RoomSpeciesCapacityUpdate,
    RoomTypeCreate,
    RoomTypeResponse,
    RoomTypeUpdate,
    RoomUpdate,
    ScheduleDetailCreate,
    ScheduleDetailRescheduleRequest,
    ScheduleDetailResponse,
    ScheduleGroupCreate,
    ScheduleGroupResponse,
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
    StudyLookupItem,
    SuggestedSlot,
    TaskAssignRequest,
    TaskCreate,
    TaskRescheduleRequest,
    TaskResponse,
    TaskSummary,
    TaskTypeCreate,
    TaskTypeResponse,
    TaskTypeUpdate,
    TodayActivityDashboard,
    TodayTaskItem,
)
from .services import (
    add_reservation_service,
    assign_child_task_personnel,
    assign_task_personnel,
    bulk_delete_reservations,
    cancel_reservation,
    check_personnel_availability_dry_run,
    complete_child_task,
    complete_reservation,
    complete_task,
    confirm_reservation,
    create_amenity,
    create_child_task,
    create_color_scheme,
    create_floor,
    create_reservation,
    create_room,
    create_room_connection,
    create_room_species_capacity,
    create_room_type,
    create_schedule_detail,
    create_schedule_group,
    create_service,
    create_task,
    create_task_type,
    delete_amenity,
    delete_color_scheme,
    delete_floor,
    delete_reservation,
    delete_room,
    delete_room_connection,
    delete_room_species_capacity,
    delete_room_type,
    delete_service,
    delete_task_type,
    generate_invoice_for_reservation,
    get_alert,
    get_amenity,
    get_child_task,
    get_child_task_summary,
    get_floor,
    get_floor_layout,
    get_line_occupancy,
    get_personnel_schedule,
    get_reservation,
    get_reservation_summary,
    get_room,
    get_room_availability_status,
    get_room_calendar_grid,
    get_room_reservations_for_window,
    get_room_type,
    get_schedule_detail,
    get_schedule_group,
    get_service,
    get_task,
    get_task_summary,
    get_task_type,
    get_today_activity_dashboard,
    list_alerts,
    list_amenities,
    list_child_tasks_for_schedule_detail,
    list_competent_user_ids,
    list_floors,
    list_my_today_tasks,
    list_necropsies_for_reservation,
    list_open_tasks,
    list_reservations,
    list_room_species_capacities,
    list_room_types,
    list_rooms,
    list_schedule_details_for_reservation,
    list_schedule_groups_for_schedule_detail,
    list_services,
    list_skills_for_dropdown,
    list_species_for_dropdown,
    list_task_types,
    list_tasks_for_reservation,
    record_necropsy,
    remove_reservation_service,
    reschedule_schedule_detail,
    reschedule_task,
    search_studies_for_reservation,
    set_draft_reservation,
    set_tentative_reservation,
    suggest_available_slots,
    unassign_child_task_personnel,
    unassign_task_personnel,
    update_alert_state,
    update_amenity,
    update_floor,
    update_line_occupancy,
    update_reservation,
    update_room,
    update_room_layout,
    update_room_species_capacity,
    update_room_type,
    update_service,
    update_task_type,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# ERP-505 / 506 / 507 — Reservations
# ---------------------------------------------------------------------------


@router.post(
    "/reservations",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_reservation_endpoint(
    data: ReservationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_create),
):
    return create_reservation(db, data, company_id=company_id)


@router.get("/reservations", response_model=Page[ReservationListItem])
def list_reservations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filter: ReservationFilter = Depends(),
    _=Depends(require_facility_read),
):
    return paginate(list_reservations(db, company_id=company_id, filter=filter))


@router.get("/reservations/studies", response_model=list[StudyLookupItem])
def search_studies_for_reservation_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Search study number and title."),
    partner_id: UUID | None = Query(
        default=None,
        description="Only studies whose sponsor or client is this partner.",
    ),
    _=Depends(require_facility_read),
):
    """Study search for the reservation form's picker. Registered before
    `/reservations/{reservation_id}` — a literal path must precede the
    path-param route it would otherwise be shadowed by."""
    return search_studies_for_reservation(
        db, company_id=company_id, q=q, partner_id=partner_id
    )


@router.get("/reservations/{reservation_id}", response_model=ReservationResponse)
def get_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_reservation(db, reservation_id, company_id=company_id)


@router.get("/reservations/{reservation_id}/summary", response_model=ReservationSummary)
def get_reservation_summary_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    room_id: UUID | None = Query(
        default=None,
        description="With `date`, resolves the occupancy ratio for that room+date.",
    ),
    occupancy_date: date | None = Query(default=None, alias="date"),
    _=Depends(require_facility_read),
):
    return get_reservation_summary(
        db,
        reservation_id,
        company_id=company_id,
        room_id=room_id,
        occupancy_date=occupancy_date,
    )


@router.patch("/reservations/{reservation_id}", response_model=ReservationResponse)
def update_reservation_endpoint(
    reservation_id: UUID,
    data: ReservationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return update_reservation(db, reservation_id, data, company_id=company_id)


@router.delete("/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_delete),
):
    delete_reservation(
        db, reservation_id, company_id=company_id, current_user_id=current_user.user_id
    )
    return None


@router.post("/reservations/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete_reservations_endpoint(
    data: ReservationBulkDeleteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_delete),
):
    return bulk_delete_reservations(
        db,
        data.reservation_ids,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.post(
    "/reservations/{reservation_id}/services",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_reservation_service_endpoint(
    reservation_id: UUID,
    data: ReservationServiceLinkCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return add_reservation_service(db, reservation_id, data, company_id=company_id)


@router.delete(
    "/reservations/{reservation_id}/services/{service_link_id}",
    response_model=ReservationResponse,
)
def remove_reservation_service_endpoint(
    reservation_id: UUID,
    service_link_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return remove_reservation_service(
        db, reservation_id, service_link_id, company_id=company_id
    )


# Gated on facility.update, matching the other reservation-mutation endpoints
# above (services, set-tentative, …). Both return the whole reservation so the
# form re-reads `color_schemes` in one round trip; there is no separate GET —
# the list is folded into ReservationResponse.
@router.post(
    "/reservations/{reservation_id}/color-scheme",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_color_scheme_endpoint(
    reservation_id: UUID,
    data: ColorSchemeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return create_color_scheme(db, reservation_id, data, company_id=company_id)


@router.delete(
    "/reservations/{reservation_id}/color-scheme/{color_scheme_id}",
    response_model=ReservationResponse,
)
def delete_color_scheme_endpoint(
    reservation_id: UUID,
    color_scheme_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return delete_color_scheme(
        db, reservation_id, color_scheme_id, company_id=company_id
    )


@router.post(
    "/reservations/{reservation_id}/set-tentative", response_model=ReservationResponse
)
def set_tentative_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return set_tentative_reservation(db, reservation_id, company_id=company_id)


@router.post(
    "/reservations/{reservation_id}/confirm", response_model=ReservationResponse
)
def confirm_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return confirm_reservation(
        db, reservation_id, company_id=company_id, current_user_id=current_user.user_id
    )


@router.post(
    "/reservations/{reservation_id}/cancel", response_model=ReservationResponse
)
def cancel_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return cancel_reservation(
        db, reservation_id, company_id=company_id, current_user_id=current_user.user_id
    )


@router.post(
    "/reservations/{reservation_id}/complete", response_model=ReservationResponse
)
def complete_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return complete_reservation(db, reservation_id, company_id=company_id)


@router.post(
    "/reservations/{reservation_id}/set-draft", response_model=ReservationResponse
)
def set_draft_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return set_draft_reservation(db, reservation_id, company_id=company_id)


@router.post(
    "/reservations/{reservation_id}/generate-invoice",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
def generate_invoice_for_reservation_endpoint(
    reservation_id: UUID,
    data: ReservationInvoiceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    # Invoicing is an accounting action: only users holding Accounting's own
    # create right (accountants) may raise an invoice from a reservation,
    # whatever their Facility role.
    _=Depends(require_accounting_invoice),
):
    return generate_invoice_for_reservation(
        db, reservation_id, data, company_id=company_id
    )


# ---------------------------------------------------------------------------
# ERP-508 — Floors
# ---------------------------------------------------------------------------


@router.post(
    "/floors", response_model=FloorResponse, status_code=status.HTTP_201_CREATED
)
def create_floor_endpoint(
    data: FloorCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_floor(db, data, company_id=company_id)


@router.get("/floors", response_model=list[FloorResponse])
def list_floors_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Search by name."),
    _=Depends(require_facility_read),
):
    return list_floors(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get("/floors/{floor_id}", response_model=FloorResponse)
def get_floor_endpoint(
    floor_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_floor(db, floor_id, company_id=company_id)


@router.put("/floors/{floor_id}", response_model=FloorResponse)
def update_floor_endpoint(
    floor_id: UUID,
    data: FloorUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_floor(db, floor_id, data, company_id=company_id)


@router.delete("/floors/{floor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_floor_endpoint(
    floor_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_floor(db, floor_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# ERP-508 — Room Types
# ---------------------------------------------------------------------------


@router.post(
    "/room-types", response_model=RoomTypeResponse, status_code=status.HTTP_201_CREATED
)
def create_room_type_endpoint(
    data: RoomTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_room_type(db, data, company_id=company_id)


@router.get("/room-types", response_model=list[RoomTypeResponse])
def list_room_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Search by name."),
    _=Depends(require_facility_read),
):
    return list_room_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get("/room-types/{room_type_id}", response_model=RoomTypeResponse)
def get_room_type_endpoint(
    room_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_room_type(db, room_type_id, company_id=company_id)


@router.put("/room-types/{room_type_id}", response_model=RoomTypeResponse)
def update_room_type_endpoint(
    room_type_id: UUID,
    data: RoomTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_room_type(db, room_type_id, data, company_id=company_id)


@router.delete("/room-types/{room_type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room_type_endpoint(
    room_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_room_type(db, room_type_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# ERP-508 — Amenities
# ---------------------------------------------------------------------------


@router.post(
    "/amenities", response_model=AmenityResponse, status_code=status.HTTP_201_CREATED
)
def create_amenity_endpoint(
    data: AmenityCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_amenity(db, data, company_id=company_id)


@router.get("/amenities", response_model=list[AmenityResponse])
def list_amenities_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Search by name."),
    _=Depends(require_facility_read),
):
    return list_amenities(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get("/amenities/{amenity_id}", response_model=AmenityResponse)
def get_amenity_endpoint(
    amenity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_amenity(db, amenity_id, company_id=company_id)


@router.put("/amenities/{amenity_id}", response_model=AmenityResponse)
def update_amenity_endpoint(
    amenity_id: UUID,
    data: AmenityUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_amenity(db, amenity_id, data, company_id=company_id)


@router.delete("/amenities/{amenity_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_amenity_endpoint(
    amenity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_amenity(db, amenity_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# ERP-508 — Services
# ---------------------------------------------------------------------------


@router.post(
    "/services", response_model=ServiceResponse, status_code=status.HTTP_201_CREATED
)
def create_service_endpoint(
    data: ServiceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_service(db, data, company_id=company_id)


@router.get("/services", response_model=list[ServiceResponse])
def list_services_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Search by name."),
    _=Depends(require_facility_read),
):
    return list_services(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get("/services/{service_id}", response_model=ServiceResponse)
def get_service_endpoint(
    service_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_service(db, service_id, company_id=company_id)


@router.put("/services/{service_id}", response_model=ServiceResponse)
def update_service_endpoint(
    service_id: UUID,
    data: ServiceUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_service(db, service_id, data, company_id=company_id)


@router.delete("/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_service_endpoint(
    service_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_service(db, service_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# ERP-508 — Rooms
# ---------------------------------------------------------------------------


@router.post("/rooms", response_model=RoomResponse, status_code=status.HTTP_201_CREATED)
def create_room_endpoint(
    data: RoomCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_room(db, data, company_id=company_id)


@router.get("/rooms", response_model=list[RoomResponse])
def list_rooms_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filter: RoomFilter = Depends(),
    _=Depends(require_facility_read),
):
    return list_rooms(db, company_id=company_id, filter=filter)


@router.get("/rooms/availability", response_model=list[RoomAvailabilityItem])
def get_room_availability_status_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    exclude_reservation_id: UUID | None = None,
    species_id: UUID | None = None,
    test_systems: int | None = Query(default=None, ge=0),
    _=Depends(require_facility_read),
):
    # Registered before /rooms/{room_id} — a {room_id}: UUID path param would
    # otherwise greedily match "availability" and 422 on UUID parsing.
    return get_room_availability_status(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        exclude_reservation_id=exclude_reservation_id,
        species_id=species_id,
        test_systems=test_systems,
    )


@router.get("/rooms/calendar-grid", response_model=list[RoomGridRow])
def get_room_calendar_grid_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    q: str | None = Query(default=None, description="Search room name."),
    _=Depends(require_facility_read),
):
    # Registered before /rooms/{room_id} for the same reason as /availability.
    return get_room_calendar_grid(
        db, company_id=company_id, date_from=date_from, date_to=date_to, q=q
    )


@router.get("/rooms/{room_id}", response_model=RoomResponse)
def get_room_endpoint(
    room_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_room(db, room_id, company_id=company_id)


@router.put("/rooms/{room_id}", response_model=RoomResponse)
def update_room_endpoint(
    room_id: UUID,
    data: RoomUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_room(db, room_id, data, company_id=company_id)


@router.delete("/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room_endpoint(
    room_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_room(db, room_id, company_id=company_id)
    return None


@router.get(
    "/rooms/{room_id}/reservations", response_model=RoomReservationsWindowResponse
)
def get_room_reservations_for_window_endpoint(
    room_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    _=Depends(require_facility_read),
):
    """Every reservation touching this room within the given window — for
    the availability grid's room-name click."""
    return get_room_reservations_for_window(
        db, room_id, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.post(
    "/rooms/{room_id}/species-capacities",
    response_model=RoomSpeciesCapacityResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_room_species_capacity_endpoint(
    room_id: UUID,
    data: RoomSpeciesCapacityCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_room_species_capacity(db, room_id, data, company_id=company_id)


@router.get(
    "/rooms/{room_id}/species-capacities",
    response_model=list[RoomSpeciesCapacityResponse],
)
def list_room_species_capacities_endpoint(
    room_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_room_species_capacities(db, room_id, company_id=company_id)


@router.put(
    "/rooms/{room_id}/species-capacities/{capacity_id}",
    response_model=RoomSpeciesCapacityResponse,
)
def update_room_species_capacity_endpoint(
    room_id: UUID,
    capacity_id: UUID,
    data: RoomSpeciesCapacityUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_room_species_capacity(
        db, room_id, capacity_id, data, company_id=company_id
    )


@router.delete(
    "/rooms/{room_id}/species-capacities/{capacity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_room_species_capacity_endpoint(
    room_id: UUID,
    capacity_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_room_species_capacity(db, room_id, capacity_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# Per-day occupancy tracking
# ---------------------------------------------------------------------------


@router.get(
    "/reservation-lines/{line_id}/occupancy",
    response_model=list[LineOccupancyItem],
)
def get_line_occupancy_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_line_occupancy(db, line_id, company_id=company_id)


@router.patch(
    "/reservation-lines/{line_id}/occupancy",
    response_model=list[LineOccupancyItem],
)
def update_line_occupancy_endpoint(
    line_id: UUID,
    data: LineOccupancyUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_update),
):
    return update_line_occupancy(db, line_id, data, company_id=company_id)


# ---------------------------------------------------------------------------
# Necropsy records — reduces occupancy from the event's date through checkout
# ---------------------------------------------------------------------------


@router.get(
    "/reservations/{reservation_id}/necropsies",
    response_model=list[NecropsyResponse],
)
def list_necropsies_for_reservation_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_necropsies_for_reservation(db, reservation_id, company_id=company_id)


@router.post(
    "/reservations/{reservation_id}/necropsies",
    response_model=NecropsyResponse,
    status_code=status.HTTP_201_CREATED,
)
def record_necropsy_endpoint(
    reservation_id: UUID,
    data: NecropsyCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return record_necropsy(
        db,
        reservation_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# HR catalog reads — skills & species
# ---------------------------------------------------------------------------
#
# Read-only projections of HR's `hr_training_skills` / `hr_species`, exposed
# under /facility and gated on `facility:read` so the reservation form and the
# task-type config screen can populate their dropdowns. HR's own endpoints are
# gated on `require_training_config_read`, an HR-app permission no Facility
# Coordinator/Manager holds — hence these, not a call through HR's router.


@router.get("/skills", response_model=list[CatalogRef])
def list_skills_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    _=Depends(require_facility_read),
):
    return list_skills_for_dropdown(db, company_id=company_id, search=q)


@router.get("/species", response_model=list[CatalogRef])
def list_species_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    _=Depends(require_facility_read),
):
    return list_species_for_dropdown(db, company_id=company_id, search=q)


# ---------------------------------------------------------------------------
# ERP-510 — Task Types
# ---------------------------------------------------------------------------


@router.post(
    "/task-types", response_model=TaskTypeResponse, status_code=status.HTTP_201_CREATED
)
def create_task_type_endpoint(
    data: TaskTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_task_type(db, data, company_id=company_id)


@router.get("/task-types", response_model=list[TaskTypeResponse])
def list_task_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Search by name."),
    _=Depends(require_facility_read),
):
    return list_task_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.get("/task-types/{task_type_id}", response_model=TaskTypeResponse)
def get_task_type_endpoint(
    task_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_task_type(db, task_type_id, company_id=company_id)


@router.put("/task-types/{task_type_id}", response_model=TaskTypeResponse)
def update_task_type_endpoint(
    task_type_id: UUID,
    data: TaskTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_task_type(db, task_type_id, data, company_id=company_id)


@router.delete("/task-types/{task_type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task_type_endpoint(
    task_type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_delete_config),
):
    delete_task_type(db, task_type_id, company_id=company_id)
    return None


# ---------------------------------------------------------------------------
# ERP-510 / 511 — Tasks
# ---------------------------------------------------------------------------


@router.post("/tasks", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task_endpoint(
    data: TaskCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_create),
):
    return create_task(
        db, data, company_id=company_id, current_user_id=current_user.user_id
    )


@router.get("/tasks/open", response_model=list[OpenTaskItem])
def list_open_tasks_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    task_type_id: UUID | None = None,
    _=Depends(require_facility_read),
):
    # Registered before /tasks/{task_id} — a {task_id}: UUID path param would
    # otherwise greedily match "open" and 422 on UUID parsing (same precedent
    # as /rooms/availability above).
    return list_open_tasks(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        task_type_id=task_type_id,
    )


@router.get("/tasks/my-today", response_model=list[TodayTaskItem])
def list_my_today_tasks_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    today: date | None = None,
    _=Depends(require_facility_read),
):
    # Registered before /tasks/{task_id} for the same reason /tasks/open is:
    # a {task_id}: UUID path param would otherwise match "my-today" and 422.
    #
    # `today` is an optional override rather than always the server clock so
    # the caller's own date can win (a client in a different timezone, and
    # tests that must not depend on when they run). It defaults to the UTC
    # date, matching the UTC day windows the rest of this module uses.
    return list_my_today_tasks(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        today=today or datetime.now(UTC).date(),
    )


@router.get("/dashboard/today", response_model=TodayActivityDashboard)
def get_today_activity_dashboard_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    today: date | None = None,
    _=Depends(require_facility_read),
):
    # Company-wide, unfiltered by assignee — the wall-mounted "what's
    # happening today" kiosk view (legacy parity: the Events Dashboard client
    # action). Still gated on facility.read like every other listing in this
    # module; an actual unauthenticated lobby display would need a separate
    # kiosk-token mechanism, which is a broader auth decision out of scope
    # here. `today` defaults to the UTC date, matching /tasks/my-today.
    return get_today_activity_dashboard(
        db, company_id=company_id, today=today or datetime.now(UTC).date()
    )


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task_endpoint(
    task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_task(db, task_id, company_id=company_id)


@router.get("/tasks/{task_id}/summary", response_model=TaskSummary)
def get_task_summary_endpoint(
    task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_task_summary(db, task_id, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-534 — Task Personnel Assignment & Personnel Schedule
# ---------------------------------------------------------------------------


@router.post("/tasks/{task_id}/assign", response_model=TaskResponse)
def assign_task_personnel_endpoint(
    task_id: UUID,
    data: TaskAssignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    force: bool = False,
    _=Depends(require_facility_update),
):
    # facility.update is the real authorization gate for touching the task's
    # calendar event — see _replace_task_event_attendees' enforce_ownership note.
    return assign_task_personnel(
        db,
        task_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
        force=force,
    )


@router.delete("/tasks/{task_id}/assign/{user_id}", response_model=TaskResponse)
def unassign_task_personnel_endpoint(
    task_id: UUID,
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return unassign_task_personnel(
        db,
        task_id,
        user_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.patch("/tasks/{task_id}/reschedule", response_model=TaskResponse)
def reschedule_task_endpoint(
    task_id: UUID,
    data: TaskRescheduleRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return reschedule_task(
        db,
        task_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# ERP-527 — Mark Complete
# ---------------------------------------------------------------------------


@router.patch("/tasks/{task_id}/complete", response_model=TaskResponse)
def complete_task_endpoint(
    task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_own_task_assignment_or_facility_update),
):
    # Deliberately not require_facility_update: the technician who does the
    # work holds only facility.read (`Facility User`), and locking them out of
    # ticking off their own task would defeat the dashboard. The dependency
    # allows exactly that plus coordinators with facility.update.
    return complete_task(
        db, task_id, company_id=company_id, current_user_id=current_user.user_id
    )


@router.get("/personnel/competent", response_model=list[UUID])
def list_competent_personnel_endpoint(
    task_type_id: UUID,
    species_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_competent_user_ids(
        db, company_id=company_id, task_type_id=task_type_id, species_id=species_id
    )


@router.get("/personnel/{user_id}/schedule", response_model=list[PersonnelScheduleItem])
def get_personnel_schedule_endpoint(
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    _=Depends(require_facility_read),
):
    return get_personnel_schedule(
        db,
        user_id,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )


# ---------------------------------------------------------------------------
# ERP-528 — Suggested Time Slots
# ---------------------------------------------------------------------------


@router.get("/personnel/{user_id}/suggest-slots", response_model=list[SuggestedSlot])
def suggest_available_slots_endpoint(
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    duration_minutes: int = Query(ge=1, le=24 * 60),
    date_range_start: date = Query(),
    days_to_scan: int = Query(3, ge=1, le=31),
    other_user_ids: list[UUID] = Query(default=[]),
    _=Depends(require_facility_read),
):
    # No ordering constraint against /personnel/{user_id}/schedule: both are
    # literal segments under the same parameterized prefix, so they cannot
    # shadow each other the way /tasks/open shadows /tasks/{task_id}.
    #
    # facility.read, not facility.update: suggesting a slot assigns nobody —
    # the caller still has to POST /tasks/{id}/assign, which is gated.
    return suggest_available_slots(
        db,
        company_id=company_id,
        user_id=user_id,
        duration_minutes=duration_minutes,
        date_range_start=date_range_start,
        days_to_scan=days_to_scan,
        # The rest of the work's assignees — a slot only one of them is free
        # for would just move the clash onto someone else.
        other_user_ids=other_user_ids,
        not_before=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# ERP-513 / ERP-514 — Schedule Details
# ---------------------------------------------------------------------------


@router.post(
    "/reservations/{reservation_id}/schedule-details",
    response_model=ScheduleDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_schedule_detail_endpoint(
    reservation_id: UUID,
    data: ScheduleDetailCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_create),
):
    return create_schedule_detail(
        db,
        reservation_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.get(
    "/reservations/{reservation_id}/schedule-details",
    response_model=list[ScheduleDetailResponse],
)
def list_schedule_details_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_schedule_details_for_reservation(
        db, reservation_id, company_id=company_id
    )


@router.get(
    "/reservations/{reservation_id}/tasks",
    response_model=list[OpenTaskItem],
)
def list_reservation_tasks_endpoint(
    reservation_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_tasks_for_reservation(db, reservation_id, company_id=company_id)


@router.post(
    "/schedule-details/check-availability", status_code=status.HTTP_204_NO_CONTENT
)
def check_personnel_availability_endpoint(
    data: PersonnelAvailabilityCheckRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    # Registered before /schedule-details/{schedule_detail_id} so the literal
    # "check-availability" segment isn't parsed as a UUID (same precedent as
    # /rooms/availability). 204 on success; the same 409 shapes
    # create_schedule_detail raises on conflict.
    check_personnel_availability_dry_run(db, data, company_id=company_id)
    return None


@router.get(
    "/schedule-details/{schedule_detail_id}", response_model=ScheduleDetailResponse
)
def get_schedule_detail_endpoint(
    schedule_detail_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_schedule_detail(db, schedule_detail_id, company_id=company_id)


@router.patch(
    "/schedule-details/{schedule_detail_id}/reschedule",
    response_model=ScheduleDetailResponse,
)
def reschedule_schedule_detail_endpoint(
    schedule_detail_id: UUID,
    data: ScheduleDetailRescheduleRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return reschedule_schedule_detail(
        db,
        schedule_detail_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# ERP-519 — Dosing Interval Groups
# ---------------------------------------------------------------------------


@router.post(
    "/schedule-details/{schedule_detail_id}/groups",
    response_model=ScheduleGroupResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_schedule_group_endpoint(
    schedule_detail_id: UUID,
    data: ScheduleGroupCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_create),
):
    return create_schedule_group(
        db,
        schedule_detail_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.get(
    "/schedule-details/{schedule_detail_id}/groups",
    response_model=list[ScheduleGroupResponse],
)
def list_schedule_groups_endpoint(
    schedule_detail_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_schedule_groups_for_schedule_detail(
        db, schedule_detail_id, company_id=company_id
    )


@router.get("/schedule-groups/{group_id}", response_model=ScheduleGroupResponse)
def get_schedule_group_endpoint(
    group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_schedule_group(db, group_id, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-520 — Child Task & Blood Collection Sub-Records
# ---------------------------------------------------------------------------


@router.post(
    "/schedule-details/{schedule_detail_id}/child-tasks",
    response_model=ChildTaskResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_child_task_endpoint(
    schedule_detail_id: UUID,
    data: ChildTaskCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_create),
):
    return create_child_task(
        db,
        schedule_detail_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.get(
    "/schedule-details/{schedule_detail_id}/child-tasks",
    response_model=list[ChildTaskResponse],
)
def list_child_tasks_endpoint(
    schedule_detail_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return list_child_tasks_for_schedule_detail(
        db, schedule_detail_id, company_id=company_id
    )


@router.get("/child-tasks/{child_task_id}", response_model=ChildTaskResponse)
def get_child_task_endpoint(
    child_task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_child_task(db, child_task_id, company_id=company_id)


@router.get("/child-tasks/{child_task_id}/summary", response_model=ChildTaskSummary)
def get_child_task_summary_endpoint(
    child_task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_child_task_summary(db, child_task_id, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-534 (child-task parity) — Child Task Personnel Assignment
# ---------------------------------------------------------------------------
# No route-ordering constraint here, unlike /tasks: /child-tasks has no
# literal-segment sibling (there is no /child-tasks/open) that a
# {child_task_id}: UUID param could greedily swallow, and /assign is a deeper
# segment on the same parameterized prefix rather than a competing literal.


@router.post("/child-tasks/{child_task_id}/assign", response_model=ChildTaskResponse)
def assign_child_task_personnel_endpoint(
    child_task_id: UUID,
    data: TaskAssignRequest,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    force: bool = False,
    _=Depends(require_facility_update),
):
    # Same gate as the FacilityTask version: facility.update, not Calendar's
    # per-event ownership — a child task's personnel are facility-owned link
    # rows, so Calendar never enters the authorization path at all.
    return assign_child_task_personnel(
        db,
        child_task_id,
        data,
        company_id=company_id,
        current_user_id=current_user.user_id,
        force=force,
    )


@router.delete(
    "/child-tasks/{child_task_id}/assign/{user_id}", response_model=ChildTaskResponse
)
def unassign_child_task_personnel_endpoint(
    child_task_id: UUID,
    user_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_facility_update),
):
    return unassign_child_task_personnel(
        db,
        child_task_id,
        user_id,
        company_id=company_id,
        current_user_id=current_user.user_id,
    )


@router.patch("/child-tasks/{child_task_id}/complete", response_model=ChildTaskResponse)
def complete_child_task_endpoint(
    child_task_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_own_child_task_assignment_or_facility_update),
):
    # Same gate as the FacilityTask version, reading the child task's
    # personnel links instead of its event's attendees (ERP-520's design).
    return complete_child_task(
        db, child_task_id, company_id=company_id, current_user_id=current_user.user_id
    )


# ---------------------------------------------------------------------------
# ERP-515 — daily/weekly hour caps live on HR's Employee record now (see
# hr/controllers.py's employee endpoints); there is no facility-wide config
# to read or update any more.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# ERP-516 — Employee Schedule Alerts
# ---------------------------------------------------------------------------


@router.get("/alerts", response_model=list[AlertResponse])
def list_alerts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    filter: AlertFilter = Depends(),
):
    # No require_facility_* gate: a manager acting on their own team's alerts
    # may hold no facility permission at all (see require_own_alert_or_facility_manager
    # on the sibling endpoints) — list_alerts() itself restricts a non-Facility-
    # Manager/Admin caller to only their own alerts, which is the real gate here.
    return list_alerts(
        db,
        company_id=company_id,
        filter=filter,
        current_user_id=current_user.user_id,
    )


@router.get("/alerts/{alert_id}", response_model=AlertResponse)
def get_alert_endpoint(
    alert_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_alert_or_facility_manager),
):
    return get_alert(db, alert_id, company_id=company_id)


@router.patch("/alerts/{alert_id}", response_model=AlertResponse)
def update_alert_state_endpoint(
    alert_id: UUID,
    data: AlertStateUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_own_alert_or_facility_manager),
):
    return update_alert_state(db, alert_id, data.state, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-529 — Structured Floor Layout
# ---------------------------------------------------------------------------
# Same gating as the rest of the room/floor admin surface: writes need
# manage_config (a floor plan is facility configuration, not reservation data),
# the layout read needs only facility.read so ERP-530's read-only view mode
# works for every role.


@router.patch("/rooms/{room_id}/layout", response_model=RoomLayoutResponse)
def update_room_layout_endpoint(
    room_id: UUID,
    data: RoomLayoutUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return update_room_layout(db, room_id, data, company_id=company_id)


@router.post(
    "/room-connections",
    response_model=RoomConnectionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_room_connection_endpoint(
    data: RoomConnectionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    return create_room_connection(db, data, company_id=company_id)


@router.delete(
    "/room-connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_room_connection_endpoint(
    connection_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_manage_config),
):
    delete_room_connection(db, connection_id, company_id=company_id)
    return None


@router.get("/floors/{floor_id}/layout", response_model=FloorLayoutResponse)
def get_floor_layout_endpoint(
    floor_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_facility_read),
):
    return get_floor_layout(db, floor_id, company_id=company_id)


# ---------------------------------------------------------------------------
# ERP-531 — PDF Reports
# ---------------------------------------------------------------------------
# All four are read-only listings of data the caller can already see, so
# facility.read is the gate. Context building and WeasyPrint rendering both run
# in a worker thread (asyncio.to_thread), exactly as sop_tracker's report
# endpoints do — neither is async, and rendering is CPU-bound.


def _require_ordered_range(date_from: date, date_to: date) -> None:
    """A reversed From/To range would render an empty-but-valid-looking
    report; refuse it instead (the report pages also block it client-side)."""
    if date_to < date_from:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="End date must be on or after the start date.",
        )


@router.get("/reports/check-in-detail")
async def checkin_detail_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    inline: bool = Query(default=True),
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        checkin_detail_pdf_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "facility/checkin_detail.html", ctx)
    return pdf_response(pdf, "facility-check-in-detail.pdf", inline=inline)


@router.get("/reports/check-out-detail")
async def checkout_detail_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    inline: bool = Query(default=True),
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        checkout_detail_pdf_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "facility/checkout_detail.html", ctx)
    return pdf_response(pdf, "facility-check-out-detail.pdf", inline=inline)


@router.get("/reports/room-detail")
async def room_detail_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    room_id: UUID,
    date_from: date,
    date_to: date,
    inline: bool = Query(default=True),
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    # room_id is a query param, not a path segment, so this report keeps the
    # same `GET /facility/reports/{name}?...` shape as its three siblings.
    ctx = await asyncio.to_thread(
        room_detail_pdf_ctx,
        db,
        company_id=company_id,
        room_id=room_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "facility/room_detail.html", ctx)
    return pdf_response(pdf, "facility-room-detail.pdf", inline=inline)


@router.get("/reports/room-usage")
async def room_usage_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    inline: bool = Query(default=True),
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        room_usage_pdf_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "facility/room_usage.html", ctx)
    return pdf_response(pdf, "facility-room-usage.pdf", inline=inline)


@router.get("/reports/calendar-print")
async def calendar_print_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    room_id: UUID | None = None,
    user_id: UUID | None = None,
    inline: bool = Query(default=True),
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        calendar_print_pdf_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        room_id=room_id,
        user_id=user_id,
    )
    pdf = await asyncio.to_thread(render_pdf, "facility/calendar_print.html", ctx)
    return pdf_response(pdf, "facility-schedule.pdf", inline=inline)


# ---------------------------------------------------------------------------
# ERP-532 — Reservation Activity Analytics
# ---------------------------------------------------------------------------


@router.get("/reports/activity-analytics", response_model=ActivityAnalyticsResponse)
def activity_analytics_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    group_by: ActivityGroupBy = "study",
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    return get_activity_analytics(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,
    )


@router.get("/reports/activity-analytics/detail", response_model=ActivityDetailResponse)
def activity_analytics_detail_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    _=Depends(require_facility_read),
):
    _require_ordered_range(date_from, date_to)
    # No group_by param — this is the flat row set behind every bucket in
    # every grouping mode; the frontend re-buckets it client-side to match
    # whichever ActivityGroupBy tab is active, so switching tabs never
    # re-fetches this endpoint.
    return get_activity_detail_rows(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )


# Study planner (docs/FACILITY_STUDY_PLANNER_DESIGN.md): its own file, same /facility prefix.
from .planner.controllers import router as _planner_router  # noqa: E402

router.include_router(_planner_router)
