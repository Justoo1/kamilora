"""Study Radar API endpoints.

ONE router, mounted at ``/api/v1/study_radar`` by ``core/module_loader.py``
purely by directory name. The module is large, so the file is organised into
fixed sections and every handler stays a thin delegation to ``services/`` —
navigate by the section banners.

Sections, in order:
    Reference data (config)
    Species strains (config)
    Study statuses (config)
    Study activities (config)
    Milestone templates (config)
    Studies (the aggregate)
    State machine
    Study numbering
    Audit trail
    Electronic signatures
    Animal groups
    Milestones
    Substance links
    Date-change requests
    Dependencies and feeds
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse

from api.v1.auth.dependencies import CurrentUser
from api.v1.substance_tracker.schemas import SubstanceListItem
from core.db import safe_commit
from core.dependencies import CurrentCompany, DbSession

from .dependencies import (
    held_verbs,
    require_sr_approve_date_change,
    require_sr_bulk_operations,
    require_sr_configure,
    require_sr_create,
    require_sr_delete,
    require_sr_delete_milestone,
    require_sr_manage_animal_groups,
    require_sr_manage_attachments,
    require_sr_manage_costing,
    require_sr_manage_invoice_schedule,
    require_sr_manage_milestones,
    require_sr_manage_operations,
    require_sr_manage_report_runs,
    require_sr_manage_substances,
    require_sr_read,
    require_sr_record_actuals,
    require_sr_request_date_change,
    require_sr_run_reports,
    require_sr_sign,
    require_sr_update,
    require_sr_view_financials,
)
from .domain.state_machine import StudyState
from .models import (
    AdvanceStatus,
    BulkOperationStatus,
    ChangeOrderStatus,
    ChangeRequestStatus,
    DeliveryState,
    RecognitionSnapshot,
    ReferenceDomain,
    ReportStatus,
    ReportType,
    SavedView,
)
from .schemas import (
    AdvanceApplicationRequest,
    AdvanceCloseRequest,
    AdvanceCreate,
    AdvanceResponse,
    AdvanceUpdate,
    AnimalGroupCreate,
    AnimalGroupResponse,
    AnimalGroupUpdate,
    AssumptionCreate,
    AssumptionResponse,
    AssumptionUpdate,
    AttachmentResponse,
    AttachmentReview,
    AttachmentUpdate,
    BulkAnimalGroupCreate,
    BulkOperationResponse,
    BulkPreviewRequest,
    CalendarEntry,
    ChangeOrderCreate,
    ChangeOrderDecision,
    ChangeOrderResponse,
    ChangeOrderUpdate,
    DataQualityCheck,
    DateMonthCreate,
    DateMonthResponse,
    DateMonthUpdate,
    DeliveryResponse,
    DerivedStatus,
    FacilityReservationSummary,
    InvoiceGenerateRequest,
    InvoiceGenerateResponse,
    InvoiceScheduleContainerResponse,
    InvoiceScheduleContainerUpdate,
    InvoiceScheduleGenerateRequest,
    InvoiceScheduleTemplateCreate,
    InvoiceScheduleTemplateResponse,
    InvoiceScheduleTemplateUpdate,
    LinkSubstanceRequest,
    MilestoneDateChangeDecision,
    MilestoneDateChangeRequestCreate,
    MilestoneDateChangeRequestResponse,
    MilestoneDependencyCreate,
    MilestoneDependencyResponse,
    MilestoneGenerateRequest,
    MilestoneMark,
    MilestoneRecalculateRequest,
    MilestoneReopen,
    MilestoneResponse,
    MilestoneTemplateCreate,
    MilestoneTemplateLineCreate,
    MilestoneTemplateLineResponse,
    MilestoneTemplateLineUpdate,
    MilestoneTemplateResponse,
    MilestoneTemplateUpdate,
    MilestoneUpdate,
    PartnerOption,
    PpsConfirmRequest,
    PpsLineCreate,
    PpsLineResponse,
    PpsLineUpdate,
    PpsProgramCreate,
    PpsProgramResponse,
    PpsProgramUpdate,
    PpsWithdrawRequest,
    PpsWorkload,
    RecognitionSnapshotResponse,
    ReferenceValueCreate,
    ReferenceValueResponse,
    ReferenceValueUpdate,
    ReopenStudyRequest,
    ReportRunCreate,
    ReportRunResponse,
    ResyncBaseValueRequest,
    RevenueResponse,
    SavedViewCreate,
    SavedViewResponse,
    SavedViewUpdate,
    SignatureRequest,
    SignatureResponse,
    SpeciesStrainCreate,
    SpeciesStrainResponse,
    SpeciesStrainUpdate,
    StateChangeRequest,
    StatusLadderCheck,
    StudyActivityCreate,
    StudyActivityResponse,
    StudyActivityUpdate,
    StudyBulkDelete,
    StudyBulkDeleteResponse,
    StudyContributorCreate,
    StudyContributorResponse,
    StudyCreate,
    StudyInvoiceItem,
    StudyListItem,
    StudyNumberPreview,
    StudyProgramCreate,
    StudyProgramResponse,
    StudyProgramUpdate,
    StudyResponse,
    StudyStatusCreate,
    StudyStatusResponse,
    StudyStatusUpdate,
    StudySubstanceItem,
    StudyUpdate,
    StudyWipEntryResponse,
    SubscriptionRequest,
    SubscriptionResponse,
    SweepRequest,
    SweepResult,
    TransitionOption,
    WipRebalanceRequest,
    WipRebalanceResult,
    WipSettingsResponse,
    WipSettingsUpdate,
    WorkQueueItem,
)
from .services import accounting_bridge, partner_lookup
from .services import activities as activities_service
from .services import advances as advances_service
from .services import animal_groups as animal_groups_service
from .services import assumptions as assumptions_service
from .services import attachments as attachments_service
from .services import bulk_ops as bulk_ops_service
from .services import change_orders as change_orders_service
from .services import data_quality as data_quality_service
from .services import date_change_requests as change_requests_service
from .services import date_months as date_months_service
from .services import esignature as esignature_service
from .services import financials as financials_service
from .services import invoice_schedule as invoice_schedule_service
from .services import invoicing as invoicing_service
from .services import milestone_templates as templates_service
from .services import milestones as milestones_service
from .services import notifications as notifications_service
from .services import numbering as numbering_service
from .services import pps as pps_service
from .services import reference_values as reference_service
from .services import report_runs as report_runs_service
from .services import studies as studies_service
from .services import study_programs as study_programs_service
from .services import study_status as status_service
from .services import substance_bridge as substance_bridge_service
from .services import transitions as transitions_service
from .services import wip_posting as wip_posting_service

router = APIRouter()


# ── Reference data (config) ───────────────────────────────────────────────────


@router.get(
    "/lookups/partners",
    response_model=list[PartnerOption],
    dependencies=[Depends(require_sr_read)],
)
def list_partner_options(
    db: DbSession,
    company_id: CurrentCompany,
    include: list[UUID] = Query(
        default=[], description="Partners to list whatever they are: the study's own."
    ),
):
    """The study form's Client and Sponsor choices, under this app's ``read``:
    reading a study needs no Partners right."""
    return partner_lookup.partner_options(db, company_id=company_id, include=include)


@router.get(
    "/reference-values",
    response_model=list[ReferenceValueResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_reference_values(
    db: DbSession,
    company_id: CurrentCompany,
    domain: ReferenceDomain | None = Query(
        default=None, description="Restrict to one pick-list."
    ),
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Case-insensitive label search."),
):
    """List reference values, optionally within one domain.

    Reading configuration only needs ``read`` — every study form is a consumer
    of these lists, so gating them behind ``configure`` would make the app
    unusable for anyone who cannot administer it.
    """
    return reference_service.list_reference_values(
        db,
        company_id=company_id,
        domain=domain,
        include_inactive=include_inactive,
        q=q,
    )


@router.get(
    "/reference-values/{value_id}",
    response_model=ReferenceValueResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_reference_value(db: DbSession, company_id: CurrentCompany, value_id: UUID):
    return reference_service.get_reference_value(db, value_id, company_id=company_id)


@router.post(
    "/reference-values",
    response_model=ReferenceValueResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_reference_value(
    db: DbSession, company_id: CurrentCompany, data: ReferenceValueCreate
):
    return reference_service.create_reference_value(db, data, company_id=company_id)


@router.patch(
    "/reference-values/{value_id}",
    response_model=ReferenceValueResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_reference_value(
    db: DbSession,
    company_id: CurrentCompany,
    value_id: UUID,
    data: ReferenceValueUpdate,
):
    return reference_service.update_reference_value(
        db, value_id, data, company_id=company_id
    )


@router.delete(
    "/reference-values/{value_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_reference_value(db: DbSession, company_id: CurrentCompany, value_id: UUID):
    """Delete a reference value.

    Refuses (409) while anything still points at it. Deactivating is the normal
    way to retire a value that has history behind it.
    """
    reference_service.delete_reference_value(db, value_id, company_id=company_id)


# ── Species strains (config) ──────────────────────────────────────────────────


@router.get(
    "/species-strains",
    response_model=list[SpeciesStrainResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_species_strains(
    db: DbSession,
    company_id: CurrentCompany,
    species_id: UUID | None = None,
    include_inactive: bool = False,
):
    return reference_service.list_species_strains(
        db,
        company_id=company_id,
        species_id=species_id,
        include_inactive=include_inactive,
    )


@router.post(
    "/species-strains",
    response_model=SpeciesStrainResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_species_strain(
    db: DbSession, company_id: CurrentCompany, data: SpeciesStrainCreate
):
    return reference_service.create_species_strain(db, data, company_id=company_id)


@router.patch(
    "/species-strains/{strain_id}",
    response_model=SpeciesStrainResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_species_strain(
    db: DbSession,
    company_id: CurrentCompany,
    strain_id: UUID,
    data: SpeciesStrainUpdate,
):
    return reference_service.update_species_strain(
        db, strain_id, data, company_id=company_id
    )


@router.delete(
    "/species-strains/{strain_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_species_strain(db: DbSession, company_id: CurrentCompany, strain_id: UUID):
    reference_service.delete_species_strain(db, strain_id, company_id=company_id)


# ── Study programs (config) ───────────────────────────────────────────────────


@router.get(
    "/study-programs",
    response_model=list[StudyProgramResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_study_programs(
    db: DbSession,
    company_id: CurrentCompany,
    client_partner_id: UUID | None = None,
    include_inactive: bool = False,
):
    return study_programs_service.list_study_programs(
        db,
        company_id=company_id,
        client_partner_id=client_partner_id,
        include_inactive=include_inactive,
    )


@router.post(
    "/study-programs",
    response_model=StudyProgramResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_study_program(
    db: DbSession, company_id: CurrentCompany, data: StudyProgramCreate
):
    return study_programs_service.create_study_program(db, data, company_id=company_id)


@router.patch(
    "/study-programs/{program_id}",
    response_model=StudyProgramResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_study_program(
    db: DbSession,
    company_id: CurrentCompany,
    program_id: UUID,
    data: StudyProgramUpdate,
):
    return study_programs_service.update_study_program(
        db, program_id, data, company_id=company_id
    )


@router.delete(
    "/study-programs/{program_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_study_program(db: DbSession, company_id: CurrentCompany, program_id: UUID):
    study_programs_service.delete_study_program(db, program_id, company_id=company_id)


# ── Date months (config) ──────────────────────────────────────────────────────


@router.get(
    "/date-months",
    response_model=list[DateMonthResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_date_months(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = False
):
    return date_months_service.list_date_months(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/date-months",
    response_model=DateMonthResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_date_month(db: DbSession, company_id: CurrentCompany, data: DateMonthCreate):
    return date_months_service.create_date_month(db, data, company_id=company_id)


@router.patch(
    "/date-months/{month_id}",
    response_model=DateMonthResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_date_month(
    db: DbSession, company_id: CurrentCompany, month_id: UUID, data: DateMonthUpdate
):
    return date_months_service.update_date_month(
        db, month_id, data, company_id=company_id
    )


@router.delete(
    "/date-months/{month_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_date_month(db: DbSession, company_id: CurrentCompany, month_id: UUID):
    date_months_service.delete_date_month(db, month_id, company_id=company_id)


# ── Study statuses (config) ───────────────────────────────────────────────────


@router.get(
    "/statuses",
    response_model=list[StudyStatusResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_statuses(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = False
):
    """The status ladder, in sequence order."""
    return status_service.list_statuses(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.get(
    "/statuses/ladder-check",
    response_model=StatusLadderCheck,
    dependencies=[Depends(require_sr_read)],
)
def check_status_ladder(db: DbSession, company_id: CurrentCompany):
    """Do the active statuses' percentages still sum to 100%? (spec 9.10)

    Declared before ``/statuses/{status_id}`` so the literal path wins the
    route match against the UUID parameter.
    """
    return status_service.check_ladder(db, company_id=company_id)


@router.get(
    "/statuses/{status_id}",
    response_model=StudyStatusResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_status(db: DbSession, company_id: CurrentCompany, status_id: UUID):
    return status_service.get_status(db, status_id, company_id=company_id)


@router.post(
    "/statuses",
    response_model=StudyStatusResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_status(db: DbSession, company_id: CurrentCompany, data: StudyStatusCreate):
    return status_service.create_status(db, data, company_id=company_id)


@router.patch(
    "/statuses/{status_id}",
    response_model=StudyStatusResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_status(
    db: DbSession,
    company_id: CurrentCompany,
    status_id: UUID,
    data: StudyStatusUpdate,
):
    return status_service.update_status(db, status_id, data, company_id=company_id)


@router.delete(
    "/statuses/{status_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_status(db: DbSession, company_id: CurrentCompany, status_id: UUID):
    status_service.delete_status(db, status_id, company_id=company_id)


# ── Study activities (config) ─────────────────────────────────────────────────


@router.get(
    "/activities",
    response_model=list[StudyActivityResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_activities(
    db: DbSession,
    company_id: CurrentCompany,
    status_id: UUID | None = None,
    default_only: bool = False,
    include_inactive: bool = False,
):
    return activities_service.list_activities(
        db,
        company_id=company_id,
        status_id=status_id,
        default_only=default_only,
        include_inactive=include_inactive,
    )


@router.get(
    "/activities/{activity_id}",
    response_model=StudyActivityResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_activity(db: DbSession, company_id: CurrentCompany, activity_id: UUID):
    return activities_service.get_activity(db, activity_id, company_id=company_id)


@router.post(
    "/activities",
    response_model=StudyActivityResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_activity(
    db: DbSession, company_id: CurrentCompany, data: StudyActivityCreate
):
    return activities_service.create_activity(db, data, company_id=company_id)


@router.patch(
    "/activities/{activity_id}",
    response_model=StudyActivityResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_activity(
    db: DbSession,
    company_id: CurrentCompany,
    activity_id: UUID,
    data: StudyActivityUpdate,
):
    return activities_service.update_activity(
        db, activity_id, data, company_id=company_id
    )


@router.delete(
    "/activities/{activity_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_activity(db: DbSession, company_id: CurrentCompany, activity_id: UUID):
    activities_service.delete_activity(db, activity_id, company_id=company_id)


# ── Milestone templates (config) ──────────────────────────────────────────────


@router.get(
    "/milestone-templates",
    response_model=list[MilestoneTemplateResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_milestone_templates(
    db: DbSession,
    company_id: CurrentCompany,
    study_type_id: UUID | None = None,
    include_inactive: bool = False,
):
    return templates_service.list_templates(
        db,
        company_id=company_id,
        study_type_id=study_type_id,
        include_inactive=include_inactive,
    )


@router.get(
    "/milestone-templates/{template_id}",
    response_model=MilestoneTemplateResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_milestone_template(
    db: DbSession, company_id: CurrentCompany, template_id: UUID
):
    return templates_service.get_template(db, template_id, company_id=company_id)


@router.post(
    "/milestone-templates",
    response_model=MilestoneTemplateResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_milestone_template(
    db: DbSession, company_id: CurrentCompany, data: MilestoneTemplateCreate
):
    """Create a template together with its lines, in one transaction."""
    return templates_service.create_template(db, data, company_id=company_id)


@router.patch(
    "/milestone-templates/{template_id}",
    response_model=MilestoneTemplateResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_milestone_template(
    db: DbSession,
    company_id: CurrentCompany,
    template_id: UUID,
    data: MilestoneTemplateUpdate,
):
    return templates_service.update_template(
        db, template_id, data, company_id=company_id
    )


@router.delete(
    "/milestone-templates/{template_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_milestone_template(
    db: DbSession, company_id: CurrentCompany, template_id: UUID
):
    templates_service.delete_template(db, template_id, company_id=company_id)


@router.post(
    "/milestone-templates/{template_id}/lines",
    response_model=MilestoneTemplateLineResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def add_milestone_template_line(
    db: DbSession,
    company_id: CurrentCompany,
    template_id: UUID,
    data: MilestoneTemplateLineCreate,
):
    return templates_service.add_line(db, template_id, data, company_id=company_id)


@router.patch(
    "/milestone-templates/{template_id}/lines/{line_id}",
    response_model=MilestoneTemplateLineResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_milestone_template_line(
    db: DbSession,
    company_id: CurrentCompany,
    template_id: UUID,
    line_id: UUID,
    data: MilestoneTemplateLineUpdate,
):
    return templates_service.update_line(
        db, template_id, line_id, data, company_id=company_id
    )


@router.delete(
    "/milestone-templates/{template_id}/lines/{line_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_milestone_template_line(
    db: DbSession, company_id: CurrentCompany, template_id: UUID, line_id: UUID
):
    templates_service.delete_line(db, template_id, line_id, company_id=company_id)


# ── Studies (the aggregate) ───────────────────────────────────────────────────


def _serialise_study(
    study, *, include_financials: bool, db=None, company_id=None
) -> StudyResponse:
    """Build the aggregate response, omitting money the caller may not see.

    Spec 8 asks for field-level restriction on the costing and accounting
    fields. The block is dropped here, on the server, rather than hidden in the
    UI: the legacy Accounting tab was merely invisible while the data still
    reached the browser.

    ``unapplied_advance_balance`` is filled in here rather than read off the
    row, because there is no column behind it -- it is summed live from
    ``sr_customer_advance`` (spec 9.3). A cached copy would be a second figure
    for the same money, free to drift from the liability account it mirrors.
    """
    payload = StudyResponse.model_validate(study)
    if not include_financials:
        payload.financials = None
    elif payload.financials is not None and db is not None:
        payload.financials.unapplied_advance_balance = (
            advances_service.unapplied_balance(db, study.id, company_id=company_id)
        )
    return payload


@router.get(
    "/studies",
    response_model=list[StudyListItem],
    dependencies=[Depends(require_sr_read)],
)
def list_studies(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Search title and study number."),
    state: StudyState | None = None,
    status_id: UUID | None = None,
    study_director_id: UUID | None = None,
    study_coordinator_id: UUID | None = None,
    sponsor_id: UUID | None = None,
    is_glp: bool | None = None,
    include_archived: bool = False,
    include_inactive: bool = False,
    sort: str | None = Query(
        default=None,
        description="Column key (see STUDY_SORT_COLUMNS), '-' prefix for descending.",
    ),
):
    """The study list. Archived studies are excluded unless asked for."""
    return studies_service.list_studies(
        db,
        company_id=company_id,
        q=q,
        state=state,
        status_id=status_id,
        study_director_id=study_director_id,
        study_coordinator_id=study_coordinator_id,
        sponsor_id=sponsor_id,
        is_glp=is_glp,
        include_archived=include_archived,
        include_inactive=include_inactive,
        sort=sort,
    )


@router.get(
    "/studies/{study_id}",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
):
    """One study, as a single aggregate across its five tables."""
    study = studies_service.get_study(db, study_id, company_id=company_id)
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.post(
    "/studies",
    response_model=StudyResponse,
    status_code=201,
    dependencies=[Depends(require_sr_create)],
)
def create_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: StudyCreate,
):
    """Create a study in the ``new`` state, with its four satellite rows."""
    study = studies_service.create_study(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.patch(
    "/studies/{study_id}",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_update)],
)
def update_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: StudyUpdate,
):
    """Patch the aggregate.

    Send ``expected_version`` to be told (409) when someone else changed the
    study first, and ``reason`` when the payload touches a regulated field —
    the error names which fields need one.
    """
    study = studies_service.update_study(
        db,
        study_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
        expected_version=data.expected_version,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.post(
    "/studies/{study_id}/contributors",
    response_model=StudyContributorResponse,
    status_code=201,
    dependencies=[Depends(require_sr_update)],
)
def add_study_contributor(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: StudyContributorCreate,
):
    """A role-typed person on a study, beyond the four named on the study
    itself — technicians, formulators, anyone the Master Study Schedule
    needs to print. Gated by the same `update` verb as the rest of the
    Client/Personnel section these rows sit alongside."""
    return studies_service.add_contributor(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.delete(
    "/studies/{study_id}/contributors/{contributor_id}",
    status_code=204,
    dependencies=[Depends(require_sr_update)],
)
def remove_study_contributor(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    contributor_id: UUID,
):
    studies_service.remove_contributor(
        db,
        study_id,
        contributor_id,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.delete(
    "/studies/{study_id}",
    status_code=204,
    dependencies=[Depends(require_sr_delete)],
)
def delete_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    reason: str = Query(min_length=1, description="Why this study is being deleted."),
):
    """Delete a study entered in error.

    The history survives the deletion: a Chatter thread is linked by a
    ``(res_model, res_id)`` pair with no foreign key, so nothing cascades the
    record of what happened away with the record itself.
    """
    studies_service.delete_study(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


@router.post(
    "/studies/bulk-delete",
    response_model=StudyBulkDeleteResponse,
    dependencies=[Depends(require_sr_delete)],
)
def bulk_delete_studies(
    data: StudyBulkDelete,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Delete several studies at once (e.g. from the Archived Studies list).

    All-or-nothing — see ``studies_service.bulk_delete_studies``.
    """
    deleted = studies_service.bulk_delete_studies(
        db,
        data.ids,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )
    return StudyBulkDeleteResponse(deleted=deleted)


