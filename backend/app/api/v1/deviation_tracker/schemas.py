from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from core.validators import (
    MAX_INT,
    FieldValueError,
    check_date_order,
    clean_code,
    normalize_name,
)

from .domain.state_machine import (
    CapaActionState,
    CapaPriority,
    CapaState,
    CapaType,
    DeviationClassification,
    DeviationDepartment,
    DeviationDispositionOutcome,
    DeviationFunctionalArea,
    DeviationRecordType,
    DeviationSecondaryClassification,
    DeviationSeverity,
    DeviationState,
    RootCauseMethod,
)
from .domain.validators import check_secondary_classification_fields

#: Caps for the ``Text`` columns (no DB limit, but user input must never be
#: unbounded — CB-10). The frontend's ``maxLength`` uses the same numbers
#: (``DVT_TEXT_MAX``/``DVT_RICH_TEXT_MAX`` in ``lib/deviation-tracker.ts``).
LONG_TEXT_MAX = 10_000
#: Rich-text fields hold HTML markup, which is several times the visible text.
RICH_TEXT_MAX = 50_000


class _TrimmedModel(BaseModel):
    """Trim every string on the way in (CB "whitespace"). An optional field
    left blank (or whitespace-only) becomes ``None``; a required one stays
    ``""`` so its ``min_length=1`` reports "<Field> is required." rather than
    a Save that silently stores spaces."""

    @field_validator("*", mode="before")
    @classmethod
    def _trim_strings(cls, value: Any, info: ValidationInfo) -> Any:
        if not isinstance(value, str):
            return value
        value = value.strip()
        if value:
            return value
        field = cls.model_fields.get(info.field_name or "")
        return "" if field is not None and field.is_required() else None


def _require_if_sent(model: BaseModel, field: str, label: str) -> None:
    """On a PATCH, a field that can't be empty may be left out but not blanked."""
    if field in model.model_fields_set and getattr(model, field) is None:
        raise FieldValueError(field, f"{label} is required.")


def _require_rich_text(value: str | None, field: str, label: str) -> None:
    """A rich-text field the user must fill: an editor left empty still sends
    markup ("<p></p>"), which is not text."""
    from .services.audit import html_to_text

    if value is not None and not html_to_text(value):
        raise FieldValueError(field, f"{label} is required.")


def _clean_category_code(value: str) -> str:
    cleaned = clean_code(value)
    if cleaned is None:
        return ""
    return cleaned


_GLP_CODE_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


def _clean_glp_code(value: str) -> str:
    """GLP subsection codes are CFR section numbers ("58.33"), so unlike a
    category code they may contain a dot (CB-12 otherwise)."""
    upper = value.strip().upper()
    if upper and not set(upper) <= _GLP_CODE_CHARS:
        raise ValueError(
            "Code can only contain letters, digits, dots, underscores and hyphens."
        )
    return upper


# ── Lookups (ERP-602) ────────────────────────────────────────────────────


