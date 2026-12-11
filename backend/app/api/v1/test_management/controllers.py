"""Test Management HTTP surface.

Thin throughout: resolve the request, call one service function, return. The
derived figures on every response (age, current weight, availability, pain
category) are computed in `derived.py` and assembled in `services.py` — none of
that logic lives here, so a Celery task or a report can reuse it without
speaking HTTP.
"""

import asyncio
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from core.dependencies import CurrentCompany, CurrentUser, DbSession
from core.report_engine import pdf_response

from . import (
    dashboard,
    health,
    intake,
    records,
    report_contexts,
    reports,
    weight_import,
)
from .dependencies import (
    require_hr_species_delete,
    require_tms_configure,
    require_tms_create,
    require_tms_delete,
    require_tms_import_weights,
    require_tms_intake,
    require_tms_read,
    require_tms_update,
)
from .models import Sex, WeightUnit
from .record_types import enabled_record_types, record_types_for
from .report_files import (
    CSV_MIME,
    XLSX_MIME,
    render_csv,
    render_pdf_table,
    render_xlsx,
)
from .schemas import (
    BloodWorkResponse,
    ColonyStatusCreate,
    ColonyStatusResponse,
    ColonyStatusUpdate,
    DentalRecordResponse,
    DueItem,
    ExamPartCreate,
    ExamPartResponse,
    ExamPartUpdate,
    ImportOutcomeResponse,
    ImportRowOutcome,
    IntakePreview,
    LocationCreate,
    LocationResponse,
    LocationUpdate,
    NamedRef,
    PhysicalExamResponse,
    ProcedureTypeCreate,
    ProcedureTypeResponse,
    ProcedureTypeUpdate,
    ProductOption,
    ReportDataResponse,
    ReportFilterSet,
    ReportInfo,
    SpeciesBoardRow,
    SpeciesPolicyResponse,
    SpeciesPolicyUpsert,
    StrainCreate,
    StrainResponse,
    StrainUpdate,
    StudyAssignmentCreate,
    StudyAssignmentResponse,
    StudyAssignmentUpdate,
    StudyOption,
    SubstanceOption,
    TemperatureResponse,
    TestSystemCreate,
    TestSystemListItem,
    TestSystemProductUpdate,
    TestSystemResponse,
    TestSystemUpdate,
    VaccinationResponse,
    VaccineCreate,
    VaccineResponse,
    VaccineUpdate,
    WeightCreate,
    WeightResponse,
    WeightUpdate,
)
from .services import (
    build_test_system_list,
    create_colony_status,
    create_exam_part,
    create_location,
    create_procedure_type,
    create_strain,
    create_study_assignment,
    create_test_system,
    create_vaccine,
    create_weight,
    delete_colony_status,
    delete_exam_part,
    delete_location,
    delete_procedure_type,
    delete_species,
    delete_species_policy,
    delete_strain,
    delete_study_assignment,
    delete_test_system,
    delete_vaccine,
    delete_weight,
    holds_permission,
    list_client_options,
    list_colony_statuses,
    list_exam_parts,
    list_locations,
    list_procedure_types,
    list_species_policies,
    list_strains,
    list_study_assignments,
    list_study_options,
    list_substance_options,
    list_temperatures,
    list_test_system_products,
    list_vaccines,
    list_weights,
    read_test_system,
    search_product_options,
    test_systems_query,
    update_colony_status,
    update_exam_part,
    update_location,
    update_procedure_type,
    update_strain,
    update_study_assignment,
    update_test_system,
    update_test_system_product,
    update_vaccine,
    update_weight,
    upsert_species_policy,
)

router = APIRouter()


# ── Configuration ────────────────────────────────────────────────────────────


@router.get("/species-policies", response_model=list[SpeciesPolicyResponse])
def list_species_policies_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return list_species_policies(db, company_id=company_id)


