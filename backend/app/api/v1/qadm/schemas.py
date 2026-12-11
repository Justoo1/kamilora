from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from core.validators import MAX_INT, clean_code, clean_text, normalize_name

from .domain.state_machine import (
    AuditState,
    CapaActionState,
    CapaSourceType,
    CapaState,
    DeviationDispositionOutcome,
    DeviationRecordType,
    DeviationState,
    DocumentFormatActionState,
    DocumentFormatState,
    EffectivenessOutcome,
    FindingDispositionOutcome,
    FindingState,
    FormatTaskState,
    RootCauseMethod,
)
from .models import AuditPriority, FindingClassification, FindingSeverity

# ── Shared input rules (QA common bugs CB-06/07/10/12/13) ───────────────
#
# Every text field is trimmed on the way in; whitespace-only becomes empty, so
# a required field fails "<Field> is required." instead of saving blanks, and
# an optional one is stored as NULL. Lengths match the columns: String(n) →
# max_length=n; Text columns get a generous cap so a paste can't be unbounded.

#: Long free text (descriptions, plans, notes) — Text columns.
LONG_TEXT = 10_000
#: Reasons and short notes captured in dialogs.
REASON_TEXT = 2_000
#: The longest checklist time frame a format type may set (10 years) —
#: ``due_date`` is "today + this many days", and a larger number overflows
#: the date range and used to surface as an HTTP 500 (QADM-BUG-11).
MAX_TIME_FRAME_DAYS = 3650


def _required_text(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _optional_text(value: Any) -> Any:
    return clean_text(value) if isinstance(value, str) else value


def _required_name(value: Any) -> Any:
    return (normalize_name(value) or "") if isinstance(value, str) else value


def _catalog_code(value: Any) -> Any:
    """Letters, digits, ``_`` and ``-`` only, stored lower-case — the seeded
    catalog codes (``protocol``, ``draft_report``) are lower-case, so that is
    the one case (CB-12, QADM-BUG-10)."""
    if not isinstance(value, str):
        return value
    cleaned = clean_code(value, label="Code")
    return cleaned.lower() if cleaned else ""


# The length rules sit inside each alias (not on ``Field``) so they still
# read as string rules — "Title must be 255 characters or fewer." — when the
# field is optional.
_Req = BeforeValidator(_required_text)
_Opt = BeforeValidator(_optional_text)
_Name = BeforeValidator(_required_name)

ReqText32 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=32)], _Req
]
ReqText255 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=255)], _Req
]
ReqLongText = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=LONG_TEXT)], _Req
]
ReqName128 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=128)], _Name
]
ReqName255 = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=255)], _Name
]
OptText32 = Annotated[Annotated[str, StringConstraints(max_length=32)] | None, _Opt]
OptText1024 = Annotated[Annotated[str, StringConstraints(max_length=1024)] | None, _Opt]
OptReason = Annotated[
    Annotated[str, StringConstraints(max_length=REASON_TEXT)] | None, _Opt
]
OptLongText = Annotated[
    Annotated[str, StringConstraints(max_length=LONG_TEXT)] | None, _Opt
]
CatalogCode = Annotated[
    Annotated[str, StringConstraints(min_length=1, max_length=32)],
    BeforeValidator(_catalog_code),
]
#: Display order in a catalog. Never negative — a negative sequence sorted
#: ahead of every real entry and silently became the form's default
#: (QADM-BUG-10).
Sequence = Annotated[int, Field(ge=0, le=MAX_INT)]


_PNG_DATA_URL = "data:image/png;base64,"


def _png_data_url(value: Any) -> Any:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.startswith(_PNG_DATA_URL):
        raise ValueError("Signature must be a drawn or typed signature image.")
    return value


#: A drawn/typed signature from the shared SignaturePad: a PNG data URL only
#: (it is rendered back as an <img>), capped well above a real drawing.
SignatureImage = Annotated[
    str | None,
    BeforeValidator(_png_data_url),
    Field(default=None, max_length=2_000_000),
]

# ── Audit ───────────────────────────────────────────────────────────────
#
# ``audit_type``/``in_life_audit_type`` are the catalog row's stable ``code``
# (a string), not a UUID — the same code-addressed contract
# ``sequences/seed.py`` uses, so a tenant renaming/resequencing a catalog
# entry never breaks an Audit's reference. See ``models.AuditType``.


class AuditCreate(BaseModel):
    audit_type: ReqText32
    in_life_audit_type: OptText32 = None
    study_id: UUID | None = None
    room_id: UUID | None = None
    scope_description: OptLongText = None
    lead_auditor_id: UUID | None = None
    scheduled_date: date | None = None
    priority: AuditPriority = AuditPriority.normal