class CategoryCreate(_TrimmedModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    sequence: int = Field(default=10, ge=0, le=MAX_INT)

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        return _clean_category_code(value) if value else value

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return normalize_name(value) or value


class CategoryUpdate(_TrimmedModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    sequence: int | None = Field(default=None, ge=0, le=MAX_INT)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return normalize_name(value) if value else value

    @model_validator(mode="after")
    def _required(self) -> "CategoryUpdate":
        _require_if_sent(self, "name", "Name")
        _require_if_sent(self, "sequence", "Sequence")
        _require_if_sent(self, "is_active", "Active")
        return self


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    description: str | None
    sequence: int
    is_active: bool


class GlpSubsectionCreate(_TrimmedModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    sequence: int = Field(default=10, ge=0, le=MAX_INT)

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        return _clean_glp_code(value) if value else value

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return normalize_name(value) or value


class GlpSubsectionUpdate(_TrimmedModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    sequence: int | None = Field(default=None, ge=0, le=MAX_INT)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return normalize_name(value) if value else value

    @model_validator(mode="after")
    def _required(self) -> "GlpSubsectionUpdate":
        _require_if_sent(self, "name", "Name")
        _require_if_sent(self, "sequence", "Sequence")
        _require_if_sent(self, "is_active", "Active")
        return self


class GlpSubsectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    description: str | None
    sequence: int
    is_active: bool


# ── Deviation / NCR (ERP-603) ────────────────────────────────────────────
#
# The conditional-sub-field rule (only the fields matching
# ``secondary_classification`` may be set) lives in ``domain/validators.py``,
# in Python rather than a DB CHECK constraint — the rule can change without a
# migration this way. Runs on both Create and Update: a two-step flow (create
# draft, then fill in classification later) must not bypass it just because
# the fields didn't arrive in the same request as the classification itself —
# so the validator here checks "what's in this payload" only;
# ``services.py::update_deviation`` layers in the existing row's values
# before re-checking so a partial PATCH is still checked against the
# *resulting* record, not just the diff.


class _DeviationTextFields(_TrimmedModel):
    """The free-text columns Create and Update share, capped at their column
    widths (``models.py``) so an oversize value is a field-level 422 (CB-10)."""

    sop_number: str | None = Field(default=None, max_length=64)
    sop_section: str | None = Field(default=None, max_length=128)
    sop_section_title: str | None = Field(default=None, max_length=255)
    protocol_section: str | None = Field(default=None, max_length=128)
    protocol_section_title: str | None = Field(default=None, max_length=255)
    method_number: str | None = Field(default=None, max_length=64)
    method_section: str | None = Field(default=None, max_length=128)
    method_section_title: str | None = Field(default=None, max_length=255)
    method_sequence: str | None = Field(default=None, max_length=64)
    external_study_director: str | None = Field(default=None, max_length=255)
    protocol_deviation_number: str | None = Field(default=None, max_length=64)
    facility_deviation_number: str | None = Field(default=None, max_length=64)
    directive: str | None = Field(default=None, max_length=RICH_TEXT_MAX)
    impact_note: str | None = Field(default=None, max_length=RICH_TEXT_MAX)
    additional_information: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    affected_animal: str | None = Field(default=None, max_length=255)
    study_day: str | None = Field(default=None, max_length=32)
    #: A study not in Study Radar yet, by its number (linked once it is).
    study_number: str | None = Field(default=None, max_length=64)


def _check_deviation_dates(occurred: date | None, initiated: date | None) -> None:
    check_date_order(
        occurred,
        initiated,
        start_label="Date of Occurrence",
        end_label="Date Initiated",
        end_field="date_initiated",
    )


class DeviationCreate(_DeviationTextFields):
    record_type: DeviationRecordType
    #: Rich text (HTML), as legacy's ``fields.Html``.
    description: str = Field(min_length=1, max_length=RICH_TEXT_MAX)
    #: When the deviation actually happened — required, matching legacy's
    #: own ``required=True`` (legacy typed this field ``Char``, a bug not
    #: carried forward here — see models.py). Past-only (CB-02): checked
    #: against the company's "today" in ``services/deviations.py``.
    date_of_occurrence: date
    #: When it was logged — defaults to today server-side if omitted (see
    #: services.py::create_deviation), but can be backdated — never to before
    #: the deviation happened (CB-01).
    date_initiated: date | None = None
    study_id: UUID | None = None
    room_id: UUID | None = None
    reported_by_id: UUID | None = None
    classification: DeviationClassification | None = None
    secondary_classification: DeviationSecondaryClassification | None = None
    study_contributor_id: UUID | None = None
    #: Blank: the study's own Study Director (unless secondary is method).
    study_director_id: UUID | None = None
    responsible_party_id: UUID | None = None
    #: Blank: whoever creates it.
    assigned_to_id: UUID | None = None
    glp_subsection_id: UUID | None = None
    functional_area: DeviationFunctionalArea | None = None
    department_impacted: DeviationDepartment | None = None
    category_id: UUID | None = None
    severity: DeviationSeverity = DeviationSeverity.none
    notify_on_overdue: bool = True

    @model_validator(mode="after")
    def _validate_secondary_fields(self) -> "DeviationCreate":
        _require_rich_text(self.description, "description", "Description")
        check_secondary_classification_fields(self.model_dump())
        _check_deviation_dates(self.date_of_occurrence, self.date_initiated)
        return self


class DeviationUpdate(_DeviationTextFields):
    description: str | None = Field(
        default=None, min_length=1, max_length=RICH_TEXT_MAX
    )
    date_of_occurrence: date | None = None
    date_initiated: date | None = None
    immediate_containment_action: str | None = Field(
        default=None, max_length=LONG_TEXT_MAX
    )
    investigation_summary: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    root_cause_summary: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    disposition_outcome: DeviationDispositionOutcome | None = None
    disposition_reason: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    study_id: UUID | None = None
    room_id: UUID | None = None
    reported_by_id: UUID | None = None
    recurrence_of_id: UUID | None = None
    classification: DeviationClassification | None = None
    secondary_classification: DeviationSecondaryClassification | None = None
    study_contributor_id: UUID | None = None
    study_director_id: UUID | None = None
    responsible_party_id: UUID | None = None
    assigned_to_id: UUID | None = None
    glp_subsection_id: UUID | None = None
    functional_area: DeviationFunctionalArea | None = None
    department_impacted: DeviationDepartment | None = None
    category_id: UUID | None = None
    severity: DeviationSeverity | None = None
    #: Archive flag — gated in the controller by the ``archive`` verb, same
    #: single-enforcement-point pattern as ``severity``/``deviation_edit_severity``.
    is_active: bool | None = None
    notify_on_overdue: bool | None = None

    @model_validator(mode="after")
    def _required(self) -> "DeviationUpdate":
        # Columns that are NOT NULL may be left out of a PATCH, never blanked.
        _require_if_sent(self, "description", "Description")
        _require_rich_text(self.description, "description", "Description")
        _require_if_sent(self, "date_of_occurrence", "Date of Occurrence")
        _require_if_sent(self, "severity", "Severity")
        _require_if_sent(self, "is_active", "Active")
        _require_if_sent(self, "notify_on_overdue", "Notify on Overdue")
        return self

    #: Deliberately NOT validated here against ``_check_secondary_classification_fields``
    #: (nor the date order) in isolation — a PATCH that only sends
    #: ``sop_number`` while ``secondary_classification`` was already ``sop``
    #: on the row must not 422. ``services.py::update_deviation`` merges this
    #: payload onto the existing row's values before re-checking the
    #: resulting combination.


class DeviationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    deviation_number: str
    record_type: DeviationRecordType
    study_id: UUID | None
    room_id: UUID | None
    #: The study's number (or title), its sponsor and the room's name, read
    #: here so the page needs no Study Radar, Partners or Facility right.
    study_label: str | None = None
    #: Set with no study_id: the study is not in Study Radar yet.
    study_number: str | None = None
    sponsor_name: str | None = None
    room_name: str | None = None
    classification: DeviationClassification | None
    secondary_classification: DeviationSecondaryClassification | None
    sop_number: str | None
    sop_section: str | None
    sop_section_title: str | None
    protocol_section: str | None
    protocol_section_title: str | None
    method_number: str | None
    method_section: str | None
    method_section_title: str | None
    method_sequence: str | None
    external_study_director: str | None
    study_contributor_id: UUID | None
    study_director_id: UUID | None = None
    responsible_party_id: UUID | None = None
    assigned_to_id: UUID | None = None
    glp_subsection_id: UUID | None
    functional_area: DeviationFunctionalArea | None
    department_impacted: DeviationDepartment | None
    category_id: UUID | None
    protocol_deviation_number: str | None
    facility_deviation_number: str | None
    reported_by_id: UUID | None
    date_of_occurrence: date | None
    date_initiated: date | None
    description: str
    directive: str | None
    impact_note: str | None
    additional_information: str | None
    affected_animal: str | None
    study_day: str | None
    immediate_containment_action: str | None
    investigation_summary: str | None
    root_cause_summary: str | None
    severity: DeviationSeverity
    due_date: date | None
    capa_required: bool
    disposition_outcome: DeviationDispositionOutcome | None
    disposition_reason: str | None
    recurrence_flag: bool
    recurrence_of_id: UUID | None
    capa_id: UUID | None
    state: DeviationState
    is_active: bool
    notify_on_overdue: bool
    closed_at: datetime | None
    date_completed: date | None = None
    cancelled_reason: str | None
    created_at: datetime
    updated_at: datetime


class DeviationListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    deviation_number: str
    record_type: DeviationRecordType
    study_id: UUID | None
    severity: DeviationSeverity
    functional_area: DeviationFunctionalArea | None
    department_impacted: DeviationDepartment | None
    due_date: date | None
    capa_required: bool
    state: DeviationState
    is_active: bool


class DeviationResponsibleUpdate(BaseModel):
    user_ids: list[UUID] = Field(max_length=100)


class DeviationTransitionRequest(BaseModel):
    target: DeviationState
    reason: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    #: The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)
    #: A drawn/typed signature image (base64 PNG data URL) — required
    #: whenever this transition actually signs (see services.py), same
    #: enforcement point as ``pin``. Capped well above any real
    #: canvas-drawn signature (a few KB–low hundreds of KB) so an
    #: already-authenticated caller can't abuse this field to stuff an
    #: arbitrarily large blob into a ``Text`` column.
    signature_image: str | None = Field(default=None, max_length=2_000_000)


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
    signature_image_base64: str | None


# ── CAPA (Sprint 3) ──────────────────────────────────────────────────────
#
# No standalone ``CapaCreate`` — this module's ``Capa.deviation_id`` is a
# required FK (not qadm's polymorphic source), so every CAPA is created via
# ``POST /deviations/{id}/convert-to-capa`` (``spawn_capa_from_deviation``),
# never directly.


class CapaUpdate(_TrimmedModel):
    capa_type: CapaType | None = None
    root_cause_method: RootCauseMethod | None = None
    root_cause_summary: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    impact_assessment: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    corrective_action: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    preventive_action: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    owner_id: UUID | None = None
    priority: CapaPriority | None = None
    #: A target already in the past is allowed (the UI asks the user to
    #: confirm it, CB-03) — the record then shows as Overdue.
    target_completion_date: date | None = None
    effectiveness_comments: str | None = Field(default=None, max_length=LONG_TEXT_MAX)

    @model_validator(mode="after")
    def _required(self) -> "CapaUpdate":
        _require_if_sent(self, "capa_type", "CAPA Type")
        _require_if_sent(self, "priority", "Priority")
        return self


class CapaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID
    capa_number: str
    #: Who raised (spawned) the CAPA — they may not approve it (CB-29), so the
    #: UI can disable Approve with the reason before any dialog opens.
    raised_by_id: UUID | None = None
    deviation_id: UUID
    #: Legacy's related study and severity, read through the deviation.
    study_label: str | None = None
    deviation_severity: DeviationSeverity | None = None
    capa_type: CapaType
    problem_description: str
    root_cause_method: RootCauseMethod | None
    root_cause_summary: str | None
    impact_assessment: str | None
    corrective_action: str | None
    preventive_action: str | None
    owner_id: UUID | None
    priority: CapaPriority
    target_completion_date: date | None
    actual_completion_date: date | None
    effectiveness_check_date: date | None
    effectiveness_verified: bool
    effectiveness_comments: str | None
    state: CapaState
    closed_at: datetime | None
    cancelled_reason: str | None
    created_at: datetime
    updated_at: datetime


class CapaListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    capa_number: str
    deviation_id: UUID
    capa_type: CapaType
    owner_id: UUID | None
    priority: CapaPriority
    target_completion_date: date | None
    state: CapaState


class CapaTransitionRequest(BaseModel):
    target: CapaState
    reason: str | None = Field(default=None, max_length=LONG_TEXT_MAX)
    #: The signer's signature PIN (Profile → Signature PIN).
    pin: str | None = Field(default=None, max_length=6)
    signature_image: str | None = Field(default=None, max_length=2_000_000)


class CapaActionCreate(_TrimmedModel):
    description: str = Field(min_length=1, max_length=LONG_TEXT_MAX)
    owner_id: UUID | None = None
    due_date: date | None = None


class CapaActionUpdate(_TrimmedModel):
    description: str | None = Field(
        default=None, min_length=1, max_length=LONG_TEXT_MAX
    )
    owner_id: UUID | None = None
    due_date: date | None = None
    state: CapaActionState | None = None

    @model_validator(mode="after")
    def _required(self) -> "CapaActionUpdate":
        _require_if_sent(self, "description", "Description")
        _require_if_sent(self, "state", "State")
        return self


class CapaActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    capa_id: UUID
    description: str
    owner_id: UUID | None
    due_date: date | None
    state: CapaActionState
    completed_at: datetime | None


# ── Analytics & Dashboard (Sprint 5 — ERP-615/616) ───────────────────────


class TrendBucket(BaseModel):
    bucket: str | None
    deviation_count: int
    avg_resolution_days: float | None
    overdue_count: int


class DashboardResponse(BaseModel):
    total_deviations: int
    active_deviations: int
    overdue_deviations: int
    critical_deviations: int
    avg_resolution_days: float | None
    this_month_count: int
    last_month_count: int
    month_change_percent: float | None
    top_functional_area: TrendBucket | None
    top_department: TrendBucket | None
    top_category: TrendBucket | None