@router.put("/species-policies", response_model=SpeciesPolicyResponse)
def upsert_species_policy_endpoint(
    data: SpeciesPolicyUpsert,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    """PUT, not POST: there is at most one policy per species, and writing the
    same species twice edits it rather than failing on the unique constraint."""
    return upsert_species_policy(db, data, company_id=company_id)


@router.delete("/species-policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_species_policy_endpoint(
    policy_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_species_policy(db, policy_id, company_id=company_id)


@router.get("/strains", response_model=list[StrainResponse])
def list_strains_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    species_id: UUID | None = None,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_strains(
        db,
        company_id=company_id,
        species_id=species_id,
        include_inactive=include_inactive,
    )


@router.post(
    "/strains", response_model=StrainResponse, status_code=status.HTTP_201_CREATED
)
def create_strain_endpoint(
    data: StrainCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return create_strain(db, data, company_id=company_id)


@router.patch("/strains/{strain_id}", response_model=StrainResponse)
def update_strain_endpoint(
    strain_id: UUID,
    data: StrainUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_strain(db, strain_id, data, company_id=company_id)


@router.delete("/strains/{strain_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_strain_endpoint(
    strain_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_strain(db, strain_id, company_id=company_id)


@router.get("/exam-parts", response_model=list[ExamPartResponse])
def list_exam_parts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_exam_parts(db, company_id=company_id, include_inactive=include_inactive)


@router.post(
    "/exam-parts", response_model=ExamPartResponse, status_code=status.HTTP_201_CREATED
)
def create_exam_part_endpoint(
    data: ExamPartCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return create_exam_part(db, data, company_id=company_id)


@router.patch("/exam-parts/{part_id}", response_model=ExamPartResponse)
def update_exam_part_endpoint(
    part_id: UUID,
    data: ExamPartUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_exam_part(db, part_id, data, company_id=company_id)


@router.delete("/exam-parts/{part_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exam_part_endpoint(
    part_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_exam_part(db, part_id, company_id=company_id)


# ── Test systems ─────────────────────────────────────────────────────────────


@router.get("/test-systems", response_model=Page[TestSystemListItem])
def list_test_systems_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, description="Match on ID number, chip ID or PO number"
    ),
    arrived_from: date | None = Query(
        default=None, description="Arrived on or after this date"
    ),
    arrived_to: date | None = Query(
        default=None, description="Arrived on or before this date"
    ),
    species_id: UUID | None = None,
    sex: Sex | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    alive_only: bool = False,
    available_only: bool = False,
    dead_only: bool = False,
    sort: str | None = Query(
        default=None,
        description="A column key, -prefixed for descending; blanks sort last",
    ),
    due_within_days: int | None = Query(
        default=None,
        ge=0,
        le=365,
        description="Only animals with a vaccination or physical due by then, overdue included",
    ),
    on: date | None = Query(
        default=None,
        description="Evaluate age and availability as at this date, not today",
    ),
    _=Depends(require_tms_read),
):
    """Paged in the database: the colony is 8,000 animals after the Odoo
    import, and only the page asked for has its figures worked out."""
    return paginate_query(
        db,
        test_systems_query(
            db,
            company_id=company_id,
            search=q,
            arrived_from=arrived_from,
            arrived_to=arrived_to,
            species_id=species_id,
            sex=sex,
            include_archived=include_archived,
            archived_only=archived_only,
            alive_only=alive_only,
            available_only=available_only,
            dead_only=dead_only,
            sort=sort,
            due_within_days=due_within_days,
            on=on,
        ),
        transformer=lambda rows: build_test_system_list(
            db, rows, company_id=company_id, on=on
        ),
    )


@router.post(
    "/test-systems",
    response_model=TestSystemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_test_system_endpoint(
    data: TestSystemCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_create),
):
    return create_test_system(db, data, company_id=company_id)


@router.get("/test-systems/{test_system_id}", response_model=TestSystemResponse)
def read_test_system_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return read_test_system(db, test_system_id, company_id=company_id)


@router.patch("/test-systems/{test_system_id}", response_model=TestSystemResponse)
def update_test_system_endpoint(
    test_system_id: UUID,
    data: TestSystemUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_update),
):
    """Gated on `update`, with the identity fields gated again inside.

    Not two routes: the identity fields arrive in the same PATCH as the rest,
    so a route-level gate would refuse an ordinary edit made by somebody
    without `amend_identity`.
    """
    return update_test_system(
        db,
        test_system_id,
        data,
        company_id=company_id,
        can_amend_identity=holds_permission(db, current_user.user_id, "amend_identity"),
        can_archive=holds_permission(db, current_user.user_id, "archive"),
        actor_id=current_user.user_id,
    )


@router.delete("/test-systems/{test_system_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_system_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_delete),
):
    delete_test_system(db, test_system_id, company_id=company_id)


# ── Weights ──────────────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/weights", response_model=list[WeightResponse]
)
def list_weights_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return list_weights(db, test_system_id, company_id=company_id)


@router.post(
    "/test-systems/{test_system_id}/weights",
    response_model=WeightResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_weight_endpoint(
    test_system_id: UUID,
    data: WeightCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_create),
):
    return create_weight(
        db,
        test_system_id,
        data,
        company_id=company_id,
        user_id=current_user.user_id,
    )


@router.patch(
    "/test-systems/{test_system_id}/weights/{weight_id}",
    response_model=WeightResponse,
)
def update_weight_endpoint(
    test_system_id: UUID,
    weight_id: UUID,
    data: WeightUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_update),
):
    return update_weight(
        db,
        test_system_id,
        weight_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.delete(
    "/test-systems/{test_system_id}/weights/{weight_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_weight_endpoint(
    test_system_id: UUID,
    weight_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_delete),
):
    delete_weight(
        db,
        test_system_id,
        weight_id,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


# ── Temperatures ─────────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/temperatures",
    response_model=list[TemperatureResponse],
)
def list_temperatures_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return list_temperatures(db, test_system_id, company_id=company_id)


# ── Study assignments ────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/study-assignments",
    response_model=list[StudyAssignmentResponse],
)
def list_study_assignments_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return list_study_assignments(db, test_system_id, company_id=company_id)


@router.post(
    "/test-systems/{test_system_id}/study-assignments",
    response_model=StudyAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_study_assignment_endpoint(
    test_system_id: UUID,
    data: StudyAssignmentCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_create),
):
    return create_study_assignment(db, test_system_id, data, company_id=company_id)


@router.patch(
    "/test-systems/{test_system_id}/study-assignments/{assignment_id}",
    response_model=StudyAssignmentResponse,
)
def update_study_assignment_endpoint(
    test_system_id: UUID,
    assignment_id: UUID,
    data: StudyAssignmentUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_update),
):
    return update_study_assignment(
        db,
        test_system_id,
        assignment_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.delete(
    "/test-systems/{test_system_id}/study-assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_study_assignment_endpoint(
    test_system_id: UUID,
    assignment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_tms_delete),
):
    delete_study_assignment(
        db,
        test_system_id,
        assignment_id,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


# ── Vaccinations ─────────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/vaccinations",
    response_model=list[VaccinationResponse],
)
def list_vaccinations_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return health.list_vaccinations(db, test_system_id, company_id=company_id)


# ── Physical exams ───────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/physical-exams",
    response_model=list[PhysicalExamResponse],
)
def list_physical_exams_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return health.list_physical_exams(db, test_system_id, company_id=company_id)


