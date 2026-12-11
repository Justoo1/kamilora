"""Veterinary Care API, mounted at /api/v1/veterinary."""

from __future__ import annotations

import asyncio
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .dependencies import (
    require_vet_configure,
    require_vet_create,
    require_vet_delete,
    require_vet_read,
    require_vet_record,
    require_vet_reports,
    require_vet_treat,
    require_vet_update,
    user_permissions,
)
from .models import CasePriority, DoseStatus, ObservationStatus, Severity
from .schemas import (
    AnimalHistory,
    AnimalOption,
    AnimalSummary,
    BoardDose,
    BulkAssign,
    BulkIds,
    BulkResult,
    CareTypeCreate,
    CareTypeResponse,
    CareTypeUpdate,
    CaseCreate,
    CaseListItem,
    CaseResponse,
    CaseTransition,
    CaseUpdate,
    ClinicalSignBase,
    ClinicalSignResponse,
    ClinicalSignUpdate,
    DashboardResponse,
    DoseRecord,
    DoseResponse,
    EndpointScoreCreate,
    EndpointScoreResponse,
    EndpointWatchRow,
    ExamNoteCreate,
    ExamNoteResponse,
    ExamNoteUpdate,
    MedicineOption,
    NamedRef,
    NoteSignRequest,
    ObservationCreate,
    ObservationDismiss,
    ObservationEscalate,
    ObservationResponse,
    PrnDose,
    ReportSummary,
    RoundBulkNormal,
    RoundCheckRecord,
    RoundResponse,
    RoundRoomCreate,
    RoundRoomResponse,
    RoundRoomUpdate,
    SettingsResponse,
    SettingsUpdate,
    TreatmentDiscontinue,
    TreatmentPlanCreate,
    TreatmentPlanResponse,
    TreatmentPlanUpdate,
)
from .services import animals as animal_services
from .services import cases as case_services
from .services import clinical as clinical_services
from .services import config as config_services
from .services import records as record_services
from .services import reports as report_services
from .services import rounds as round_services
from .services import treatments as treatment_services
from .services import welfare as welfare_services
from .services.cases import Actor

router = APIRouter()


def _actor(db: DbSession, user: CurrentUser) -> Actor:
    return Actor(user.user_id, user_permissions(db, user.user_id))


# ── Me ───────────────────────────────────────────────────────────────────


@router.get(
    "/me/permissions",
    response_model=list[str],
    dependencies=[Depends(require_vet_read)],
)
def my_permissions(db: DbSession, user: CurrentUser) -> list[str]:
    return sorted(user_permissions(db, user.user_id))


# ── Options ──────────────────────────────────────────────────────────────