class AuditUpdate(BaseModel):
    #: Scope fields — see ``services/audits.py::update_audit`` for why these
    #: are Draft-only (mirrors Document Format's Study/Format Type rule).
    audit_type: ReqText32 | None = None
    in_life_audit_type: OptText32 = None
    study_id: UUID | None = None
    room_id: UUID | None = None
    scope_description: OptLongText = None
    lead_auditor_id: UUID | None = None
    scheduled_date: date | None = None
    actual_start_date: date | None = None
    actual_end_date: date | None = None
    file_location: OptText1024 = None
    priority: AuditPriority | None = None


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    audit_number: str
    audit_type: str
    in_life_audit_type: str | None
    study_id: UUID | None
    room_id: UUID | None
    scope_description: str | None
    state: AuditState
    state_before_hold: str | None
    lead_auditor_id: UUID | None
    scheduled_date: date | None
    actual_start_date: date | None
    actual_end_date: date | None
    completed_at: datetime | None
    on_hold_reason: str | None
    cancelled_reason: str | None
    file_location: str | None
    priority: AuditPriority
    created_at: datetime
    updated_at: datetime


class AuditListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    audit_number: str
    audit_type: str
    study_id: UUID | None
    state: AuditState
    lead_auditor_id: UUID | None
    scheduled_date: date | None
    priority: AuditPriority


class AuditTransitionRequest(BaseModel):
    target: AuditState
    reason: OptReason = None
    # The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)
    #: The drawn/typed signature (base64 PNG data URL) — required when this
    #: transition signs (completion). Capped well above a real canvas drawing.
    signature_image: SignatureImage = None


# ── Audit Type / In-Life Audit Type config (configurable catalogs) ────────


class AuditTypeCreate(BaseModel):
    code: CatalogCode
    name: ReqName128
    sequence: Sequence = 0
    description: OptReason = None
    is_in_life: bool = False


class AuditTypeUpdate(BaseModel):
    #: ``code`` is the stable key Audits reference, but a typo in it must
    #: not be permanent (QADM-BUG-10) — the service only allows the change
    #: while no audit uses the type.
    code: CatalogCode | None = None
    name: ReqName128 | None = None
    sequence: Sequence | None = None
    description: OptReason = None
    is_in_life: bool | None = None
    is_active: bool | None = None


class AuditTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    sequence: int
    description: str | None
    is_in_life: bool
    is_active: bool


class InLifeAuditTypeCreate(BaseModel):
    code: CatalogCode
    name: ReqName128
    sequence: Sequence = 0
    description: OptReason = None


class InLifeAuditTypeUpdate(BaseModel):
    code: CatalogCode | None = None
    name: ReqName128 | None = None
    sequence: Sequence | None = None
    description: OptReason = None
    is_active: bool | None = None


class InLifeAuditTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    sequence: int
    description: str | None
    is_active: bool


# ── Finding ─────────────────────────────────────────────────────────────


class FindingCreate(BaseModel):
    title: ReqText255
    description: ReqLongText
    severity: FindingSeverity
    classification: FindingClassification
    assignee_id: UUID | None = None
    due_date: date | None = None


class FindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    audit_id: UUID
    sequence_in_audit: int
    title: str
    description: str
    severity: FindingSeverity
    classification: FindingClassification
    assignee_id: UUID | None
    state: FindingState
    disposition_outcome: FindingDispositionOutcome | None
    disposition_reason: str | None
    due_date: date | None
    closed_at: datetime | None
    capa_id: UUID | None
    created_at: datetime
    updated_at: datetime


class FindingTransitionRequest(BaseModel):
    target: FindingState
    reason: OptReason = None
    # The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)
    #: The drawn/typed signature (base64 PNG data URL) — required when this
    #: transition signs (closure).
    signature_image: SignatureImage = None
    disposition_outcome: FindingDispositionOutcome | None = None
    disposition_reason: OptReason = None


# ── Document Format config (format types + task templates) ──────────────


class DocumentFormatTaskTemplateCreate(BaseModel):
    name: ReqName255
    sequence: Sequence = 0
    is_required: bool = True


class DocumentFormatTaskTemplateUpdate(BaseModel):
    name: ReqName255 | None = None
    sequence: Sequence | None = None
    is_required: bool | None = None
    is_active: bool | None = None


class DocumentFormatTaskTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    format_type_id: UUID
    name: str
    sequence: int
    is_required: bool
    is_active: bool


class DocumentFormatTypeCreate(BaseModel):
    name: ReqName128
    standard_time_frame_days: int = Field(gt=0, le=MAX_TIME_FRAME_DAYS)


class DocumentFormatTypeUpdate(BaseModel):
    name: ReqName128 | None = None
    standard_time_frame_days: int | None = Field(
        default=None, gt=0, le=MAX_TIME_FRAME_DAYS
    )
    is_active: bool | None = None


class DocumentFormatTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    standard_time_frame_days: int
    is_active: bool
    tasks: list[DocumentFormatTaskTemplateResponse] = []


# ── Document Format ──────────────────────────────────────────────────────


class DocumentFormatCreate(BaseModel):
    study_id: UUID | None = None
    format_type_id: UUID
    dm_owner_id: UUID | None = None
    qa_owner_id: UUID | None = None
    sd_owner_id: UUID | None = None
    #: Which of the format type's checklist task templates to instantiate.
    #: ``None`` (the field omitted) keeps the old behavior of copying every
    #: active template; an explicit list (including ``[]``) instantiates
    #: only those — letting the caller drop templates it doesn't want on
    #: this particular record, same as legacy's per-record task selection.
    task_template_ids: list[UUID] | None = None


class DocumentFormatTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    production_id: UUID
    template_task_id: UUID | None
    name: str
    sequence: int
    is_required: bool
    state: FormatTaskState
    assignee_id: UUID | None
    completed_at: datetime | None
    waived_reason: str | None
    # False for an already-worked task kept after its template was
    # deactivated on the format type (it is then never required).
    on_format_type: bool = True


class DocumentFormatTaskUpdate(BaseModel):
    assignee_id: UUID | None = None


class DocumentFormatResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    production_number: str
    study_id: UUID | None
    format_type_id: UUID
    state: DocumentFormatState
    state_before_hold: str | None
    dm_owner_id: UUID | None
    qa_owner_id: UUID | None
    sd_owner_id: UUID | None
    due_date: date | None
    completed_at: datetime | None
    on_hold_reason: str | None
    cancelled_reason: str | None
    file_location: str | None
    created_by_id: UUID | None
    created_at: datetime
    updated_at: datetime


class DocumentFormatUpdate(BaseModel):
    file_location: OptText1024 = None
    #: Scope fields — see ``services/document_format.py::update_document_format``
    #: for why these are gated separately (a review verb + Draft-only).
    study_id: UUID | None = None
    format_type_id: UUID | None = None
    dm_owner_id: UUID | None = None
    qa_owner_id: UUID | None = None
    sd_owner_id: UUID | None = None


class DocumentFormatListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    production_number: str
    study_id: UUID | None
    format_type_id: UUID
    state: DocumentFormatState
    due_date: date | None


class DocumentFormatTransitionRequest(BaseModel):
    target: DocumentFormatState
    reason: OptReason = None
    # The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)
    #: The drawn/typed signature (base64 PNG data URL) — required when this
    #: transition signs (completion). Capped well above a real canvas drawing.
    signature_image: SignatureImage = None


class FormatTaskTransitionRequest(BaseModel):
    target: FormatTaskState
    reason: OptReason = None


class DocumentFormatActionCreate(BaseModel):
    title: ReqText255
    description: OptLongText = None
    assignee_id: UUID | None = None
    due_date: date | None = None


class DocumentFormatActionUpdate(BaseModel):
    title: ReqText255 | None = None
    description: OptLongText = None
    assignee_id: UUID | None = None
    due_date: date | None = None
    state: DocumentFormatActionState | None = None


class DocumentFormatActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    production_id: UUID
    title: str
    description: str | None
    assignee_id: UUID | None
    due_date: date | None
    state: DocumentFormatActionState
    completed_at: datetime | None


# ── CAPA ────────────────────────────────────────────────────────────────


class CapaCreate(BaseModel):
    """Direct creation — for sources with no row of their own (management
    review, customer complaint, trend analysis) or a manual catch-all. A
    finding/deviation routes in through its own convert-to-CAPA action
    instead, so both linkage pointers are written atomically."""

    source_type: CapaSourceType
    problem_description: ReqLongText
    owner_id: UUID | None = None
    due_date: date | None = None


class CapaUpdate(BaseModel):
    problem_description: ReqLongText | None = None
    root_cause_method: RootCauseMethod | None = None
    root_cause_summary: OptLongText = None
    corrective_action_plan: OptLongText = None
    preventive_action_plan: OptLongText = None
    owner_id: UUID | None = None
    due_date: date | None = None
    implementation_notes: OptLongText = None
    implemented_at: datetime | None = None
    effectiveness_check_due_date: date | None = None
    effectiveness_check_notes: OptLongText = None
    effectiveness_check_outcome: EffectivenessOutcome | None = None


class CapaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    capa_number: str
    source_type: CapaSourceType
    source_id: UUID | None
    problem_description: str
    root_cause_method: RootCauseMethod | None
    root_cause_summary: str | None
    corrective_action_plan: str | None
    preventive_action_plan: str | None
    owner_id: UUID | None
    due_date: date | None
    implementation_notes: str | None
    implemented_at: datetime | None
    effectiveness_check_due_date: date | None
    effectiveness_check_notes: str | None
    effectiveness_check_outcome: EffectivenessOutcome | None
    state: CapaState
    closed_at: datetime | None
    cancelled_reason: str | None
    created_at: datetime
    updated_at: datetime


class CapaListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    capa_number: str
    source_type: CapaSourceType
    owner_id: UUID | None
    state: CapaState
    due_date: date | None


class CapaTransitionRequest(BaseModel):
    target: CapaState
    reason: OptReason = None
    # The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)


class CapaActionCreate(BaseModel):
    description: ReqLongText
    owner_id: UUID | None = None
    due_date: date | None = None


class CapaActionUpdate(BaseModel):
    description: ReqLongText | None = None
    owner_id: UUID | None = None
    due_date: date | None = None
    state: CapaActionState | None = None


class CapaActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    capa_id: UUID
    description: str
    owner_id: UUID | None
    due_date: date | None
    state: CapaActionState
    completed_at: datetime | None


# ── Lookups (study/room pickers) ───────────────────────────────────────


class StudyLookupItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    study_number: str | None
    title: str


class RoomLookupItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str


class ReportOwnerLookupItem(BaseModel):
    id: UUID
    email: str
    full_name: str | None


# ── Transition guards ─────────────────────────────────────────────────────


class TransitionOption(BaseModel):
    """One move the record's current state allows, and whether the caller
    can make it right now — see ``services/guards.py``."""

    target: str
    allowed: bool
    reason: str | None
    requires_reason: bool
    requires_signature: bool


# ── Signature ───────────────────────────────────────────────────────────


class SignatureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    entity_type: str
    entity_id: UUID
    meaning: str
    signed_meaning: str
    signer_id: UUID
    signed_at: datetime
    reason: str | None
    signature_image_base64: str | None = None


# ── Deviation / NCR ──────────────────────────────────────────────────────


class DeviationCreate(BaseModel):
    record_type: DeviationRecordType
    description: ReqLongText
    study_id: UUID | None = None
    room_id: UUID | None = None
    reported_by_id: UUID | None = None


class DeviationUpdate(BaseModel):
    description: ReqLongText | None = None
    immediate_containment_action: OptLongText = None
    investigation_summary: OptLongText = None
    root_cause_summary: OptLongText = None
    disposition_outcome: DeviationDispositionOutcome | None = None
    disposition_reason: OptReason = None
    study_id: UUID | None = None
    room_id: UUID | None = None
    reported_by_id: UUID | None = None
    recurrence_of_id: UUID | None = None


class DeviationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    deviation_number: str
    record_type: DeviationRecordType
    study_id: UUID | None
    room_id: UUID | None
    reported_by_id: UUID | None
    description: str
    immediate_containment_action: str | None
    investigation_summary: str | None
    root_cause_summary: str | None
    disposition_outcome: DeviationDispositionOutcome | None
    disposition_reason: str | None
    recurrence_flag: bool
    recurrence_of_id: UUID | None
    capa_id: UUID | None
    state: DeviationState
    closed_at: datetime | None
    cancelled_reason: str | None
    created_at: datetime
    updated_at: datetime


class DeviationListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    deviation_number: str
    record_type: DeviationRecordType
    study_id: UUID | None
    state: DeviationState
    disposition_outcome: DeviationDispositionOutcome | None


class DeviationTransitionRequest(BaseModel):
    target: DeviationState
    reason: OptReason = None
    # The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)


# ── Quality Dashboard ────────────────────────────────────────────────────


class QadmDashboardItem(BaseModel):
    id: UUID
    label: str
    due_date: date | None
    href: str


class QadmDashboardKpi(BaseModel):
    count: int
    items: list[QadmDashboardItem]


class QadmDashboardResponse(BaseModel):
    open_findings: QadmDashboardKpi
    open_capas: QadmDashboardKpi
    capas_overdue_effectiveness: QadmDashboardKpi
    open_deviations: QadmDashboardKpi
    document_formats_due_soon: QadmDashboardKpi
    audits_overdue: QadmDashboardKpi


# ── Bulk delete / catalog import ────────────────────────────────────────


class BulkDeleteRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=100)


class BulkDeleteSkipped(BaseModel):
    id: UUID
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    skipped: list[BulkDeleteSkipped] = []


class CatalogImportRequest(BaseModel):
    #: Raw dicts, not the create schema, so one malformed row becomes an
    #: ``error`` row in the result instead of a 422 for the whole file.
    rows: list[dict[str, Any]] = Field(max_length=1000)
    dry_run: bool = True


class CatalogImportRow(BaseModel):
    #: 1-based position in ``rows``.
    row: int
    action: Literal["create", "skip", "error"]
    message: str | None = None


class CatalogImportResult(BaseModel):
    rows: list[CatalogImportRow]
    #: Rows written. Always 0 for a dry run.
    created: int