# ── Dental records ───────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/dental-records",
    response_model=list[DentalRecordResponse],
)
def list_dental_records_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return health.list_dental_records(db, test_system_id, company_id=company_id)


# ── Blood work ───────────────────────────────────────────────────────────────


@router.get(
    "/test-systems/{test_system_id}/blood-work",
    response_model=list[BloodWorkResponse],
)
def list_blood_work_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    return health.list_blood_work(db, test_system_id, company_id=company_id)


# ── Purchase intake ──────────────────────────────────────────────────────────
# `intake` is its own verb: a Purchase user holding `purchase:create` must not
# get the power to mint colony records, and a technician without it should not
# be shown the button.
#
# Gated on `intake` ALONE, deliberately, even though these read a purchase
# document. Purchase does not gate reading one: `GET /purchase/orders` carries
# no permission dependency at all, and `purchase/dependencies.py` — which does
# define a read gate — is dead code referenced by nothing, against an app name
# (`purchase_orders`) that no permissions.py declares. Requiring a verb the
# owning module does not enforce would be stricter than Purchase itself and
# would 403 exactly the people meant to press this button.


@router.get(
    "/intake/purchase-order-lines/{line_id}",
    response_model=IntakePreview,
)
def preview_intake_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_intake),
):
    return intake.preview_intake(db, line_id, company_id=company_id)


@router.post(
    "/intake/purchase-order-lines/{line_id}",
    response_model=list[TestSystemResponse],
    status_code=status.HTTP_201_CREATED,
)
def create_from_purchase_line_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_intake),
):
    return intake.create_from_purchase_line(db, line_id, company_id=company_id)


# ── Weight import ────────────────────────────────────────────────────────────