@router.get(
    "/animals/options",
    response_model=list[AnimalOption],
    dependencies=[Depends(require_vet_read)],
)
def animal_options(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    room_id: UUID | None = None,
    location_id: UUID | None = None,
    ids: list[UUID] = Query(default=[]),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[AnimalOption]:
    return animal_services.animal_options(
        db,
        company_id=company_id,
        q=q,
        room_id=room_id,
        location_id=location_id,
        ids=ids or None,
        limit=limit,
    )


@router.get(
    "/locations/options",
    response_model=list[NamedRef],
    dependencies=[Depends(require_vet_read)],
)
def location_options(
    db: DbSession, company_id: CurrentCompany, q: str | None = None
) -> list[NamedRef]:
    return animal_services.location_options(db, company_id=company_id, q=q)


@router.get(
    "/rooms/options",
    response_model=list[NamedRef],
    dependencies=[Depends(require_vet_read)],
)
def room_options(db: DbSession, company_id: CurrentCompany) -> list[NamedRef]:
    return config_services.room_options(db, company_id=company_id)


@router.get(
    "/vets/options",
    response_model=list[NamedRef],
    dependencies=[Depends(require_vet_read)],
)
def vet_options(db: DbSession, company_id: CurrentCompany) -> list[NamedRef]:
    return config_services.vet_options(db, company_id=company_id)


@router.get(
    "/medicines/options",
    response_model=list[MedicineOption],
    dependencies=[Depends(require_vet_read)],
)
def medicine_options(
    db: DbSession, company_id: CurrentCompany, q: str | None = None
) -> list[MedicineOption]:
    return config_services.medicine_options(db, company_id=company_id, q=q)


@router.get(
    "/studies/options",
    response_model=list[NamedRef],
    dependencies=[Depends(require_vet_read)],
)
def study_options(
    db: DbSession, company_id: CurrentCompany, q: str | None = None
) -> list[NamedRef]:
    return config_services.study_options(db, company_id=company_id, q=q)


# ── Animals ──────────────────────────────────────────────────────────────


@router.get(
    "/animals/{animal_id}/summary",
    response_model=AnimalSummary,
    dependencies=[Depends(require_vet_read)],
)
def animal_summary(
    db: DbSession, company_id: CurrentCompany, animal_id: UUID
) -> AnimalSummary:
    return animal_services.summary(db, animal_id, company_id=company_id)


@router.get(
    "/animals/{animal_id}/history",
    response_model=AnimalHistory,
    dependencies=[Depends(require_vet_read)],
)
def animal_history(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, animal_id: UUID
) -> AnimalHistory:
    return report_services.history(
        db, animal_id, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/animals/{animal_id}/history/pdf", dependencies=[Depends(require_vet_read)]
)
async def animal_history_pdf(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, animal_id: UUID
) -> Response:
    ctx = report_services.history_pdf_context(
        db, animal_id, company_id=company_id, actor=_actor(db, user)
    )
    pdf = await asyncio.to_thread(render_pdf, "veterinary/clinical_history.html", ctx)
    return pdf_response(pdf, f"clinical-history-{ctx['animal'].name}.pdf")


@router.get(
    "/animals/{animal_id}/endpoint-scores",
    response_model=list[EndpointScoreResponse],
    dependencies=[Depends(require_vet_read)],
)
def animal_endpoint_scores(
    db: DbSession, company_id: CurrentCompany, animal_id: UUID
) -> list[EndpointScoreResponse]:
    return welfare_services.list_scores(db, animal_id, company_id=company_id)


# ── An animal's colony records ───────────────────────────────────────────
# Test Management's records, entered here (services/records.py). `kind` is
# the path segment Test Management uses for the same records. The bodies are
# that module's own schemas, checked in the service, so one pair of routes
# serves all fourteen kinds.


@router.get(
    "/animals/{animal_id}/record-types",
    dependencies=[Depends(require_vet_read)],
)
def animal_record_types(
    db: DbSession, company_id: CurrentCompany, animal_id: UUID
) -> list[str]:
    """The record types offered for this animal: Test Management's answer,
    under this module's read right."""
    return record_services.record_types(db, animal_id, company_id=company_id)


@router.get(
    "/animals/{animal_id}/records/{kind}",
    dependencies=[Depends(require_vet_read)],
)
def list_animal_records(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    animal_id: UUID,
    kind: str,
) -> list[dict]:
    return record_services.list_records(
        db, animal_id, kind, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/animals/{animal_id}/records/{kind}",
    status_code=201,
    dependencies=[Depends(require_vet_record)],
)
def create_animal_record(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    animal_id: UUID,
    kind: str,
    body: dict = Body(...),
    case_id: UUID | None = Query(
        default=None, description="The case the record is entered from"
    ),
) -> dict:
    return record_services.create_record(
        db,
        animal_id,
        kind,
        body,
        company_id=company_id,
        actor=_actor(db, user),
        case_id=case_id,
    )


@router.patch(
    "/animals/{animal_id}/records/{kind}/{record_id}",
    dependencies=[Depends(require_vet_record)],
)
def update_animal_record(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    animal_id: UUID,
    kind: str,
    record_id: UUID,
    body: dict = Body(...),
) -> dict:
    return record_services.update_record(
        db,
        animal_id,
        kind,
        record_id,
        body,
        company_id=company_id,
        actor=_actor(db, user),
    )


@router.delete(
    "/animals/{animal_id}/records/{kind}/{record_id}",
    status_code=204,
    # Every record is part of the colony's history: Manager only, as deleting
    # one is Super User only in Test Management.
    dependencies=[Depends(require_vet_delete)],
)
def delete_animal_record(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    animal_id: UUID,
    kind: str,
    record_id: UUID,
) -> None:
    record_services.delete_record(
        db, animal_id, kind, record_id, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/animals/{animal_id}/records/physical-exams/{record_id}/review",
    # Countersigning is a clinical act, and never of your own exam.
    dependencies=[Depends(require_vet_treat)],
)
def review_animal_physical_exam(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    animal_id: UUID,
    record_id: UUID,
) -> dict:
    return record_services.review_physical_exam(
        db, animal_id, record_id, company_id=company_id, actor=_actor(db, user)
    )


# ── Cases ────────────────────────────────────────────────────────────────


@router.get(
    "/cases",
    response_model=Page[CaseListItem],
    dependencies=[Depends(require_vet_read)],
)
def list_cases(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    q: str | None = Query(None, max_length=200),
    state: str | None = None,
    priority: CasePriority | None = None,
    care_type_id: UUID | None = None,
    assigned_to: str | None = None,
    requested_by: str | None = None,
    overdue: bool = False,
    unassigned: bool = False,
    animal_id: UUID | None = None,
    study_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = Query(None),
) -> Page[CaseListItem]:
    query = case_services.list_query(
        db,
        company_id=company_id,
        actor=_actor(db, user),
        q=q,
        state=state,
        priority=priority,
        care_type_id=care_type_id,
        assigned_to=assigned_to,
        requested_by=requested_by,
        overdue=overdue,
        unassigned=unassigned,
        animal_id=animal_id,
        study_id=study_id,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: [case_services.list_item(c) for c in rows]
    )


@router.post(
    "/cases/bulk-delete",
    response_model=BulkResult,
    dependencies=[Depends(require_vet_delete)],
)
def bulk_delete_cases(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: BulkIds
) -> BulkResult:
    return case_services.bulk_delete(
        db, data.ids, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/cases/bulk-assign",
    response_model=BulkResult,
    dependencies=[Depends(require_vet_treat)],
)
def bulk_assign_cases(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: BulkAssign
) -> BulkResult:
    return case_services.bulk_assign(
        db, data.ids, data.assigned_to_id, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/cases/{case_id}",
    response_model=CaseResponse,
    dependencies=[Depends(require_vet_read)],
)
def get_case(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, case_id: UUID
) -> CaseResponse:
    actor = _actor(db, user)
    case = case_services.get_case(db, case_id, company_id=company_id, actor=actor)
    return case_services.response(db, case, actor)


@router.post(
    "/cases",
    response_model=CaseResponse,
    status_code=201,
    dependencies=[Depends(require_vet_create)],
)
def create_case(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: CaseCreate
) -> CaseResponse:
    actor = _actor(db, user)
    case = case_services.create_case(db, data, company_id=company_id, actor=actor)
    return case_services.response(db, case, actor)


@router.patch(
    "/cases/{case_id}",
    response_model=CaseResponse,
    dependencies=[Depends(require_vet_update)],
)
def update_case(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    case_id: UUID,
    data: CaseUpdate,
) -> CaseResponse:
    actor = _actor(db, user)
    case = case_services.update_case(
        db, case_id, data, company_id=company_id, actor=actor
    )
    return case_services.response(db, case, actor)


@router.post(
    "/cases/{case_id}/transition",
    response_model=CaseResponse,
    dependencies=[Depends(require_vet_read)],
)
def transition_case(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    case_id: UUID,
    data: CaseTransition,
) -> CaseResponse:
    # Actor rules (requester / assignee / treat / configure) live in the
    # state machine — a verb alone does not say whose case it is.
    actor = _actor(db, user)
    case = case_services.transition(
        db, case_id, data, company_id=company_id, actor=actor
    )
    return case_services.response(db, case, actor)


@router.post(
    "/cases/{case_id}/take",
    response_model=CaseResponse,
    dependencies=[Depends(require_vet_treat)],
)
def take_case(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, case_id: UUID
) -> CaseResponse:
    actor = _actor(db, user)
    case = case_services.take(db, case_id, company_id=company_id, actor=actor)
    return case_services.response(db, case, actor)


@router.delete(
    "/cases/{case_id}", status_code=204, dependencies=[Depends(require_vet_delete)]
)
def delete_case(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, case_id: UUID
) -> None:
    case_services.delete_case(
        db, case_id, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    dependencies=[Depends(require_vet_read)],
)
def dashboard(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser
) -> DashboardResponse:
    return case_services.dashboard(db, company_id=company_id, actor=_actor(db, user))


# ── Exam notes ───────────────────────────────────────────────────────────


@router.get(
    "/cases/{case_id}/notes",
    response_model=list[ExamNoteResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_notes(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, case_id: UUID
) -> list[ExamNoteResponse]:
    return clinical_services.list_notes(
        db, case_id, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/cases/{case_id}/notes",
    response_model=ExamNoteResponse,
    status_code=201,
    dependencies=[Depends(require_vet_treat)],
)
def create_note(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    case_id: UUID,
    data: ExamNoteCreate,
) -> ExamNoteResponse:
    return clinical_services.create_note(
        db, case_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.patch(
    "/notes/{note_id}",
    response_model=ExamNoteResponse,
    dependencies=[Depends(require_vet_treat)],
)
def update_note(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    note_id: UUID,
    data: ExamNoteUpdate,
) -> ExamNoteResponse:
    return clinical_services.update_note(
        db, note_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/notes/{note_id}/sign",
    response_model=ExamNoteResponse,
    dependencies=[Depends(require_vet_treat)],
)
def sign_note(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    note_id: UUID,
    data: NoteSignRequest,
) -> ExamNoteResponse:
    return clinical_services.sign_note(
        db, note_id, company_id=company_id, actor=_actor(db, user), pin=data.pin
    )


@router.post(
    "/notes/{note_id}/amend",
    response_model=ExamNoteResponse,
    status_code=201,
    dependencies=[Depends(require_vet_treat)],
)
def amend_note(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    note_id: UUID,
    data: ExamNoteCreate,
) -> ExamNoteResponse:
    return clinical_services.amend_note(
        db, note_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.delete(
    "/notes/{note_id}", status_code=204, dependencies=[Depends(require_vet_treat)]
)
def delete_note(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, note_id: UUID
) -> None:
    clinical_services.delete_note(
        db, note_id, company_id=company_id, actor=_actor(db, user)
    )


# ── Treatments ───────────────────────────────────────────────────────────


@router.get(
    "/cases/{case_id}/plans",
    response_model=list[TreatmentPlanResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_plans(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, case_id: UUID
) -> list[TreatmentPlanResponse]:
    return treatment_services.list_plans(
        db, case_id, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/cases/{case_id}/plans",
    response_model=TreatmentPlanResponse,
    status_code=201,
    dependencies=[Depends(require_vet_treat)],
)
def create_plan(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    case_id: UUID,
    data: TreatmentPlanCreate,
) -> TreatmentPlanResponse:
    return treatment_services.create_plan(
        db, case_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.patch(
    "/plans/{plan_id}",
    response_model=TreatmentPlanResponse,
    dependencies=[Depends(require_vet_treat)],
)
def update_plan(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    plan_id: UUID,
    data: TreatmentPlanUpdate,
) -> TreatmentPlanResponse:
    return treatment_services.update_plan(
        db, plan_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/plans/{plan_id}/discontinue",
    response_model=TreatmentPlanResponse,
    dependencies=[Depends(require_vet_treat)],
)
def discontinue_plan(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    plan_id: UUID,
    data: TreatmentDiscontinue,
) -> TreatmentPlanResponse:
    return treatment_services.discontinue_plan(
        db, plan_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/plans/{plan_id}/doses",
    response_model=list[DoseResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_plan_doses(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, plan_id: UUID
) -> list[DoseResponse]:
    return treatment_services.list_plan_doses(
        db, plan_id, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/plans/{plan_id}/prn",
    response_model=DoseResponse,
    status_code=201,
    dependencies=[Depends(require_vet_record)],
)
def record_prn(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    plan_id: UUID,
    data: PrnDose,
) -> DoseResponse:
    return treatment_services.record_prn(
        db, plan_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/doses/board",
    response_model=list[BoardDose],
    dependencies=[Depends(require_vet_read)],
)
def dose_board(
    db: DbSession,
    company_id: CurrentCompany,
    day: date | None = None,
    room_id: UUID | None = None,
    status: DoseStatus | None = None,
    q: str | None = Query(None, max_length=200),
) -> list[BoardDose]:
    from .services.common import local_today

    return treatment_services.board(
        db,
        company_id=company_id,
        day=day or local_today(db, company_id),
        room_id=room_id,
        status=status,
        q=q,
    )


@router.post(
    "/doses/{dose_id}/record",
    response_model=DoseResponse,
    dependencies=[Depends(require_vet_record)],
)
def record_dose(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    dose_id: UUID,
    data: DoseRecord,
) -> DoseResponse:
    return treatment_services.record_dose(
        db, dose_id, data, company_id=company_id, actor=_actor(db, user)
    )


# ── Observations ─────────────────────────────────────────────────────────


@router.get(
    "/observations",
    response_model=Page[ObservationResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_observations(
    db: DbSession,
    company_id: CurrentCompany,
    status: ObservationStatus | None = None,
    severity: Severity | None = None,
    animal_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(None, max_length=200),
    sort: str | None = Query(None),
) -> Page[ObservationResponse]:
    query = welfare_services.list_observations_query(
        db,
        company_id=company_id,
        status=status,
        severity=severity,
        animal_id=animal_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    return paginate_query(db, query, transformer=welfare_services.observation_responses)


@router.post(
    "/observations",
    response_model=ObservationResponse,
    status_code=201,
    dependencies=[Depends(require_vet_record)],
)
def create_observation(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: ObservationCreate,
) -> ObservationResponse:
    obs = welfare_services.create_observation(
        db, data, company_id=company_id, actor=_actor(db, user)
    )
    return welfare_services.observation_responses([obs])[0]


@router.get(
    "/observations/{obs_id}",
    response_model=ObservationResponse,
    dependencies=[Depends(require_vet_read)],
)
def get_observation(
    db: DbSession, company_id: CurrentCompany, obs_id: UUID
) -> ObservationResponse:
    obs = welfare_services.get_observation(db, obs_id, company_id=company_id)
    return welfare_services.observation_responses([obs])[0]


@router.post(
    "/observations/{obs_id}/escalate",
    response_model=CaseResponse,
    dependencies=[Depends(require_vet_treat)],
)
def escalate_observation(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    obs_id: UUID,
    data: ObservationEscalate,
) -> CaseResponse:
    actor = _actor(db, user)
    case = welfare_services.escalate(
        db, obs_id, data, company_id=company_id, actor=actor
    )
    return case_services.response(db, case, actor)


@router.post(
    "/observations/{obs_id}/dismiss",
    response_model=ObservationResponse,
    dependencies=[Depends(require_vet_treat)],
)
def dismiss_observation(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    obs_id: UUID,
    data: ObservationDismiss,
) -> ObservationResponse:
    obs = welfare_services.dismiss(
        db, obs_id, data, company_id=company_id, actor=_actor(db, user)
    )
    return welfare_services.observation_responses([obs])[0]


# ── Endpoint scores ──────────────────────────────────────────────────────


@router.post(
    "/endpoint-scores",
    response_model=EndpointScoreResponse,
    status_code=201,
    dependencies=[Depends(require_vet_record)],
)
def create_endpoint_score(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: EndpointScoreCreate,
) -> EndpointScoreResponse:
    return welfare_services.create_score(
        db, data, company_id=company_id, actor=_actor(db, user)
    )


@router.get(
    "/endpoint-watch",
    response_model=list[EndpointWatchRow],
    dependencies=[Depends(require_vet_read)],
)
def endpoint_watch(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
) -> list[EndpointWatchRow]:
    return welfare_services.endpoint_watch(db, company_id=company_id, q=q)


# ── Rounds ───────────────────────────────────────────────────────────────


@router.get(
    "/rounds",
    response_model=list[RoundResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_rounds(
    db: DbSession,
    company_id: CurrentCompany,
    day: date | None = None,
    q: str | None = Query(None, max_length=200),
) -> list[RoundResponse]:
    return round_services.list_rounds(db, company_id=company_id, day=day, q=q)


@router.get(
    "/rounds/{round_id}",
    response_model=RoundResponse,
    dependencies=[Depends(require_vet_read)],
)
def get_round(
    db: DbSession, company_id: CurrentCompany, round_id: UUID
) -> RoundResponse:
    return round_services.get_round(db, round_id, company_id=company_id)


@router.post(
    "/rounds/{round_id}/all-normal",
    response_model=RoundResponse,
    dependencies=[Depends(require_vet_record)],
)
def round_all_normal(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    round_id: UUID,
    data: RoundBulkNormal,
) -> RoundResponse:
    return round_services.bulk_normal(
        db, round_id, data, company_id=company_id, actor=_actor(db, user)
    )


@router.post(
    "/round-checks/{check_id}",
    response_model=RoundResponse,
    dependencies=[Depends(require_vet_record)],
)
def record_round_check(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    check_id: UUID,
    data: RoundCheckRecord,
) -> RoundResponse:
    return round_services.record_check(
        db, check_id, data, company_id=company_id, actor=_actor(db, user)
    )


# ── Reports ──────────────────────────────────────────────────────────────


@router.get(
    "/reports/summary",
    response_model=ReportSummary,
    dependencies=[Depends(require_vet_reports)],
)
def report_summary(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    date_from: date | None = None,
    date_to: date | None = None,
) -> ReportSummary:
    return report_services.summary(
        db,
        company_id=company_id,
        actor=_actor(db, user),
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/reports/cases-csv", dependencies=[Depends(require_vet_reports)])
def report_cases_csv(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    body = report_services.cases_csv(
        db,
        company_id=company_id,
        actor=_actor(db, user),
        date_from=date_from,
        date_to=date_to,
    )
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="veterinary-cases.csv"'},
    )


# ── Configuration ────────────────────────────────────────────────────────


@router.get(
    "/care-types",
    response_model=list[CareTypeResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_care_types(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(None, max_length=200),
) -> list[CareTypeResponse]:
    return config_services.list_care_types(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.post(
    "/care-types",
    response_model=CareTypeResponse,
    status_code=201,
    dependencies=[Depends(require_vet_configure)],
)
def create_care_type(
    db: DbSession, company_id: CurrentCompany, data: CareTypeCreate
) -> CareTypeResponse:
    return config_services.create_care_type(db, data, company_id=company_id)


@router.patch(
    "/care-types/{care_type_id}",
    response_model=CareTypeResponse,
    dependencies=[Depends(require_vet_configure)],
)
def update_care_type(
    db: DbSession, company_id: CurrentCompany, care_type_id: UUID, data: CareTypeUpdate
) -> CareTypeResponse:
    return config_services.update_care_type(
        db, care_type_id, data, company_id=company_id
    )


@router.delete(
    "/care-types/{care_type_id}",
    status_code=204,
    dependencies=[Depends(require_vet_configure)],
)
def delete_care_type(
    db: DbSession, company_id: CurrentCompany, care_type_id: UUID
) -> None:
    config_services.delete_care_type(db, care_type_id, company_id=company_id)


@router.get(
    "/clinical-signs",
    response_model=list[ClinicalSignResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_signs(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = Query(None, max_length=200),
) -> list[ClinicalSignResponse]:
    return config_services.list_signs(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.post(
    "/clinical-signs",
    response_model=ClinicalSignResponse,
    status_code=201,
    dependencies=[Depends(require_vet_configure)],
)
def create_sign(
    db: DbSession, company_id: CurrentCompany, data: ClinicalSignBase
) -> ClinicalSignResponse:
    return config_services.create_sign(db, data, company_id=company_id)


@router.patch(
    "/clinical-signs/{sign_id}",
    response_model=ClinicalSignResponse,
    dependencies=[Depends(require_vet_configure)],
)
def update_sign(
    db: DbSession, company_id: CurrentCompany, sign_id: UUID, data: ClinicalSignUpdate
) -> ClinicalSignResponse:
    return config_services.update_sign(db, sign_id, data, company_id=company_id)


@router.delete(
    "/clinical-signs/{sign_id}",
    status_code=204,
    dependencies=[Depends(require_vet_configure)],
)
def delete_sign(db: DbSession, company_id: CurrentCompany, sign_id: UUID) -> None:
    config_services.delete_sign(db, sign_id, company_id=company_id)


@router.get(
    "/round-rooms",
    response_model=list[RoundRoomResponse],
    dependencies=[Depends(require_vet_read)],
)
def list_round_rooms(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
) -> list[RoundRoomResponse]:
    return config_services.list_round_rooms(db, company_id=company_id, q=q)


@router.post(
    "/round-rooms", status_code=201, dependencies=[Depends(require_vet_configure)]
)
def create_round_room(
    db: DbSession, company_id: CurrentCompany, data: RoundRoomCreate
) -> dict:
    row = config_services.create_round_room(db, data, company_id=company_id)
    return {"id": str(row.id)}


@router.patch("/round-rooms/{row_id}", dependencies=[Depends(require_vet_configure)])
def update_round_room(
    db: DbSession, company_id: CurrentCompany, row_id: UUID, data: RoundRoomUpdate
) -> dict:
    row = config_services.update_round_room(db, row_id, data, company_id=company_id)
    return {"id": str(row.id)}


@router.delete(
    "/round-rooms/{row_id}",
    status_code=204,
    dependencies=[Depends(require_vet_configure)],
)
def delete_round_room(db: DbSession, company_id: CurrentCompany, row_id: UUID) -> None:
    config_services.delete_round_room(db, row_id, company_id=company_id)


@router.get(
    "/settings",
    response_model=SettingsResponse,
    dependencies=[Depends(require_vet_read)],
)
def get_settings(db: DbSession, company_id: CurrentCompany) -> SettingsResponse:
    return config_services.settings_response(db, company_id=company_id)


@router.patch(
    "/settings",
    response_model=SettingsResponse,
    dependencies=[Depends(require_vet_configure)],
)
def update_settings(
    db: DbSession, company_id: CurrentCompany, data: SettingsUpdate
) -> SettingsResponse:
    return config_services.update_settings(db, data, company_id=company_id)