# ── State machine ─────────────────────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/facility-reservations",
    response_model=list[FacilityReservationSummary],
    dependencies=[Depends(require_sr_read)],
)
def get_study_facility_reservations(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
):
    """Rooms booked for this study, per the read-only "Rooms" tab. Gated only
    by Study Radar's own `read` verb -- a Study Coordinator viewing their own
    study should never need a Facility permission just to see what's booked."""
    return studies_service.get_facility_reservations(
        db, study_id, company_id=company_id
    )


@router.get(
    "/studies/{study_id}/transitions",
    response_model=list[TransitionOption],
    dependencies=[Depends(require_sr_read)],
)
def list_transitions(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
):
    """Every state reachable in one step, and whether this caller can get there.

    Drives the kanban's drop targets and the detail page's action bar.
    Unavailable targets come back with the reason rather than being omitted.
    """
    return transitions_service.available_transitions(
        db,
        study_id,
        company_id=company_id,
        held_permissions=held_verbs(db, current_user.user_id),
    )


@router.patch(
    "/studies/{study_id}/state",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_read)],
)
def change_state(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    study_id: UUID,
    data: StateChangeRequest,
):
    """Move a study through its lifecycle.

    The only endpoint that writes ``state``. The transition table decides
    whether the move is legal, which verb it needs, what must be true first, and
    whether it must be signed — this handler only carries the request to it.

    Guarded by ``read`` rather than a specific verb because the verb depends on
    the transition: the table names it, and the service enforces it per move.
    """
    study = transitions_service.change_state(
        db,
        study_id,
        data.target,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        password=data.password,
        force=data.force,
        expected_version=data.expected_version,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.post(
    "/studies/{study_id}/uncancel",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_read)],
)
def uncancel_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: ReopenStudyRequest,
):
    """Restore a cancelled study to the state it was cancelled from.

    Outside the transition table: where it lands depends on
    ``state_before_terminal``, not a fixed pair, same as why
    ``generate_study_number`` is a named action rather than a table entry.
    Guarded by ``read`` for the same reason ``change_state`` is — the actual
    verb (``manage_operations``) is enforced inside the service.
    """
    study = transitions_service.uncancel_study(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        expected_version=data.expected_version,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.post(
    "/studies/{study_id}/unarchive",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_read)],
)
def unarchive_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: ReopenStudyRequest,
):
    """Restore an archived ("completed") study to the state it was archived from.

    Same shape as ``uncancel_study`` above — see its docstring.
    """
    study = transitions_service.unarchive_study(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
        reason=data.reason,
        expected_version=data.expected_version,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


# ── Study numbering (spec 5.2) ────────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/number",
    response_model=StudyNumberPreview,
    dependencies=[Depends(require_sr_read)],
)
def preview_study_number(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """Can this study be numbered yet, and if not, what is missing?"""
    study = studies_service.get_study(db, study_id, company_id=company_id)
    missing = numbering_service.missing_parts(study.design)
    return StudyNumberPreview(
        study_number=study.study_number,
        can_generate=not missing and not study.study_number,
        missing=missing,
    )


@router.post(
    "/studies/{study_id}/number",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_update)],
)
def generate_study_number(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    reason: str | None = None,
):
    """Assign this study's number.

    Idempotent: a study that already has one keeps it. Re-issuing would orphan
    every document, sample and invoice that quotes the old number.
    """
    study = studies_service.assign_study_number(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


# ── History ───────────────────────────────────────────────────────────────────
#
# There are no audit endpoints here any more. A study's history lives in its
# Chatter thread, served by the platform's own routes --
# `GET /chatter/sr_study/{study_id}/messages` -- which inherit this module's
# RBAC through `register_chatter_model(Study, app_name="study_radar")`: anyone
# who can read a study can read its history, and anyone who can update it can
# post to it. Duplicating those routes here would only give them a second place
# to drift.


# ── Electronic signatures (spec 9.1) ──────────────────────────────────────────


@router.get(
    "/studies/{study_id}/signatures",
    response_model=list[SignatureResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_study_signatures(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """This study's signatures, oldest first.

    Each carries ``is_still_valid``: false means the record has changed since it
    was signed. That is not a forgery — the thing beneath the signature moved —
    but an inspector has to be able to see it.
    """
    studies_service.get_study(db, study_id, company_id=company_id)
    # Every signature on the study, including those filed against its
    # satellites -- a PPS confirmation hashes the programme rather than the
    # study header, but it is still one of this study's signatures.
    signatures = esignature_service.list_for_study(
        db, company_id=company_id, study_id=study_id
    )
    results = []
    for signature in signatures:
        payload = SignatureResponse.model_validate(signature)
        payload.is_still_valid = esignature_service.is_still_valid(db, signature)
        results.append(payload)
    return results


@router.post(
    "/studies/{study_id}/signatures",
    response_model=SignatureResponse,
    status_code=201,
    dependencies=[Depends(require_sr_sign)],
)
def sign_study(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    study_id: UUID,
    data: SignatureRequest,
):
    """Apply an electronic signature to a study (21 CFR Part 11).

    The password is re-verified at this moment and never stored: holding a
    session proves someone logged in earlier, not who is at the keyboard now.
    """
    studies_service.get_study(db, study_id, company_id=company_id)
    signature = esignature_service.sign(
        db,
        company_id=company_id,
        entity_type="sr_study",
        entity_id=study_id,
        meaning=data.meaning,
        signer_id=current_user.user_id,
        password=data.password,
        reason=data.reason,
        signed_meaning=data.signed_meaning,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    safe_commit(db)
    db.refresh(signature)
    payload = SignatureResponse.model_validate(signature)
    payload.is_still_valid = True
    return payload


# ── Animal groups ─────────────────────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/animal-groups",
    response_model=list[AnimalGroupResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_animal_groups(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    return animal_groups_service.list_groups(db, study_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/animal-groups",
    response_model=AnimalGroupResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_animal_groups)],
)
def create_animal_group(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: AnimalGroupCreate,
):
    return animal_groups_service.create_group(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/studies/{study_id}/animal-groups/bulk",
    response_model=list[AnimalGroupResponse],
    status_code=201,
    dependencies=[Depends(require_sr_manage_animal_groups)],
)
def create_animal_groups_in_bulk(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: BulkAnimalGroupCreate,
):
    """Create N identically-sized groups at once.

    Numbering continues from the highest existing group, so adding a recovery
    group to an existing design tops it up rather than colliding.
    """
    return animal_groups_service.create_groups_in_bulk(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.patch(
    "/studies/{study_id}/animal-groups/{group_id}",
    response_model=AnimalGroupResponse,
    dependencies=[Depends(require_sr_manage_animal_groups)],
)
def update_animal_group(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    group_id: UUID,
    data: AnimalGroupUpdate,
):
    return animal_groups_service.update_group(
        db,
        study_id,
        group_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.delete(
    "/studies/{study_id}/animal-groups/{group_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_animal_groups)],
)
def delete_animal_group(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    group_id: UUID,
):
    animal_groups_service.delete_group(
        db, study_id, group_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Milestones ────────────────────────────────────────────────────────────────


def _milestone_response(milestone) -> MilestoneResponse:
    """Attach the open date-change request, if there is one.

    A read-only projection. The legacy equivalents were writable fields on the
    milestone, which is how a requested date could be applied without anyone
    approving it.
    """
    payload = MilestoneResponse.model_validate(milestone)
    open_request = next(
        (
            request
            for request in milestone.change_requests
            if request.status == ChangeRequestStatus.pending
        ),
        None,
    )
    if open_request is not None:
        payload.open_change_request = MilestoneDateChangeRequestResponse.model_validate(
            open_request
        )
    return payload


@router.get(
    "/studies/{study_id}/milestones",
    response_model=list[MilestoneResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_milestones(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """A study's milestones, in sequence order."""
    return [
        _milestone_response(m)
        for m in milestones_service.list_milestones(db, study_id, company_id=company_id)
    ]


@router.post(
    "/studies/{study_id}/milestones/generate",
    response_model=list[MilestoneResponse],
    dependencies=[Depends(require_sr_manage_milestones)],
)
def generate_milestones(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: MilestoneGenerateRequest,
):
    """Build this study's milestones from a template.

    Idempotent — activities the study already has are left alone, so it is safe
    to re-run after a template gains a line. The legacy version had no such
    guarantee.
    """
    created = milestones_service.generate_milestones(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        template_id=data.template_id,
    )
    return [_milestone_response(m) for m in created]


@router.post(
    "/studies/{study_id}/milestones/recalculate",
    response_model=list[MilestoneResponse],
    dependencies=[Depends(require_sr_manage_milestones)],
)
def recalculate_milestone_dates(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: MilestoneRecalculateRequest,
):
    """Cascade estimated dates down the template chain.

    Milestones already started are left alone: their dates record what happened,
    not a plan to be recomputed.
    """
    updated = milestones_service.recalculate_dates(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        start_from=data.start_from,
    )
    return [_milestone_response(m) for m in updated]


@router.get(
    "/studies/{study_id}/milestones/{milestone_id}",
    response_model=MilestoneResponse,
    dependencies=[Depends(require_sr_read)],
)
def get_milestone(
    db: DbSession, company_id: CurrentCompany, study_id: UUID, milestone_id: UUID
):
    return _milestone_response(
        milestones_service.get_milestone(
            db, study_id, milestone_id, company_id=company_id
        )
    )


@router.patch(
    "/studies/{study_id}/milestones/{milestone_id}",
    response_model=MilestoneResponse,
    dependencies=[Depends(require_sr_manage_milestones)],
)
def update_milestone(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    data: MilestoneUpdate,
):
    """Edit the plan. Actual dates go through start/complete."""
    return _milestone_response(
        milestones_service.update_milestone(
            db,
            study_id,
            milestone_id,
            data,
            company_id=company_id,
            actor_id=current_user.user_id,
        )
    )


@router.delete(
    "/studies/{study_id}/milestones/{milestone_id}",
    status_code=204,
    dependencies=[Depends(require_sr_delete_milestone)],
)
def delete_milestone(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    reason: str = Query(min_length=1, description="Why this milestone is going."),
):
    """Delete a milestone.

    Behind its own verb — the legacy system had a whole group ("Can Delete
    Milestone") for this one action — and refused once work has been recorded
    against it.
    """
    milestones_service.delete_milestone(
        db,
        study_id,
        milestone_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


# ── Recording work ────────────────────────────────────────────────────────────


@router.post(
    "/studies/{study_id}/milestones/{milestone_id}/start",
    response_model=MilestoneResponse,
    dependencies=[Depends(require_sr_record_actuals)],
)
def mark_milestone_started(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    data: MilestoneMark,
):
    """Record that work began.

    Guarded by ``record_milestone_actuals`` — the verb bench roles hold, so a
    technician can write up their own work without being able to reshape the
    schedule.
    """
    return _milestone_response(
        milestones_service.mark_started(
            db,
            study_id,
            milestone_id,
            company_id=company_id,
            actor_id=current_user.user_id,
            on=data.on,
            reason=data.reason,
            force=data.force,
        )
    )


@router.post(
    "/studies/{study_id}/milestones/{milestone_id}/complete",
    response_model=MilestoneResponse,
    dependencies=[Depends(require_sr_record_actuals)],
)
def mark_milestone_complete(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    data: MilestoneMark,
):
    """Record that work finished, and re-derive the study's status.

    The recompute is part of this call rather than something a caller has to
    remember — completing a milestone is what moves a study through its statuses
    and therefore its recognised revenue.
    """
    return _milestone_response(
        milestones_service.mark_complete(
            db,
            study_id,
            milestone_id,
            company_id=company_id,
            actor_id=current_user.user_id,
            on=data.on,
            reason=data.reason,
            force=data.force,
        )
    )


@router.post(
    "/studies/{study_id}/milestones/{milestone_id}/reopen",
    response_model=MilestoneResponse,
    dependencies=[Depends(require_sr_manage_milestones)],
)
def reopen_milestone(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    data: MilestoneReopen,
):
    """Clear a completion recorded in error.

    Held to `manage_milestones` rather than `record_milestone_actuals`: undoing
    a completion moves the study's status backwards, which is not the same act
    as writing up your own work.
    """
    return _milestone_response(
        milestones_service.reopen(
            db,
            study_id,
            milestone_id,
            company_id=company_id,
            actor_id=current_user.user_id,
            reason=data.reason,
        )
    )


@router.get(
    "/studies/{study_id}/derived-status",
    response_model=DerivedStatus,
    dependencies=[Depends(require_sr_read)],
)
def get_derived_status(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """What the milestones say the status is, next to what is stored.

    Exposed so QA can check the rule without reading the database. The legacy
    derivation was dead code — its only caller commented out — so nobody could.
    """
    study = studies_service.get_study(db, study_id, company_id=company_id)
    derived = milestones_service.derive_status_id(db, study_id, company_id=company_id)
    return DerivedStatus(
        derived_status_id=derived,
        stored_status_id=study.status_id,
        in_step=derived == study.status_id,
    )


# ── Substance links ────────────────────────────────────────────────────────────
# Booking an EXISTING Substance Tracker register row onto this study — never
# creating one. See services/substance_bridge.py for why this crosses into
# another app's tables.


@router.get(
    "/studies/{study_id}/substances",
    response_model=list[StudySubstanceItem],
    dependencies=[Depends(require_sr_read)],
)
def list_study_substances(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """Substances already booked in for this study, each with how much of it
    this study itself has drawn."""
    return [
        StudySubstanceItem(
            id=substance.id,
            kind=substance.kind,
            number=substance.number,
            barcode=substance.barcode,
            name=substance.name,
            name_ref_id=substance.name_ref_id,
            dea_schedule=substance.dea_schedule,
            batch_lot_number=substance.batch_lot_number,
            date_received=substance.date_received,
            expiration_date=substance.expiration_date,
            storage_location_id=substance.storage_location_id,
            amount_received=substance.amount_received,
            amount_received_unit_id=substance.amount_received_unit_id,
            is_active=substance.is_active,
            version=substance.version,
            amount_used=used,
        )
        for substance, used in substance_bridge_service.list_study_substances(
            db, study_id, company_id=company_id
        )
    ]


@router.get(
    "/studies/{study_id}/substances/search",
    response_model=list[SubstanceListItem],
    dependencies=[Depends(require_sr_manage_substances)],
)
def search_study_substances(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    q: str | None = Query(default=None, description="Number, name, lot or barcode"),
):
    """Substances this study could still be booked onto — the Substance
    Tracker register minus whatever it already has."""
    return substance_bridge_service.search_linkable_substances(
        db, study_id, company_id=company_id, q=q
    )


@router.post(
    "/studies/{study_id}/substances",
    response_model=SubstanceListItem,
    dependencies=[Depends(require_sr_manage_substances)],
)
def link_study_substance(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    data: LinkSubstanceRequest,
):
    """Book an existing substance onto this study."""
    return substance_bridge_service.link_substance(
        db, study_id, data.substance_id, company_id=company_id
    )


@router.delete(
    "/studies/{study_id}/substances/{substance_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_substances)],
)
def unlink_study_substance(
    db: DbSession, company_id: CurrentCompany, study_id: UUID, substance_id: UUID
):
    """Remove this study from a substance's booking — the substance itself
    (and any other study it's still linked to) is untouched."""
    substance_bridge_service.unlink_substance(
        db, study_id, substance_id, company_id=company_id
    )


# ── Date-change requests (spec 5.5) ───────────────────────────────────────────


@router.get(
    "/studies/{study_id}/date-change-requests",
    response_model=list[MilestoneDateChangeRequestResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_date_change_requests(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    status: ChangeRequestStatus | None = None,
):
    return change_requests_service.list_requests(
        db, company_id=company_id, study_id=study_id, status=status
    )


@router.post(
    "/studies/{study_id}/milestones/{milestone_id}/date-change-requests",
    response_model=MilestoneDateChangeRequestResponse,
    status_code=201,
    dependencies=[Depends(require_sr_request_date_change)],
)
def submit_date_change_request(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    milestone_id: UUID,
    data: MilestoneDateChangeRequestCreate,
):
    """Ask for a milestone's estimated dates to be moved.

    One open request per milestone: two people asking for different dates at
    once leaves an approver no way to know which they are agreeing to.
    """
    return change_requests_service.submit(
        db,
        study_id,
        milestone_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.post(
    "/date-change-requests/{request_id}/approve",
    response_model=MilestoneDateChangeRequestResponse,
    dependencies=[Depends(require_sr_approve_date_change)],
)
def approve_date_change_request(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request_id: UUID,
    data: MilestoneDateChangeDecision,
):
    """Accept a request and apply its dates.

    The requester's reason travels onto the milestone's audit entry, so the
    trail says why the date moved without anyone having to open the request.
    """
    return change_requests_service.approve(
        db,
        request_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        note=data.note,
    )


@router.post(
    "/date-change-requests/{request_id}/reject",
    response_model=MilestoneDateChangeRequestResponse,
    dependencies=[Depends(require_sr_approve_date_change)],
)
def reject_date_change_request(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request_id: UUID,
    data: MilestoneDateChangeDecision,
):
    """Refuse a request, keeping the record of it.

    A note is required: a refusal without a stated reason tells the requester
    nothing, and an inspector less. The legacy system could not express a
    rejection at all — it looked identical to a request never made.
    """
    if not (data.note or "").strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "change_request.note_required",
                "message": "Say why the request is being refused.",
            },
        )
    return change_requests_service.reject(
        db,
        request_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        note=data.note,
    )


# ── Dependencies and feeds ────────────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/milestone-dependencies",
    response_model=list[MilestoneDependencyResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_milestone_dependencies(
    db: DbSession, company_id: CurrentCompany, study_id: UUID
):
    """The Gantt's dependency links."""
    return milestones_service.list_dependencies(db, study_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/milestone-dependencies",
    response_model=MilestoneDependencyResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_milestones)],
)
def add_milestone_dependency(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: MilestoneDependencyCreate,
):
    """Link two milestones.

    Refused (409) if it would make the schedule circular — the database catches
    a one-step cycle, and the service walks the graph for longer ones.
    """
    return milestones_service.add_dependency(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.delete(
    "/studies/{study_id}/milestone-dependencies/{dependency_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_milestones)],
)
def delete_milestone_dependency(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    dependency_id: UUID,
):
    milestones_service.delete_dependency(
        db,
        study_id,
        dependency_id,
        company_id=company_id,
        actor_id=current_user.user_id,
    )


@router.get(
    "/milestones/calendar",
    response_model=list[CalendarEntry],
    dependencies=[Depends(require_sr_read)],
)
def milestone_calendar(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date | None = None,
    date_to: date | None = None,
    study_id: UUID | None = None,
    user_responsible_id: UUID | None = Query(
        default=None, description="Only milestones this person owns."
    ),
):
    """Milestones in a date window, across studies.

    One endpoint for both the per-study and the cross-study calendar (spec 6),
    and the same rows feed the Gantt — they differ in how they are drawn, not in
    what they are.
    """
    return milestones_service.calendar_feed(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        study_id=study_id,
        user_responsible_id=user_responsible_id,
    )


# ── Change orders (spec 4.2) ──────────────────────────────────────────────────


@router.get(
    "/change-orders",
    response_model=list[ChangeOrderResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_change_orders(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID | None = None,
    status: ChangeOrderStatus | None = None,
):
    """Change orders across the tenant, or one study's.

    Behind `view_financials` rather than `read`: a change order is a priced
    document, and spec 8 restricts costing to the roles that own it.
    """
    return change_orders_service.list_change_orders(
        db, company_id=company_id, study_id=study_id, status=status
    )


@router.get(
    "/change-orders/{change_order_id}",
    response_model=ChangeOrderResponse,
    dependencies=[Depends(require_sr_view_financials)],
)
def get_change_order(db: DbSession, company_id: CurrentCompany, change_order_id: UUID):
    return change_orders_service.get_change_order(
        db, change_order_id, company_id=company_id
    )


@router.post(
    "/studies/{study_id}/change-orders",
    response_model=ChangeOrderResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_costing)],
)
def create_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: ChangeOrderCreate,
):
    """Raise a change order. It starts as a draft and moves no money.

    The legacy model had no status at all, so a half-written change order moved
    the study's value -- and therefore its recognised revenue -- the moment
    somebody added a line.
    """
    return change_orders_service.create_change_order(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.patch(
    "/change-orders/{change_order_id}",
    response_model=ChangeOrderResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def update_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    change_order_id: UUID,
    data: ChangeOrderUpdate,
):
    """Edit a draft. An approved change order is part of an agreed value and is
    superseded by a new one, not edited."""
    return change_orders_service.update_change_order(
        db, change_order_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/change-orders/{change_order_id}/approve",
    response_model=ChangeOrderResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def approve_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    change_order_id: UUID,
    data: ChangeOrderDecision,
):
    """Agree a change order, moving the study's value in the same transaction.

    The legacy code updated the study's value in a `write()` override that could
    succeed while the rest of the request failed, leaving a study carrying a
    value no change order accounted for.
    """
    return change_orders_service.approve(
        db,
        change_order_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )


@router.post(
    "/change-orders/{change_order_id}/cancel",
    response_model=ChangeOrderResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def cancel_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    change_order_id: UUID,
    data: ChangeOrderDecision,
):
    """Withdraw a change order, taking its value back out if it was approved.

    Kept rather than deleted: "agreed and then undone" and "never existed" are
    different facts, and only one of them explains a value that moved twice.
    """
    return change_orders_service.cancel(
        db,
        change_order_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )


@router.delete(
    "/change-orders/{change_order_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_costing)],
)
def delete_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    change_order_id: UUID,
    reason: str = Query(min_length=1, description="Why this draft is going."),
):
    change_orders_service.delete_change_order(
        db,
        change_order_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


# ── Invoice schedule templates (config) ───────────────────────────────────────


@router.get(
    "/invoice-schedule-templates",
    response_model=list[InvoiceScheduleTemplateResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_invoice_schedule_templates(
    db: DbSession,
    company_id: CurrentCompany,
    study_type_id: UUID | None = Query(
        default=None, description="Only stages that bill this study type."
    ),
    include_inactive: bool = False,
):
    templates = invoice_schedule_service.list_templates(
        db,
        company_id=company_id,
        study_type_id=study_type_id,
        include_inactive=include_inactive,
    )
    return [_template_response(t) for t in templates]


def _template_response(template) -> InvoiceScheduleTemplateResponse:
    """Flatten the link rows into the list of ids the API promises."""
    payload = InvoiceScheduleTemplateResponse.model_validate(template)
    payload.study_type_ids = [link.study_type_id for link in template.study_types]
    return payload


@router.get(
    "/invoice-schedule-templates/ladder-check",
    response_model=StatusLadderCheck,
    dependencies=[Depends(require_sr_view_financials)],
)
def invoice_schedule_ladder_check(
    db: DbSession,
    company_id: CurrentCompany,
    study_type_id: UUID | None = None,
):
    """Whether the billing stages add up to 100% (spec 9.10).

    Surfaced from the config screen, not only from the data-quality report: the
    person editing a percentage is the one who needs to know the schedule no
    longer bills the whole study.
    """
    return invoice_schedule_service.ladder_check(
        db, company_id=company_id, study_type_id=study_type_id
    )


@router.post(
    "/invoice-schedule-templates",
    response_model=InvoiceScheduleTemplateResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_invoice_schedule_template(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: InvoiceScheduleTemplateCreate,
):
    return _template_response(
        invoice_schedule_service.create_template(
            db, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.patch(
    "/invoice-schedule-templates/{template_id}",
    response_model=InvoiceScheduleTemplateResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_invoice_schedule_template(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    template_id: UUID,
    data: InvoiceScheduleTemplateUpdate,
):
    return _template_response(
        invoice_schedule_service.update_template(
            db, template_id, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.delete(
    "/invoice-schedule-templates/{template_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_invoice_schedule_template(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    template_id: UUID,
):
    """Delete a stage, or refuse if studies were billed from it.

    A container has to keep saying which stage it billed, years after somebody
    tidied the configuration.
    """
    invoice_schedule_service.delete_template(
        db, template_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Invoice schedule containers ───────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/invoice-schedule",
    response_model=list[InvoiceScheduleContainerResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_invoice_schedule(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    return invoice_schedule_service.list_containers(
        db, company_id=company_id, study_id=study_id
    )


@router.post(
    "/studies/{study_id}/invoice-schedule/generate",
    response_model=list[InvoiceScheduleContainerResponse],
    dependencies=[Depends(require_sr_manage_invoice_schedule)],
)
def generate_invoice_schedule(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: InvoiceScheduleGenerateRequest,
):
    """Instantiate the billing stages for a study, or for one change order.

    Idempotent, like milestone generation: stages the study already has a
    container for are left alone, so re-running after a new stage is configured
    tops the schedule up rather than duplicating it.
    """
    return invoice_schedule_service.generate_for_study(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        change_order_id=data.change_order_id,
    )


@router.patch(
    "/invoice-schedule/{container_id}",
    response_model=InvoiceScheduleContainerResponse,
    dependencies=[Depends(require_sr_manage_invoice_schedule)],
)
def update_invoice_schedule_container(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    container_id: UUID,
    data: InvoiceScheduleContainerUpdate,
):
    return invoice_schedule_service.update_container(
        db, container_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.delete(
    "/invoice-schedule/{container_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_invoice_schedule)],
)
def delete_invoice_schedule_container(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    container_id: UUID,
    reason: str = Query(min_length=1, description="Why this container is going."),
):
    invoice_schedule_service.delete_container(
        db,
        container_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


# ── Invoicing (spec 5.4) ──────────────────────────────────────────────────────


@router.get(
    "/invoice-queue",
    response_model=list[WorkQueueItem],
    dependencies=[Depends(require_sr_manage_invoice_schedule)],
)
def invoice_work_queue(db: DbSession, company_id: CurrentCompany):
    """Everything waiting to be invoiced, across every study.

    `needs_invoicing` is derived from the study's status and whether an invoice
    already exists. The legacy equivalent matched on `price_subtotal` and parsed
    invoice label text with BeautifulSoup, so renaming a stage mis-billed the
    study.
    """
    return invoicing_service.work_queue(db, company_id=company_id)


@router.post(
    "/studies/{study_id}/invoices",
    response_model=InvoiceGenerateResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_invoice_schedule)],
)
def generate_invoice(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: InvoiceGenerateRequest,
):
    """Raise one customer invoice covering this study's billable containers.

    One transaction: the invoice, the links back, the captured dates and the
    audit entries all land or none do. The legacy version committed between each
    step, so an interrupted run left invoices nothing pointed at and containers
    still queued for work already billed.
    """
    billed = invoicing_service.billable_containers(
        db,
        study_id,
        company_id=company_id,
        container_ids=list(data.container_ids or []),
    )
    billed_ids = [c.id for c in billed]

    invoice = invoicing_service.generate_invoice_for_study(
        db, study_id, data, company_id=company_id, actor_id=current_user.user_id
    )
    return InvoiceGenerateResponse(
        invoice_id=invoice.id,
        invoice_number=invoice.number,
        invoice_status=invoice.status.value,
        amount_total=accounting_bridge.to_module_money(invoice.amount_total),
        container_ids=billed_ids,
    )


# ── Revenue (spec 5.3) ────────────────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/revenue",
    response_model=RevenueResponse,
    dependencies=[Depends(require_sr_view_financials)],
)
def get_study_revenue(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    as_of: date | None = Query(
        default=None,
        description="Defaults to today. Report runs must pass this explicitly.",
    ),
):
    """Recognised, invoiced and the variance between them.

    Recomputed on every call from current milestone dates and current posted
    invoices. Nothing here is cached, and no column exists to cache it in --
    that is spec 5.3's third defect, fixed structurally rather than by
    remembering to invalidate.
    """
    when = as_of or date.today()
    result = financials_service.get_study_revenue(
        db, study_id, company_id=company_id, as_of=when
    )
    study = studies_service.get_study(db, study_id, company_id=company_id)
    return RevenueResponse(
        study_id=study_id,
        as_of=when,
        currency=study.financials.currency if study.financials else "USD",
        study_value=result.study_value,
        percent_complete=result.percent_complete,
        revenue_recognized=result.revenue_recognized,
        revenue_invoiced=result.revenue_invoiced,
        revenue_variance=result.revenue_variance,
        wip=result.wip,
        deferred=result.deferred,
        # Spec 9.3: the inferred "deferred" figure is now cross-checked against
        # real advances rather than standing alone. The legacy system could only
        # ever see the inference, and called it deferred revenue.
        unapplied_advance_balance=advances_service.unapplied_balance(
            db, study_id, company_id=company_id
        ),
    )


@router.get(
    "/studies/{study_id}/invoices",
    response_model=list[StudyInvoiceItem],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_study_invoices(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """Every accounting document attributable to this study — draft included,
    unlike the revenue figures above, which must not count one yet."""
    return accounting_bridge.list_study_invoices(db, study_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/resync-base-value",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def resync_base_value(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: ResyncBaseValueRequest,
):
    """Re-read this study's value from its quotation.

    Explicit and audited rather than a live join: the value a study recognises
    against is what the sponsor agreed when the work was won, and silently
    tracking the sale order would restate revenue for periods already reported.
    """
    study = financials_service.resync_base_value(
        db,
        study_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )
    # The caller holds `manage_costing`, but the response shape is gated on
    # `view_financials` independently -- the two verbs are granted separately.
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


# ── Costing assumptions ───────────────────────────────────────────────────────


@router.get(
    "/assumptions",
    response_model=list[AssumptionResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_assumptions(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID | None = None,
    study_type_id: UUID | None = None,
    defaults_only: bool = False,
):
    return assumptions_service.list_assumptions(
        db,
        company_id=company_id,
        study_id=study_id,
        study_type_id=study_type_id,
        defaults_only=defaults_only,
    )


@router.post(
    "/assumptions",
    response_model=AssumptionResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_costing)],
)
def create_assumption(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: AssumptionCreate,
):
    return assumptions_service.create_assumption(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/studies/{study_id}/assumptions/copy-defaults",
    response_model=list[AssumptionResponse],
    dependencies=[Depends(require_sr_manage_costing)],
)
def copy_default_assumptions(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
):
    """Give a study its type's default assumptions, as copies.

    Copies, not references: editing a default later must not restate what a
    sponsor already agreed to.
    """
    return assumptions_service.copy_defaults_to_study(
        db, study_id, company_id=company_id, actor_id=current_user.user_id
    )


@router.patch(
    "/assumptions/{assumption_id}",
    response_model=AssumptionResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def update_assumption(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    assumption_id: UUID,
    data: AssumptionUpdate,
):
    return assumptions_service.update_assumption(
        db, assumption_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.delete(
    "/assumptions/{assumption_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_costing)],
)
def delete_assumption(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    assumption_id: UUID,
):
    assumptions_service.delete_assumption(
        db, assumption_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Customer advances (spec 9.3) ──────────────────────────────────────────────


@router.get(
    "/advances",
    response_model=list[AdvanceResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_advances(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID | None = None,
    partner_id: UUID | None = None,
    status: AdvanceStatus | None = None,
    open_only: bool = Query(
        default=False, description="Only advances with something left to apply."
    ),
):
    """Money held against studies, across the tenant or for one.

    Behind `view_financials`: an advance is a liability with a partner's name on
    it, and spec 8 restricts the accounting fields to the roles that own them.
    """
    return advances_service.list_advances(
        db,
        company_id=company_id,
        study_id=study_id,
        partner_id=partner_id,
        status=status,
        open_only=open_only,
    )


@router.get(
    "/advances/{advance_id}",
    response_model=AdvanceResponse,
    dependencies=[Depends(require_sr_view_financials)],
)
def get_advance(db: DbSession, company_id: CurrentCompany, advance_id: UUID):
    return advances_service.get_advance(db, advance_id, company_id=company_id)


@router.post(
    "/advances",
    response_model=AdvanceResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_costing)],
)
def record_advance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: AdvanceCreate,
):
    """Record money received before any invoice exists, and post the receipt.

    DR bank, CR customer deposits — in one transaction with the row. An advance
    with no posting behind it would be a liability nobody owed; a posting with
    no row would be money nothing could apply.
    """
    return advances_service.record_advance(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.patch(
    "/advances/{advance_id}",
    response_model=AdvanceResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def update_advance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    advance_id: UUID,
    data: AdvanceUpdate,
):
    """Correct the paperwork. The amount and the accounts are what the postings
    were made against, so correcting those means a reversing entry instead."""
    return advances_service.update_advance(
        db, advance_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/advances/{advance_id}/apply",
    response_model=AdvanceResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def apply_advance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    advance_id: UUID,
    data: AdvanceApplicationRequest,
):
    """Use part or all of an advance: against an invoice, or straight to revenue.

    The two are mutually exclusive, in the request schema and again as a
    database CHECK, because they credit different accounts — getting it wrong
    misstates income rather than merely mislabelling a row. Applying more than
    remains is a 409 that says how much is actually left.
    """
    return advances_service.apply_advance(
        db, advance_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/advances/{advance_id}/close",
    response_model=AdvanceResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def close_advance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    advance_id: UUID,
    data: AdvanceCloseRequest,
):
    """Retire an advance whose remainder will never be applied.

    Posts nothing: refunding the money or writing it off is an accounting
    decision with its own entry. This stops the remainder showing as available,
    and records who decided that and why.
    """
    return advances_service.close_advance(
        db,
        advance_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )


# ── WIP / deferred-revenue posting (spec 7) ─────────────────────────────────


@router.get(
    "/wip/settings",
    response_model=WipSettingsResponse,
    dependencies=[Depends(require_sr_view_financials)],
)
def get_wip_settings(db: DbSession, company_id: CurrentCompany):
    return wip_posting_service.get_or_create_settings(db, company_id)


@router.put(
    "/wip/settings",
    response_model=WipSettingsResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def put_wip_settings(
    db: DbSession, company_id: CurrentCompany, data: WipSettingsUpdate
):
    return wip_posting_service.update_settings(db, data, company_id=company_id)


@router.get(
    "/studies/{study_id}/wip-entries",
    response_model=list[StudyWipEntryResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_study_wip_entries(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    return wip_posting_service.list_entries(db, study_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/wip/rebalance",
    response_model=StudyWipEntryResponse | None,
    dependencies=[Depends(require_sr_manage_costing)],
)
def rebalance_study_wip(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: WipRebalanceRequest,
):
    """Post the one entry that brings the ledger to this study's current
    WIP/deferred figures, or do nothing if it already matches. Idempotent —
    calling this twice in a row with nothing changed in between posts once,
    then nothing."""
    return wip_posting_service.rebalance_study(
        db,
        study_id,
        company_id=company_id,
        as_of=data.as_of_date,
        actor_id=current_user.user_id,
    )


@router.post(
    "/wip/rebalance",
    response_model=list[WipRebalanceResult],
    dependencies=[Depends(require_sr_manage_costing)],
)
def rebalance_all_wip(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: WipRebalanceRequest,
):
    """Rebalance every active study. Each study posts (or skips) in its own
    transaction, so one study's error does not lose the rest of the run."""
    return wip_posting_service.rebalance_all(
        db,
        company_id=company_id,
        as_of=data.as_of_date,
        actor_id=current_user.user_id,
    )


# ── Report runs (spec 7, 9.6) ─────────────────────────────────────────────────


def _run_response(run) -> ReportRunResponse:
    """The run, plus whether there is a file behind it.

    The storage key is deliberately not exposed: it is an internal address, and
    a caller that had it would be tempted to fetch around the permission check.
    """
    payload = ReportRunResponse.model_validate(run)
    payload.has_artifact = bool(run.output_key)
    return payload


@router.get(
    "/reports/runs",
    response_model=list[ReportRunResponse],
    dependencies=[Depends(require_sr_run_reports)],
)
def list_report_runs(
    db: DbSession,
    company_id: CurrentCompany,
    report_type: ReportType | None = None,
    status: ReportStatus | None = None,
    limit: int = Query(default=50, le=200),
):
    """Recent runs, newest first.

    A failed run is listed like any other, with its error. The legacy reports
    ran inside the request, so a failure left nothing at all -- which is how the
    Master Study Schedule stayed broken for months without anyone raising it.
    """
    runs = report_runs_service.list_runs(
        db,
        company_id=company_id,
        report_type=report_type,
        status=status,
        limit=limit,
    )
    return [_run_response(r) for r in runs]


@router.get(
    "/reports/runs/{run_id}",
    response_model=ReportRunResponse,
    dependencies=[Depends(require_sr_run_reports)],
)
def get_report_run(db: DbSession, company_id: CurrentCompany, run_id: UUID):
    return _run_response(report_runs_service.get_run(db, run_id, company_id=company_id))


@router.post(
    "/reports/runs",
    response_model=ReportRunResponse,
    status_code=201,
    dependencies=[Depends(require_sr_run_reports)],
)
def queue_report_run(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ReportRunCreate,
):
    """Queue a report, or run it inline with `run_now`.

    `params.as_of_date` is required. Defaulting it to today would let the same
    report disagree with itself when run twice across a period end, which is the
    whole of spec 9.6's concern -- so it is refused rather than guessed.
    """
    run = report_runs_service.queue_run(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )

    if data.run_now:
        return _run_response(
            report_runs_service.execute(db, run.id, company_id=company_id)
        )

    # Dispatched after the row is committed, so the worker cannot pick up an id
    # that is not yet visible to it.
    from .tasks import run_report

    run_report.delay(str(run.id), str(company_id))
    return _run_response(run)


@router.post(
    "/reports/runs/{run_id}/execute",
    response_model=ReportRunResponse,
    dependencies=[Depends(require_sr_manage_report_runs)],
)
def execute_report_run(db: DbSession, company_id: CurrentCompany, run_id: UUID):
    """Run a pending or failed run here and now.

    Held behind `manage_report_runs` rather than `run_reports`: re-running a
    failure is an administrative act, and doing it inline holds a request open
    for as long as the report takes.
    """
    return _run_response(report_runs_service.execute(db, run_id, company_id=company_id))


@router.get(
    "/reports/runs/{run_id}/download",
    dependencies=[Depends(require_sr_run_reports)],
)
def download_report_artifact(db: DbSession, company_id: CurrentCompany, run_id: UUID):
    """Stream the stored artifact.

    Behind the same verb as running reports and scoped to the tenant like every
    other read -- a filed report is a financial document, not a public file.
    """
    run, stream = report_runs_service.open_artifact(db, run_id, company_id=company_id)
    return StreamingResponse(
        stream,
        media_type=report_runs_service.MIME_TYPES[run.output_format],
        headers={
            "Content-Disposition": f'attachment; filename="{run.output_filename}"'
        },
    )


@router.get(
    "/reports/runs/{run_id}/snapshots",
    response_model=list[RecognitionSnapshotResponse],
    dependencies=[Depends(require_sr_view_financials)],
)
def list_run_snapshots(db: DbSession, company_id: CurrentCompany, run_id: UUID):
    """The revenue figures this run froze (spec 9.2).

    Read-only, and there is no write endpoint anywhere: a snapshot is written
    once by the run that produced it and never updated, so that "what did the
    March report say" has an answer that survives the studies moving on.
    """
    run = report_runs_service.get_run(db, run_id, company_id=company_id)
    return (
        db.query(RecognitionSnapshot)
        .filter(
            RecognitionSnapshot.report_run_id == run.id,
            RecognitionSnapshot.company_id == company_id,
        )
        .order_by(RecognitionSnapshot.study_number)
        .all()
    )


@router.delete(
    "/reports/runs/{run_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_report_runs)],
)
def delete_report_run(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    run_id: UUID,
):
    """Delete a run and the snapshots it filed.

    Held behind `manage_report_runs`: the delta reports read filed snapshots, so
    dropping a run silently changes what the next comparison says.
    """
    report_runs_service.delete_run(
        db, run_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Saved views (spec 6) ──────────────────────────────────────────────────────


@router.get(
    "/saved-views",
    response_model=list[SavedViewResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_saved_views(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    screen_key: str | None = None,
):
    """This user's views, plus anything shared with the tenant."""
    query = db.query(SavedView).filter(SavedView.company_id == company_id)
    if screen_key:
        query = query.filter(SavedView.screen_key == screen_key)
    query = query.filter(
        (SavedView.user_id == current_user.user_id) | (SavedView.is_shared.is_(True))
    )
    return query.order_by(SavedView.screen_key, SavedView.name).all()


@router.post(
    "/saved-views",
    response_model=SavedViewResponse,
    status_code=201,
    dependencies=[Depends(require_sr_read)],
)
def create_saved_view(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SavedViewCreate,
):
    """Save a set of filters.

    Guarded by `read` on purpose: a saved view is a personal convenience over
    data the caller can already see, and requiring a write verb for it would
    mean a read-only reviewer could not keep their own filters.
    """
    view = SavedView(
        company_id=company_id, user_id=current_user.user_id, **data.model_dump()
    )
    db.add(view)
    safe_commit(db)
    db.refresh(view)
    return view


@router.patch(
    "/saved-views/{view_id}",
    response_model=SavedViewResponse,
    dependencies=[Depends(require_sr_read)],
)
def update_saved_view(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    view_id: UUID,
    data: SavedViewUpdate,
):
    view = _own_saved_view(db, view_id, company_id, current_user.user_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(view, field, value)
    safe_commit(db)
    db.refresh(view)
    return view


@router.delete(
    "/saved-views/{view_id}",
    status_code=204,
    dependencies=[Depends(require_sr_read)],
)
def delete_saved_view(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    view_id: UUID,
):
    view = _own_saved_view(db, view_id, company_id, current_user.user_id)
    db.delete(view)
    safe_commit(db)


def _own_saved_view(db, view_id: UUID, company_id: UUID, user_id: UUID) -> SavedView:
    """A view the caller may change -- which is only their own.

    A shared view is readable by the tenant but stays its author's to edit;
    otherwise one person's tidy-up silently rewrites everybody's filters.
    """
    view = (
        db.query(SavedView)
        .filter(SavedView.id == view_id, SavedView.company_id == company_id)
        .first()
    )
    if view is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": "Saved view not found"},
        )
    if view.user_id != user_id:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "saved_view.not_yours",
                "message": (
                    "A shared view stays its author's to edit. Copy it instead."
                ),
            },
        )
    return view


# ── PPS programmes (config) ───────────────────────────────────────────────────


def _program_response(program) -> PpsProgramResponse:
    return PpsProgramResponse.model_validate(program)


@router.get(
    "/pps-programs",
    response_model=list[PpsProgramResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_pps_programs(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = False
):
    return [
        _program_response(p)
        for p in pps_service.list_programs(
            db, company_id=company_id, include_inactive=include_inactive
        )
    ]


@router.post(
    "/pps-programs",
    response_model=PpsProgramResponse,
    status_code=201,
    dependencies=[Depends(require_sr_configure)],
)
def create_pps_program(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: PpsProgramCreate,
):
    """Define a programme and what it costs per animal, per species.

    The per-species time is the point: the legacy model carried the field and
    computed nothing from it, so a study's staffing cost was an estimate on a
    whiteboard.
    """
    return _program_response(
        pps_service.create_program(
            db, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.patch(
    "/pps-programs/{program_id}",
    response_model=PpsProgramResponse,
    dependencies=[Depends(require_sr_configure)],
)
def update_pps_program(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    program_id: UUID,
    data: PpsProgramUpdate,
):
    return _program_response(
        pps_service.update_program(
            db, program_id, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.delete(
    "/pps-programs/{program_id}",
    status_code=204,
    dependencies=[Depends(require_sr_configure)],
)
def delete_pps_program(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    program_id: UUID,
):
    """Delete a programme, or refuse if studies are scheduled against it."""
    pps_service.delete_program(
        db, program_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── PPS lines (per study) ─────────────────────────────────────────────────────


def _line_response(line) -> PpsLineResponse:
    """Flatten the link rows. A caller wants the numbers, not the join.

    Built field by field rather than with `model_validate`: the response's
    `frequencies` is a list of integers while the ORM attribute of the same name
    is a list of `PpsLineFrequency` rows, and `from_attributes` would try to
    coerce one into the other before this function could intervene.
    """
    return PpsLineResponse(
        id=line.id,
        study_id=line.study_id,
        program_id=line.program_id,
        frequency_mode=line.frequency_mode,
        sequence=line.sequence,
        notes=line.notes,
        version=line.version,
        frequencies=sorted(f.value for f in line.frequencies),
        time_slot_ids=[s.time_slot_id for s in line.time_slots],
        animal_group_ids=[g.animal_group_id for g in line.animal_groups],
    )


@router.get(
    "/studies/{study_id}/pps",
    response_model=list[PpsLineResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_pps_lines(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    return [
        _line_response(line)
        for line in pps_service.list_lines(db, study_id, company_id=company_id)
    ]


@router.post(
    "/studies/{study_id}/pps",
    response_model=PpsLineResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_operations)],
)
def create_pps_line(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    data: PpsLineCreate,
):
    """Schedule a programme against a study.

    The frequency values are validated against the mode — a weekly line cannot
    carry day 9, and a daily line takes exactly one number. The legacy model
    left both to a help string.
    """
    return _line_response(
        pps_service.create_line(
            db, study_id, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.patch(
    "/pps/{line_id}",
    response_model=PpsLineResponse,
    dependencies=[Depends(require_sr_manage_operations)],
)
def update_pps_line(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    line_id: UUID,
    data: PpsLineUpdate,
):
    """Edit a line. Refused once the programme has been confirmed — editing
    underneath a signature would leave somebody attesting to work they never
    saw."""
    return _line_response(
        pps_service.update_line(
            db, line_id, data, company_id=company_id, actor_id=current_user.user_id
        )
    )


@router.delete(
    "/pps/{line_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_operations)],
)
def delete_pps_line(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    line_id: UUID,
):
    pps_service.delete_line(
        db, line_id, company_id=company_id, actor_id=current_user.user_id
    )


@router.get(
    "/studies/{study_id}/pps/workload",
    response_model=PpsWorkload,
    dependencies=[Depends(require_sr_read)],
)
def pps_workload(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    """Technician-minutes per week for this study's in-life programme.

    The reason per-animal times are recorded. Lines pinned to specific study
    days do not repeat weekly and contribute zero; they are counted separately
    rather than folded in with a made-up number.
    """
    return pps_service.workload(db, study_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/pps/confirm/{role}",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_sign)],
)
def confirm_pps(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    study_id: UUID,
    role: str,
    data: PpsConfirmRequest,
):
    """Confirm the programme as Study Coordinator (`sc`) or Director (`sd`).

    Re-authenticates and writes an electronic signature in the same transaction.
    The legacy equivalent was `write({'is_pps_sc_confirmed': True})` — a boolean
    recording that somebody agreed, without recording who or when.
    """
    study = pps_service.confirm(
        db,
        study_id,
        role,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
        request=request,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


@router.post(
    "/studies/{study_id}/pps/confirm/{role}/withdraw",
    response_model=StudyResponse,
    dependencies=[Depends(require_sr_manage_operations)],
)
def withdraw_pps_confirmation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    role: str,
    data: PpsWithdrawRequest,
):
    """Clear a confirmation so the programme can be changed.

    Explicit and reasoned rather than something an edit does silently. The
    signature stays on file; the audit trail explains why what was attested to
    is being reopened.
    """
    study = pps_service.withdraw_confirmation(
        db,
        study_id,
        role,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
    )
    verbs = held_verbs(db, current_user.user_id)
    return _serialise_study(
        study,
        include_financials="view_financials" in verbs,
        db=db,
        company_id=company_id,
    )


# ── Study attachments (spec 4.5) ──────────────────────────────────────────────


@router.get(
    "/studies/{study_id}/attachments",
    response_model=list[AttachmentResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_attachments(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    document_type_code: str | None = None,
    include_superseded: bool = Query(
        default=False,
        description="Include replaced versions. Kept for the record, not the file list.",
    ),
):
    return attachments_service.list_attachments(
        db,
        study_id,
        company_id=company_id,
        document_type_code=document_type_code,
        include_superseded=include_superseded,
    )


@router.get(
    "/attachments/{attachment_id}/history",
    response_model=list[AttachmentResponse],
    dependencies=[Depends(require_sr_read)],
)
def attachment_history(db: DbSession, company_id: CurrentCompany, attachment_id: UUID):
    """Every version of one document, newest first.

    "What did the protocol say in March" has to have an answer, which is why an
    upload supersedes rather than overwrites.
    """
    return attachments_service.history(db, attachment_id, company_id=company_id)


@router.post(
    "/studies/{study_id}/attachments",
    response_model=AttachmentResponse,
    status_code=201,
    dependencies=[Depends(require_sr_manage_attachments)],
)
async def upload_attachment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    study_id: UUID,
    document_type_code: str = Form(..., min_length=1, max_length=64),
    name: str | None = Form(default=None),
    reason: str | None = Form(default=None),
    file: UploadFile = File(...),
):
    """Store a document, superseding the current version of its type.

    The previous version keeps its bytes and its row; it simply stops being
    current. A partial unique index makes "which one is the current protocol" a
    question with exactly one answer.
    """
    return attachments_service.upload(
        db,
        study_id,
        file,
        company_id=company_id,
        actor_id=current_user.user_id,
        name=name,
        document_type_code=document_type_code,
        reason=reason,
    )


@router.get(
    "/attachments/{attachment_id}/download",
    dependencies=[Depends(require_sr_read)],
)
def download_attachment(db: DbSession, company_id: CurrentCompany, attachment_id: UUID):
    """Stream a document. Superseded versions download too — being able to read
    what the protocol used to say is the reason they are kept."""
    attachment, stream = attachments_service.open_attachment(
        db, attachment_id, company_id=company_id
    )
    return StreamingResponse(
        stream,
        media_type=attachment.mime_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{attachment.name}"'},
    )


@router.patch(
    "/attachments/{attachment_id}",
    response_model=AttachmentResponse,
    dependencies=[Depends(require_sr_manage_attachments)],
)
def update_attachment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    attachment_id: UUID,
    data: AttachmentUpdate,
):
    return attachments_service.update_attachment(
        db, attachment_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/attachments/{attachment_id}/review",
    response_model=AttachmentResponse,
    dependencies=[Depends(require_sr_manage_costing)],
)
def review_attachment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    attachment_id: UUID,
    data: AttachmentReview,
):
    """Record a costing review.

    Behind `manage_costing`, not `manage_attachments`: reviewing a quotation is
    a commercial act, and the person who files documents is rarely the person
    who prices them.
    """
    return attachments_service.review(
        db, attachment_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.delete(
    "/attachments/{attachment_id}",
    status_code=204,
    dependencies=[Depends(require_sr_manage_attachments)],
)
def delete_attachment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    attachment_id: UUID,
    reason: str = Query(min_length=1, description="Why this document is going."),
):
    """Delete a document and its bytes.

    Refused for a version something else supersedes: deleting a middle link
    would break the history that explains the replacement.
    """
    attachments_service.delete_attachment(
        db,
        attachment_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


# ── Bulk operations (spec 9.8) ────────────────────────────────────────────────


@router.get(
    "/bulk-operations",
    response_model=list[BulkOperationResponse],
    dependencies=[Depends(require_sr_bulk_operations)],
)
def list_bulk_operations(
    db: DbSession,
    company_id: CurrentCompany,
    status: BulkOperationStatus | None = None,
    limit: int = Query(default=50, le=200),
):
    """Recent batches, newest first.

    Kept after they are applied: `batch_id` is what turns "what did that bulk
    edit do" into one audit query rather than a guess based on timestamps.
    """
    return bulk_ops_service.list_operations(
        db, company_id=company_id, status=status, limit=limit
    )


@router.get(
    "/bulk-operations/{operation_id}",
    response_model=BulkOperationResponse,
    dependencies=[Depends(require_sr_bulk_operations)],
)
def get_bulk_operation(db: DbSession, company_id: CurrentCompany, operation_id: UUID):
    return bulk_ops_service.get_operation(db, operation_id, company_id=company_id)


@router.post(
    "/bulk-operations/preview",
    response_model=BulkOperationResponse,
    status_code=201,
    dependencies=[Depends(require_sr_bulk_operations)],
)
def preview_bulk_operation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: BulkPreviewRequest,
):
    """Work out what a batch would do. Nothing is written to the target rows.

    The plan that comes back is what `apply` replays — not a re-derived one —
    so what lands is what was shown.
    """
    return bulk_ops_service.preview(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/bulk-operations/{operation_id}/apply",
    response_model=BulkOperationResponse,
    dependencies=[Depends(require_sr_bulk_operations)],
)
def apply_bulk_operation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    operation_id: UUID,
):
    """Replay a preview's plan, in one transaction.

    Either every row changes or none does — a half-applied bulk edit is worse
    than a refused one, because nobody can tell which half. A preview older than
    thirty minutes is refused rather than applied against a world that moved.
    """
    return bulk_ops_service.apply(
        db, operation_id, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/bulk-operations/{operation_id}/cancel",
    response_model=BulkOperationResponse,
    dependencies=[Depends(require_sr_bulk_operations)],
)
def cancel_bulk_operation(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    operation_id: UUID,
):
    """Discard a preview. Nothing was written, so nothing is undone."""
    return bulk_ops_service.cancel(
        db, operation_id, company_id=company_id, actor_id=current_user.user_id
    )


# ── Notifications (spec 5.6) ──────────────────────────────────────────────────


@router.get(
    "/notifications/subscriptions",
    response_model=list[SubscriptionResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_my_subscriptions(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    """What this user has chosen to hear about.

    Behind `read`: choosing which emails to receive is a personal setting, not
    a privileged act.
    """
    return notifications_service.list_subscriptions(
        db, company_id=company_id, user_id=current_user.user_id
    )


@router.put(
    "/notifications/subscriptions",
    response_model=SubscriptionResponse,
    dependencies=[Depends(require_sr_read)],
)
def set_my_subscription(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SubscriptionRequest,
):
    """Turn one kind of message on or off, globally or for one study.

    Upserted, not created: subscribing twice is the same intent, and a 409 would
    be a worse answer than the state the caller asked for.
    """
    return notifications_service.set_subscription(
        db,
        company_id=company_id,
        user_id=current_user.user_id,
        notification_type=data.notification_type,
        study_id=data.study_id,
        is_active=data.is_active,
    )


@router.get(
    "/notifications/deliveries",
    response_model=list[DeliveryResponse],
    dependencies=[Depends(require_sr_read)],
)
def list_deliveries(
    db: DbSession,
    company_id: CurrentCompany,
    state: DeliveryState | None = None,
    study_id: UUID | None = None,
    limit: int = Query(default=100, le=500),
):
    """The delivery log: who was told what, when, and whether it worked.

    The legacy cron fired and forgot, so a transient mail failure looked
    identical to a message nobody was owed.
    """
    return notifications_service.list_deliveries(
        db, company_id=company_id, state=state, study_id=study_id, limit=limit
    )


@router.post(
    "/notifications/sweep",
    response_model=SweepResult,
    dependencies=[Depends(require_sr_manage_report_runs)],
)
def sweep_notifications(db: DbSession, company_id: CurrentCompany, data: SweepRequest):
    """Queue notices for milestones coming due or overdue.

    Normally a nightly task; exposed so it can be run for a specific date. The
    sweep is idempotent — a delivery names the person and the occasion, so
    running it twice queues nothing the second time.
    """
    return notifications_service.sweep_milestones(
        db, company_id=company_id, as_of=data.as_of or date.today()
    )


# ── Data quality (spec 9.10) ──────────────────────────────────────────────────


@router.get(
    "/data-quality",
    response_model=list[DataQualityCheck],
    dependencies=[Depends(require_sr_read)],
)
def data_quality(db: DbSession, company_id: CurrentCompany):
    """Five questions whose answer should always be "none".

    Errors first. Most of the defects this module was rewritten to fix were
    invisible until a number came out wrong; these are the cheap ways to notice
    beforehand.
    """
    return [
        DataQualityCheck(
            code=result.code,
            title=result.title,
            severity=result.severity,
            explanation=result.explanation,
            count=result.count,
            rows=result.rows,
        )
        for result in data_quality_service.run_all(db, company_id=company_id)
    ]