def _import_response(outcome) -> ImportOutcomeResponse:
    return ImportOutcomeResponse(
        total_rows=len(outcome.rows),
        to_create=outcome.to_create,
        to_update=outcome.to_update,
        errors=outcome.errors,
        rows=[ImportRowOutcome(**vars(row)) for row in outcome.rows],
    )


@router.get(
    "/weights/import/template",
    summary="The spreadsheet to fill in for a weight import",
    response_class=Response,
)
def weight_import_template_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_import_weights),
):
    """An .xlsx with the headings the import reads and an example row."""
    return Response(
        content=weight_import.template_workbook(db, company_id),
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": 'attachment; filename="weight-import-template.xlsx"'
        },
    )


@router.post("/weights/import/preview", response_model=ImportOutcomeResponse)
async def preview_weight_import_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile = File(...),
    match_by: Literal["chip_id", "number"] = Form("chip_id"),
    unit: WeightUnit = Form(WeightUnit.kilograms),
    _=Depends(require_tms_import_weights),
):
    """Says exactly what the import will do, row by row, and writes nothing.

    Its own endpoint rather than a flag on the import, so "show me" can never
    be one mistyped parameter away from "do it".
    """
    content = await file.read()
    return _import_response(
        weight_import.parse_and_match(
            db,
            content,
            file.filename or "",
            company_id=company_id,
            match_by=match_by,
            unit=unit,
        )
    )


@router.post("/weights/import", response_model=ImportOutcomeResponse)
async def apply_weight_import_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    match_by: Literal["chip_id", "number"] = Form("chip_id"),
    unit: WeightUnit = Form(WeightUnit.kilograms),
    _=Depends(require_tms_import_weights),
):
    content = await file.read()
    return _import_response(
        weight_import.apply_import(
            db,
            content,
            file.filename or "",
            company_id=company_id,
            match_by=match_by,
            unit=unit,
            user_id=current_user.user_id,
        )
    )


# ── Dashboard ────────────────────────────────────────────────────────────────


@router.get("/dashboard/species", response_model=list[SpeciesBoardRow])
def species_board_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    on: date | None = Query(
        default=None, description="Evaluate availability as at this date"
    ),
    _=Depends(require_tms_read),
):
    return dashboard.species_board(db, company_id=company_id, on=on)


@router.get("/dashboard/due", response_model=list[DueItem])
def due_soon_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    within_days: int = Query(
        default=dashboard.DEFAULT_DUE_WINDOW_DAYS,
        ge=0,
        le=365,
        description="How far ahead to look. Overdue items are always included.",
    ),
    on: date | None = Query(default=None, description="Treat this date as today"),
    _=Depends(require_tms_read),
):
    """Vaccinations, dental work and physicals coming due, overdue first."""
    return dashboard.due_soon(db, company_id=company_id, within_days=within_days, on=on)


# ── Reports ──────────────────────────────────────────────────────────────────


# ── Products that are live animals ───────────────────────────────────────────


@router.delete("/species/{species_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_species_endpoint(
    species_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
    __=Depends(require_hr_species_delete),
):
    """Delete an unused species, from Species Policies. HR owns the list, so
    this needs HR's right to delete one as well as this module's configure."""
    delete_species(db, species_id, company_id=company_id)


@router.get("/test-system-products", response_model=list[ProductOption])
def list_test_system_products_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    """Only the products flagged as test systems — the tab's list."""
    return list_test_system_products(db, company_id=company_id)


@router.patch("/test-system-products/{product_id}", response_model=ProductOption)
def update_test_system_product_endpoint(
    product_id: UUID,
    data: TestSystemProductUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    """Add a product to the list, set its species and sex, or take it off."""
    return update_test_system_product(db, product_id, data, company_id=company_id)


@router.get("/product-options", response_model=list[ProductOption])
def search_product_options_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str = Query(min_length=1, description="Part of a product name or code"),
    _=Depends(require_tms_configure),
):
    """Products by name or code, to add one to the list."""
    return search_product_options(db, company_id=company_id, q=q)


# ── Pickers into Study Radar and Substance Tracker ───────────────────────────


@router.get("/client-options", response_model=list[NamedRef])
def list_client_options_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    """Contacts for the Client picker on a study record, under this module's
    read right rather than a Contacts role."""
    return list_client_options(db, company_id=company_id)


@router.get("/study-options", response_model=list[StudyOption])
def list_study_options_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Search number and title"),
    _=Depends(require_tms_read),
):
    """Active Study Radar studies for the study-record form. Served under
    this module's read right: saying which study an animal was on is colony
    work, whatever else the technician may open."""
    return list_study_options(db, company_id=company_id, q=q)


@router.get("/substance-options", response_model=list[SubstanceOption])
def list_substance_options_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Search number and name"),
    _=Depends(require_tms_read),
):
    """Active articles in Substance Tracker's register, for the same form."""
    return list_substance_options(db, company_id=company_id, q=q)


# ── Record reports ───────────────────────────────────────────────────────────


@router.get("/reports", response_model=list[ReportInfo])
def list_reports_endpoint(
    db: DbSession,
    current_user: CurrentUser,
    _=Depends(require_tms_read),
):
    """The Reports page's cards: the users' reports in the order they listed
    them, then Odoo's two group reports, each marked with whether this
    person may open it."""
    return [
        ReportInfo(
            key=spec.key,
            title=spec.title,
            description=spec.description,
            filters=ReportFilterSet(species=True, dates=spec.dates, window=spec.window),
            section=spec.section,
            allowed=holds_permission(db, current_user.user_id, spec.permission),
            group=spec.group,
        )
        for spec in reports.REPORTS.values()
    ]


@router.get("/reports/{key}")
async def record_report_endpoint(
    key: str,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    species_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    within_days: int | None = Query(default=None, ge=0, le=365),
    format: Literal["json", "csv", "xlsx", "pdf"] = Query(default="json"),
    inline: bool = Query(default=False),
    _=Depends(require_tms_read),
):
    """One of the record reports, as the preview (JSON) or a file.

    The same rows go to every format: the preview is built from the sheet the
    download is built from, so a figure checked on screen is the figure on
    the sheet.
    """
    spec = reports.spec_for(key)
    # Odoo's two group reports need their group's right; the rest, read.
    if not holds_permission(db, current_user.user_id, spec.permission):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{spec.title} is for the {spec.group}.",
        )
    filters = reports.ReportFilters(
        species_id=species_id,
        date_from=date_from,
        date_to=date_to,
        within_days=within_days,
    )
    data = await asyncio.to_thread(spec.build, db, company_id, filters)

    if format == "json":
        return ReportDataResponse(
            key=spec.key,
            title=data.title,
            row_count=data.row_count,
            sheets=[
                {
                    "name": sheet.name,
                    "headers": sheet.headers,
                    "preamble": sheet.preamble,
                    "rows": [[reports.json_cell(v) for v in row] for row in sheet.rows],
                }
                for sheet in data.sheets
            ],
        )
    if format == "csv":
        return Response(
            content=render_csv(data),
            media_type=CSV_MIME,
            headers={"Content-Disposition": f'attachment; filename="{spec.key}.csv"'},
        )
    if format == "xlsx":
        payload = await asyncio.to_thread(render_xlsx, data)
        return Response(
            content=payload,
            media_type=XLSX_MIME,
            headers={"Content-Disposition": f'attachment; filename="{spec.key}.xlsx"'},
        )
    if spec.pdf is not None:
        pdf = await asyncio.to_thread(spec.pdf, db, company_id, filters)
        return pdf_response(pdf, f"{spec.key}.pdf", inline=inline)
    company = await asyncio.to_thread(report_contexts._company_ctx, db, company_id)
    pdf = await asyncio.to_thread(
        render_pdf_table,
        data,
        company=company,
        print_date=date.today().isoformat(),
    )
    return pdf_response(pdf, f"{spec.key}.pdf", inline=inline)


# ── Configuration: colony statuses ───────────────────────────────────────────


@router.get("/colony-statuses", response_model=list[ColonyStatusResponse])
def list_colony_statuses_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_colony_statuses(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/colony-statuses",
    response_model=ColonyStatusResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_colony_status_endpoint(
    data: ColonyStatusCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return create_colony_status(db, data, company_id=company_id)


@router.patch("/colony-statuses/{status_id}", response_model=ColonyStatusResponse)
def update_colony_status_endpoint(
    status_id: UUID,
    data: ColonyStatusUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_colony_status(db, status_id, data, company_id=company_id)


@router.delete("/colony-statuses/{status_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_colony_status_endpoint(
    status_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_colony_status(db, status_id, company_id=company_id)


# ── Configuration: vaccines ──────────────────────────────────────────────────


@router.get("/record-types", response_model=list[str])
def enabled_record_types_endpoint(_=Depends(require_tms_read)):
    """The health-record types this deployment keeps, for Configuration."""
    return enabled_record_types()


@router.get("/test-systems/{test_system_id}/record-types", response_model=list[str])
def record_types_endpoint(
    test_system_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_read),
):
    """The health-record types offered for this animal, by the name the
    record routes use: the ones this deployment has switched on."""
    return record_types_for(db, test_system_id, company_id=company_id)


@router.get("/vaccines", response_model=list[VaccineResponse])
def list_vaccines_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_vaccines(db, company_id=company_id, include_inactive=include_inactive)


@router.post(
    "/vaccines", response_model=VaccineResponse, status_code=status.HTTP_201_CREATED
)
def create_vaccine_endpoint(
    data: VaccineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    # `create`, as a procedure type: whoever records the vaccination is the
    # one who finds the vaccine missing from the list.
    _=Depends(require_tms_create),
):
    return create_vaccine(db, data, company_id=company_id)


@router.patch("/vaccines/{vaccine_id}", response_model=VaccineResponse)
def update_vaccine_endpoint(
    vaccine_id: UUID,
    data: VaccineUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_vaccine(db, vaccine_id, data, company_id=company_id)


@router.delete("/vaccines/{vaccine_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_vaccine_endpoint(
    vaccine_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_vaccine(db, vaccine_id, company_id=company_id)


# ── Configuration: procedure types ───────────────────────────────────────────


@router.get("/procedure-types", response_model=list[ProcedureTypeResponse])
def list_procedure_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_procedure_types(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/procedure-types",
    response_model=ProcedureTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_procedure_type_endpoint(
    data: ProcedureTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    # `create`, not `configure`: like a location, the technician recording the
    # procedure is the one who finds the type missing.
    _=Depends(require_tms_create),
):
    return create_procedure_type(db, data, company_id=company_id)


@router.patch("/procedure-types/{type_id}", response_model=ProcedureTypeResponse)
def update_procedure_type_endpoint(
    type_id: UUID,
    data: ProcedureTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_procedure_type(db, type_id, data, company_id=company_id)


@router.delete("/procedure-types/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_procedure_type_endpoint(
    type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_procedure_type(db, type_id, company_id=company_id)


# ── Configuration: locations ─────────────────────────────────────────────────


@router.get("/locations", response_model=list[LocationResponse])
def list_locations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    _=Depends(require_tms_read),
):
    return list_locations(db, company_id=company_id, include_inactive=include_inactive)


@router.post(
    "/locations", response_model=LocationResponse, status_code=status.HTTP_201_CREATED
)
def create_location_endpoint(
    data: LocationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    # `create`, not `configure`: a cage is created inline from the animal form
    # by whoever is housing the animal, which is Odoo's `can_create="true"`.
    # Gating it behind Configuration would send a technician to find a manager
    # mid-form.
    _=Depends(require_tms_create),
):
    return create_location(db, data, company_id=company_id)


@router.patch("/locations/{location_id}", response_model=LocationResponse)
def update_location_endpoint(
    location_id: UUID,
    data: LocationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    return update_location(db, location_id, data, company_id=company_id)


@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_location_endpoint(
    location_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_tms_configure),
):
    delete_location(db, location_id, company_id=company_id)


# ── The nine shared-shape record types ───────────────────────────────────────
# One reading route each, registered from `records.SPECS` rather than written
# out nine times. Each still carries its real response model, so the OpenAPI
# surface names every field.
#
# Reading only, here and for temperatures, vaccinations, physical exams,
# dental records and blood work above: since 2026-11-18 these fourteen kinds
# are entered in Veterinary Care (`veterinary/services/records.py`, routes
# under /veterinary/animals/{id}/records/{kind}), which calls this module's
# services. This module's page shows them read-only, and the routes that
# added, changed, deleted and countersigned them are gone with its buttons,
# so there is one way in and the veterinary rights decide it. Weights and
# study records are still written here.


def _register_record_routes(spec: records.RecordSpec) -> None:
    base = f"/test-systems/{{test_system_id}}/{spec.path}"

    @router.get(
        base,
        response_model=list[spec.response_schema],
        name=f"list_{spec.path.replace('-', '_')}",
        summary=f"List {spec.label} records",
    )
    def _list(
        test_system_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_tms_read),
    ):
        return records.list_records(db, spec, test_system_id, company_id=company_id)


for _spec in records.SPECS.values():
    _register_record_routes(_spec)
