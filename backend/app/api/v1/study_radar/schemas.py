"""Pydantic v2 request/response schemas for Study Radar.

Sections mirror ``models.py``. Update schemas are all-optional so ``PATCH``
payloads can be applied with ``model_dump(exclude_unset=True)`` and touch only
the fields the caller actually sent.

``code`` is write-once on every configuration entity: business logic keys on it
(spec 9.5), so letting it change would silently re-point every rule that
mentions it. The update schemas simply do not carry the field.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.v1.accounting.models import InvoiceStatus, InvoiceType
from api.v1.substance_tracker.schemas import DeaSchedule, SubstanceKind

from .domain.pps import FrequencyMode
from .domain.state_machine import SignatureMeaning, StudyState
from .models import (
    AdvanceAppliedTo,
    AdvanceStatus,
    BulkOperationKind,
    BulkOperationStatus,
    ChangeOrderStatus,
    ChangeRequestStatus,
    DeliveryState,
    MilestoneRelation,
    NotificationType,
    ReferenceDomain,
    ReportFormat,
    ReportStatus,
    ReportType,
    StatusOperation,
)

# A code is a stable identifier, not prose: letters, digits, underscore, dash.
CODE_PATTERN = r"^[a-z0-9][a-z0-9_\-]*$"


def _normalise_code(value: str) -> str:
    """Codes are compared exactly, so they are normalised once, on the way in."""
    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("code must not be blank")
    return cleaned


# ── Reference values ──────────────────────────────────────────────────────────


class ReferenceValueBase(BaseModel):
    label: str = Field(min_length=1, max_length=255)
    sequence: int = 10
    is_active: bool = True
    parent_id: UUID | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ReferenceValueCreate(ReferenceValueBase):
    domain: ReferenceDomain
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class ReferenceValueUpdate(BaseModel):
    """No ``domain`` and no ``code`` — both are identity, not data."""

    label: str | None = Field(default=None, min_length=1, max_length=255)
    sequence: int | None = None
    is_active: bool | None = None
    parent_id: UUID | None = None
    extra: dict[str, Any] | None = None


class PartnerOption(BaseModel):
    """A client or sponsor choice on the study form: id and name only."""

    id: UUID
    name: str


class ReferenceValueResponse(ReferenceValueBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    domain: str
    code: str


# ── Species strains ───────────────────────────────────────────────────────────


class SpeciesStrainCreate(BaseModel):
    species_id: UUID
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)
    label: str = Field(min_length=1, max_length=255)
    sequence: int = 10
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class SpeciesStrainUpdate(BaseModel):
    species_id: UUID | None = None
    label: str | None = Field(default=None, min_length=1, max_length=255)
    sequence: int | None = None
    is_active: bool | None = None


class SpeciesStrainResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    species_id: UUID
    code: str
    label: str
    sequence: int
    is_active: bool


# ── Study programs ───────────────────────────────────────────────────────────


class StudyProgramBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    client_partner_id: UUID
    studies_included: int = Field(default=0, ge=0)
    is_active: bool = True


class StudyProgramCreate(StudyProgramBase):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class StudyProgramUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    client_partner_id: UUID | None = None
    studies_included: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class StudyProgramResponse(StudyProgramBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str


# ── Date months ──────────────────────────────────────────────────────────────


class DateMonthBase(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    start_date: date
    end_date: date
    business_days: int = Field(default=0, ge=0)
    is_active: bool = True

    @model_validator(mode="after")
    def _end_not_before_start(self) -> DateMonthBase:
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class DateMonthCreate(DateMonthBase):
    pass


class DateMonthUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    start_date: date | None = None
    end_date: date | None = None
    business_days: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class DateMonthResponse(DateMonthBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


# ── Study status ──────────────────────────────────────────────────────────────


class StudyStatusBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    sequence: int
    # Numeric(5,2) in the database; a float here would reintroduce exactly the
    # imprecision the revenue engine exists to avoid, so this stays a string-
    # friendly Decimal via Pydantic's coercion.
    percentage: Decimal = Field(ge=0, le=100, default=0)
    operation: StatusOperation = StatusOperation.operational
    state_association: str | None = None
    valid_for_reporting: bool = True
    is_active: bool = True


class StudyStatusCreate(StudyStatusBase):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class StudyStatusUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    sequence: int | None = None
    percentage: Decimal | None = Field(default=None, ge=0, le=100)
    operation: StatusOperation | None = None
    state_association: str | None = None
    next_status_id: UUID | None = None
    previous_status_id: UUID | None = None
    valid_for_reporting: bool | None = None
    is_active: bool | None = None


class StudyStatusResponse(StudyStatusBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    next_status_id: UUID | None = None
    previous_status_id: UUID | None = None


class StatusLadderCheck(BaseModel):
    """Whether the percentages on the ladder still add up (spec 9.10).

    Surfaced from the status endpoints rather than only from the data-quality
    screen, because the person editing a percentage is the person who needs to
    know it no longer sums to 100.
    """

    total_percentage: float
    is_balanced: bool
    message: str


# ── Study activity ────────────────────────────────────────────────────────────


class StudyActivityBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    status_id: UUID
    sequence: int = 10
    is_default: bool = False
    is_core_milestone: bool = False
    include_on_email: bool = False
    related_activity_id: UUID | None = None
    notify_group_code: str | None = Field(default=None, max_length=64)
    start_notification_buffer_days: int = Field(default=10, ge=0)
    completion_notification_buffer_days: int = Field(default=10, ge=0)
    is_active: bool = True


class StudyActivityCreate(StudyActivityBase):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class StudyActivityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    status_id: UUID | None = None
    sequence: int | None = None
    is_default: bool | None = None
    is_core_milestone: bool | None = None
    include_on_email: bool | None = None
    related_activity_id: UUID | None = None
    notify_group_code: str | None = Field(default=None, max_length=64)
    start_notification_buffer_days: int | None = Field(default=None, ge=0)
    completion_notification_buffer_days: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class StudyActivityResponse(StudyActivityBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str


# ── Milestone templates ───────────────────────────────────────────────────────


class MilestoneTemplateLineBase(BaseModel):
    activity_id: UUID
    previous_activity_id: UUID | None = None
    sequence: int = 10
    offset_days_from_previous: int = Field(default=0, ge=0)
    duration_days: int = Field(default=0, ge=0)
    is_core_milestone: bool = False
    notes: str | None = None


class MilestoneTemplateLineCreate(MilestoneTemplateLineBase):
    pass


class MilestoneTemplateLineUpdate(BaseModel):
    previous_activity_id: UUID | None = None
    sequence: int | None = None
    offset_days_from_previous: int | None = Field(default=None, ge=0)
    duration_days: int | None = Field(default=None, ge=0)
    is_core_milestone: bool | None = None
    notes: str | None = None


class MilestoneTemplateLineResponse(MilestoneTemplateLineBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    template_id: UUID


class MilestoneTemplateCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)
    name: str = Field(min_length=1, max_length=255)
    study_type_id: UUID | None = None
    is_default_for_type: bool = False
    is_active: bool = True
    lines: list[MilestoneTemplateLineCreate] = Field(default_factory=list)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)

    @field_validator("lines")
    @classmethod
    def no_duplicate_activities(
        cls, v: list[MilestoneTemplateLineCreate]
    ) -> list[MilestoneTemplateLineCreate]:
        """Caught here as a 422 rather than as a 409 from the unique index --
        the caller sent one payload, so they should get one clear error."""
        seen = {line.activity_id for line in v}
        if len(seen) != len(v):
            raise ValueError("each activity may appear at most once in a template")
        return v


class MilestoneTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    study_type_id: UUID | None = None
    is_default_for_type: bool | None = None
    is_active: bool | None = None


class MilestoneTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    study_type_id: UUID | None = None
    is_default_for_type: bool
    is_active: bool
    lines: list[MilestoneTemplateLineResponse] = Field(default_factory=list)


# ── The study aggregate ───────────────────────────────────────────────────────
#
# Five tables, one API shape (spec 9.4). The nested blocks map to the satellite
# rows; a PATCH may send any subset of any of them, and only what it sends is
# touched.


class StudyDesignPayload(BaseModel):
    """Classification and design. Every field optional — a study is created
    during an enquiry, long before most of this is known."""

    study_code_id: UUID | None = None
    site_id: UUID | None = None
    species_id: UUID | None = None
    species_strain_id: UUID | None = None
    species_count: int | None = Field(default=None, ge=0)
    category_id: UUID | None = None
    type_id: UUID | None = None
    subtype_id: UUID | None = None
    functional_endpoint_id: UUID | None = None
    length_id: UUID | None = None
    dose_route_id: UUID | None = None
    duration_id: UUID | None = None
    recovery_id: UUID | None = None
    frequency_of_administration_id: UUID | None = None
    guideline_id: UUID | None = None
    post_in_life_duration_id: UUID | None = None
    design_template_id: UUID | None = None
    is_pk_data_analysis: bool | None = None
    is_ecg_screening: bool | None = None
    is_tk_data_analysis: bool | None = None
    drf_vs_main: str | None = Field(default=None, max_length=32)
    sponsor_study_number: str | None = Field(default=None, max_length=64)
    enquiry_number: str | None = Field(default=None, max_length=64)
    reference_number: str | None = Field(default=None, max_length=64)
    legacy_index_number: str | None = Field(default=None, max_length=64)


class StudyDesignResponse(StudyDesignPayload):
    model_config = ConfigDict(from_attributes=True)


class StudySchedulePayload(BaseModel):
    milestone_template_id: UUID | None = None
    date_estimated_initiated: date | None = None
    date_initiated: date | None = None
    date_completed: date | None = None
    date_in_life_end: date | None = None
    date_costing_requested: date | None = None
    date_costing_provided: date | None = None
    date_scheduling_requested: date | None = None
    date_scheduling_provided: date | None = None
    date_study_director_requested: date | None = None
    date_study_director_assigned: date | None = None
    draft_report_due_date: date | None = None
    draft_report_send_date_estimated: date | None = None
    draft_report_send_date_actual: date | None = None
    is_pps_sc_confirmed: bool | None = None
    is_pps_sd_confirmed: bool | None = None
    is_exclude_from_mss: bool | None = None


class StudyScheduleResponse(StudySchedulePayload):
    model_config = ConfigDict(from_attributes=True)


class StudyFinancialsPayload(BaseModel):
    """Money a caller may set.

    The recognised/invoiced/variance figures are absent because they are never
    stored (spec 5.3, defect 3) — they are computed on read and returned by
    ``GET /studies/{id}/revenue`` from Phase 3.
    """

    currency: str | None = Field(default=None, min_length=3, max_length=3)
    base_study_value: Decimal | None = Field(default=None, ge=0)
    is_accounting_information_verified: bool | None = None
    #: This study's own WIP-rebalance revenue account, overriding
    #: `sr_wip_settings.default_revenue_account_id`. Omitted on write leaves
    #: it unchanged (the usual `exclude_unset` PATCH semantics); sending `""`
    #: clears it back to "use the company default" -- an explicit, visible
    #: way to ask for the fallback rather than a value indistinguishable from
    #: "didn't touch this field".
    revenue_account_id: UUID | None = None

    @field_validator("revenue_account_id", mode="before")
    @classmethod
    def _blank_clears_override(cls, value: Any) -> Any:
        return None if value == "" else value


class StudyFinancialsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    currency: str
    base_study_value: Decimal
    change_order_value: Decimal
    study_value: Decimal
    is_accounting_information_verified: bool
    revenue_account_id: UUID | None = None

    #: Advances received and not yet applied, summed live from
    #: ``sr_customer_advance``. Populated by the controller rather than read off
    #: the row: there is no column behind it, on purpose.
    unapplied_advance_balance: Decimal = Decimal("0.00")


class StudyIntegrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    external_system: str | None = None
    external_id: str | None = None
    salesforce_id: str | None = None
    salesforce_opportunity_number: str | None = None
    salesforce_mapping_state: str | None = None
    sync_status: str


class StudyContributorCreate(BaseModel):
    user_id: UUID
    contribution: str | None = Field(default=None, max_length=255)
    contributor_type_id: UUID | None = None
    show_on_mss: bool = False


class StudyContributorResponse(StudyContributorCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID


#: Fields no direct write may set. Each has its own guarded path: state moves
#: through the transition table, study_number is drawn from a sequence, status
#: is derived from milestones, and version is the optimistic lock itself.
GUARDED_STUDY_FIELDS: frozenset[str] = frozenset(
    {"state", "study_number", "status_id", "version"}
)


def _reject_guarded(data: Any) -> Any:
    """Refuse a payload that tries to set a guarded field.

    Pydantic ignores unknown keys by default, so without this a caller could
    send ``{"state": "completed"}``, get a 200 back, and reasonably believe the
    study had moved. The legacy system let any write set ``state``; refusing
    loudly is how this one keeps the transition table meaningful.
    """
    if isinstance(data, dict):
        guarded = sorted(GUARDED_STUDY_FIELDS & set(data))
        if guarded:
            raise ValueError(
                "These fields cannot be set directly: "
                + ", ".join(guarded)
                + ". State changes go through PATCH /studies/{id}/state, and a "
                "study number through POST /studies/{id}/number."
            )
    return data


class StudyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    _reject_guarded_fields = model_validator(mode="before")(_reject_guarded)

    title: str = Field(min_length=1, max_length=500)
    sale_order_id: UUID | None = None
    sponsor_id: UUID | None = None
    client_id: UUID | None = None
    salesperson_id: UUID | None = None
    study_director_id: UUID | None = None
    external_study_director: str | None = Field(default=None, max_length=255)
    study_coordinator_id: UUID | None = None
    lead_technician_id: UUID | None = None
    agency_id: UUID | None = None
    is_glp: bool = False

    design: StudyDesignPayload | None = None
    schedule: StudySchedulePayload | None = None
    financials: StudyFinancialsPayload | None = None


class StudyUpdate(BaseModel):
    """PATCH payload.

    ``state`` is absent by design: it is written only by
    ``PATCH /studies/{id}/state``, which validates the move against the
    transition table. ``study_number`` and ``status_id`` are absent for the same
    reason — each has its own guarded path. Sending one anyway is a 422 rather
    than a silent no-op.
    """

    model_config = ConfigDict(extra="forbid")

    _reject_guarded_fields = model_validator(mode="before")(_reject_guarded)

    title: str | None = Field(default=None, min_length=1, max_length=500)
    sale_order_id: UUID | None = None
    sponsor_id: UUID | None = None
    client_id: UUID | None = None
    salesperson_id: UUID | None = None
    study_director_id: UUID | None = None
    external_study_director: str | None = Field(default=None, max_length=255)
    study_coordinator_id: UUID | None = None
    lead_technician_id: UUID | None = None
    agency_id: UUID | None = None
    wip_status_id: UUID | None = None
    is_glp: bool | None = None
    is_active: bool | None = None

    design: StudyDesignPayload | None = None
    schedule: StudySchedulePayload | None = None
    financials: StudyFinancialsPayload | None = None

    #: Required when the payload touches a regulated field (spec 9.1).
    reason: str | None = None
    #: The version the caller last read. Omit only for non-interactive callers.
    expected_version: int | None = None


class StudyBulkDelete(BaseModel):
    """All-or-nothing, like the single-study delete it wraps: if any selected
    study no longer exists or has stock issued to it, nothing is deleted."""

    ids: list[UUID] = Field(min_length=1)
    reason: str = Field(min_length=1)


class StudyBulkDeleteResponse(BaseModel):
    deleted: int


class StudyListItem(BaseModel):
    """The study list row. Deliberately narrow: the list is the p95 latency
    target (definition of done, item 5), so it carries no nested blocks."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_number: str | None
    title: str
    state: StudyState
    status_id: UUID | None
    sponsor_id: UUID | None
    client_id: UUID | None
    study_director_id: UUID | None
    study_coordinator_id: UUID | None
    is_glp: bool
    is_active: bool
    version: int


class StudyResponse(BaseModel):
    """The whole aggregate.

    ``financials`` is ``None`` for callers without ``view_financials``. It is
    omitted server-side, not hidden client-side: the legacy Accounting tab was
    merely invisible in the UI while the data still reached the browser.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_number: str | None
    title: str
    state: StudyState
    status_id: UUID | None
    wip_status_id: UUID | None
    sale_order_id: UUID | None
    sponsor_id: UUID | None
    client_id: UUID | None
    salesperson_id: UUID | None
    study_director_id: UUID | None
    external_study_director: str | None
    study_coordinator_id: UUID | None
    lead_technician_id: UUID | None
    agency_id: UUID | None
    is_glp: bool
    is_active: bool
    cancelled_reason: str | None
    version: int

    design: StudyDesignResponse | None = None
    schedule: StudyScheduleResponse | None = None
    financials: StudyFinancialsResponse | None = None
    integration: StudyIntegrationResponse | None = None
    contributors: list[StudyContributorResponse] = Field(default_factory=list)


class FacilityReservationSummary(BaseModel):
    """A room booking linked to this study, for the study detail page's
    read-only "Rooms" tab. A fresh, minimal contract owned by Study Radar --
    deliberately not Facility's own ReservationListItem, so the two modules'
    response shapes can evolve independently."""

    id: UUID
    reservation_no: str
    state: str
    checkin_date: date
    checkout_date: date
    room_names: list[str]


# ── State machine ─────────────────────────────────────────────────────────────


class StateChangeRequest(BaseModel):
    target: StudyState
    #: Required on regulated transitions; the API says which.
    reason: str | None = None
    #: The signer's password, for transitions that require a signature. Sent per
    #: request and never stored — re-authentication is the point (21 CFR 11).
    password: str | None = None
    #: Honoured only by transitions that declare themselves overridable.
    force: bool = False
    expected_version: int | None = None


class ReopenStudyRequest(BaseModel):
    """Body for ``POST /studies/{id}/uncancel`` and ``.../unarchive``.

    Restoring a cancelled or archived study is outside the transition table
    (see ``services/transitions.py::_restore_from_terminal``), but it's a
    regulated act just like the one-way move was, so it still needs a reason
    (CB-27: reopening needs a reason and is logged).
    """

    reason: str = Field(min_length=1, max_length=2000)
    expected_version: int | None = None


class TransitionOption(BaseModel):
    """One reachable state, and whether this caller can get there now.

    Unavailable targets are returned with their reason rather than omitted: an
    action that silently disappears is harder to work with than one that
    explains itself.
    """

    target: StudyState
    allowed: bool
    reason: str | None = None
    requires_reason: bool = False
    requires_signature: str | None = None


class StudyNumberPreview(BaseModel):
    """Whether this study can be numbered yet, and what is missing if not."""

    study_number: str | None
    can_generate: bool
    missing: list[str] = Field(default_factory=list)


# ── Signatures (spec 9.1) ─────────────────────────────────────────────────────
#
# No audit schemas: a study's history is a Chatter thread, served and typed by
# the chatter module.


class SignatureRequest(BaseModel):
    meaning: SignatureMeaning
    password: str = Field(min_length=1)
    reason: str | None = None
    #: Override the stored attestation text. Normally left unset so the wording
    #: comes from the registry and stays consistent across signers.
    signed_meaning: str | None = None


class SignatureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity_type: str
    entity_id: UUID
    meaning: SignatureMeaning
    signed_meaning: str
    signer_id: UUID
    signed_at: datetime
    reauth_method: str
    reason: str | None
    content_hash: str
    prev_hash: str | None
    hash: str
    #: False when the record has changed since it was signed. Not a forgery —
    #: the thing beneath the signature moved — but an inspector must see it.
    is_still_valid: bool | None = None


# ── Animal groups ─────────────────────────────────────────────────────────────


class AnimalGroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    species_id: UUID | None = None
    male_count: int = Field(default=0, ge=0)
    female_count: int = Field(default=0, ge=0)
    sequence: int = 10


class AnimalGroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    species_id: UUID | None = None
    male_count: int | None = Field(default=None, ge=0)
    female_count: int | None = Field(default=None, ge=0)
    sequence: int | None = None


class AnimalGroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    name: str
    species_id: UUID | None
    male_count: int
    female_count: int
    sequence: int


class BulkAnimalGroupCreate(BaseModel):
    """Create N identical groups at once.

    The legacy system had a wizard for exactly this, because a study design of
    "four groups of ten" is typed far more often than four distinct groups are.
    """

    count: int = Field(ge=1, le=50)
    name_prefix: str = Field(default="Group", max_length=64)
    species_id: UUID | None = None
    male_count: int = Field(default=0, ge=0)
    female_count: int = Field(default=0, ge=0)


# ── Milestones ────────────────────────────────────────────────────────────────


class MilestoneDateChangeRequestCreate(BaseModel):
    """Ask for a milestone's estimated dates to be moved.

    At least one date, and always a reason — that is the whole point of the
    entity. The legacy version could record neither who approved a change nor
    that one had been refused.
    """

    requested_estimated_start: date | None = None
    requested_estimated_completion: date | None = None
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_has_a_date(self) -> MilestoneDateChangeRequestCreate:
        if (
            self.requested_estimated_start is None
            and self.requested_estimated_completion is None
        ):
            raise ValueError("a date-change request must ask for at least one date")
        if (
            self.requested_estimated_start is not None
            and self.requested_estimated_completion is not None
            and self.requested_estimated_start > self.requested_estimated_completion
        ):
            raise ValueError("the requested start cannot be after the completion")
        return self


class MilestoneDateChangeDecision(BaseModel):
    #: Required on a rejection, optional on an approval — a refusal with no
    #: stated reason tells the requester nothing.
    note: str | None = None


class MilestoneDateChangeRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    milestone_id: UUID
    requested_by_id: UUID
    requested_estimated_start: date | None
    requested_estimated_completion: date | None
    reason: str
    status: ChangeRequestStatus
    decided_by_id: UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime | None = None


class MilestoneUpdate(BaseModel):
    """PATCH payload.

    The actual dates are absent: they are evidence, and they go through
    start/complete, which enforce the ordering rule and re-derive the study's
    status. ``status_id`` and ``activity_id`` are absent because they are the
    milestone's identity.
    """

    model_config = ConfigDict(extra="forbid")

    sequence: int | None = None
    is_core_milestone: bool | None = None
    date_estimated_start: date | None = None
    date_estimated_completion: date | None = None
    related_milestone_id: UUID | None = None
    is_enforce_related_timeline: bool | None = None
    user_responsible_id: UUID | None = None
    bill_milestone: bool | None = None
    notes: str | None = None

    reason: str | None = None
    expected_version: int | None = None

    @model_validator(mode="after")
    def check_date_order(self) -> MilestoneUpdate:
        if (
            self.date_estimated_start is not None
            and self.date_estimated_completion is not None
            and self.date_estimated_start > self.date_estimated_completion
        ):
            raise ValueError("the estimated start cannot be after the completion")
        return self


class MilestoneResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    activity_id: UUID
    status_id: UUID
    sequence: int
    is_core_milestone: bool
    date_estimated_start: date | None
    date_estimated_completion: date | None
    date_actual_start: date | None
    date_actual_completion: date | None
    related_milestone_id: UUID | None
    is_enforce_related_timeline: bool
    user_responsible_id: UUID | None
    bill_milestone: bool
    notes: str | None
    version: int

    #: The open request, if any. A read-only projection — the legacy system's
    #: equivalent fields lived on the milestone and were writable, which is how
    #: a request could be applied without anyone approving it.
    open_change_request: MilestoneDateChangeRequestResponse | None = None


class MilestoneMark(BaseModel):
    """Record that work started or finished."""

    #: Defaults to today. Supplied when the work happened earlier and is being
    #: written up.
    on: date | None = None
    #: Welcome context, not required — recording that work started or
    #: finished is the ordinary case, not one that needs justifying.
    reason: str | None = None
    #: Record work done out of order. The legacy guard raised with no way past
    #: it, so people edited dates directly and it achieved nothing.
    force: bool = False


class MilestoneReopen(BaseModel):
    """Clear a completion recorded in error."""

    reason: str = Field(min_length=1)


class MilestoneGenerateRequest(BaseModel):
    """Build a study's milestones from a template.

    Idempotent: activities the study already has are left alone.
    """

    template_id: UUID | None = None


class LinkSubstanceRequest(BaseModel):
    """Book an existing Substance Tracker register row onto this study."""

    substance_id: UUID


class StudySubstanceItem(BaseModel):
    """A substance booked onto this study, plus how much of it this study has
    actually drawn.

    `amount_used` is this study's own slice of the ledger — usages recorded
    with THIS study's id, summed — not the substance's register-wide total,
    which a substance linked to several studies would otherwise mix together.
    Matches `SubstanceUsage.amount_removed`'s own rule: an open checkout (no
    `ending_weight` yet) contributes nothing until it closes.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: SubstanceKind
    number: str
    barcode: str
    name: str | None
    name_ref_id: UUID | None
    dea_schedule: DeaSchedule | None
    batch_lot_number: str | None
    date_received: date | None
    expiration_date: date | None
    storage_location_id: UUID | None
    amount_received: Decimal | None
    amount_received_unit_id: UUID | None
    is_active: bool
    version: int

    amount_used: Decimal


class MilestoneRecalculateRequest(BaseModel):
    """Cascade the estimated dates down the template chain."""

    #: Where the chain starts. Defaults to the study's estimated initiation, or
    #: today.
    start_from: date | None = None


class MilestoneDependencyCreate(BaseModel):
    predecessor_id: UUID
    successor_id: UUID
    relation_type: MilestoneRelation = MilestoneRelation.finish_to_start
    #: May be negative: an activity can legitimately overlap the one before it.
    lag_days: int = 0


class MilestoneDependencyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    predecessor_id: UUID
    successor_id: UUID
    relation_type: MilestoneRelation
    lag_days: int


class CalendarEntry(BaseModel):
    """One milestone on a calendar or Gantt.

    Carries both the plan and the record, because the interesting question on a
    schedule is usually the gap between them.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    activity_id: UUID
    status_id: UUID
    sequence: int
    is_core_milestone: bool
    date_estimated_start: date | None
    date_estimated_completion: date | None
    date_actual_start: date | None
    date_actual_completion: date | None
    user_responsible_id: UUID | None


class DerivedStatus(BaseModel):
    """What the milestones say the study's status is.

    Exposed so QA can check the rule against the stored value without reading
    the database — the legacy derivation was dead code, so nobody could.
    """

    derived_status_id: UUID | None
    stored_status_id: UUID | None
    in_step: bool


# ── Change orders (spec 4.2) ──────────────────────────────────────────────────


class ChangeOrderLinePayload(BaseModel):
    description: str = Field(min_length=1)
    price: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    sequence: int | None = None


class ChangeOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    change_order_id: UUID
    description: str
    price: Decimal
    sequence: int


class ChangeOrderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    notes: str | None = None
    lines: list[ChangeOrderLinePayload] = Field(default_factory=list)


class ChangeOrderUpdate(BaseModel):
    """PATCH payload.

    ``total_value`` is absent because it is the sum of the lines, and
    ``status`` because approval is its own audited endpoint.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    notes: str | None = None
    #: Replaced wholesale when present. A change order's lines are one agreed
    #: quotation; a partial edit has no meaning a sponsor would recognise.
    lines: list[ChangeOrderLinePayload] | None = None

    reason: str | None = None
    expected_version: int | None = None


class ChangeOrderDecision(BaseModel):
    """Approving or cancelling a change order moves the study's value."""

    reason: str = Field(min_length=1)


class ChangeOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    name: str
    total_value: Decimal
    status: ChangeOrderStatus
    approved_by_id: UUID | None
    approved_at: datetime | None
    notes: str | None
    version: int
    lines: list[ChangeOrderLineResponse] = Field(default_factory=list)


# ── Invoice schedule (spec 5.4) ───────────────────────────────────────────────


class InvoiceScheduleTemplateBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    percentage: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    sequence: int = 10
    status_to_invoice_at_id: UUID | None = None
    is_default: bool = False
    is_active: bool = True


class InvoiceScheduleTemplateCreate(InvoiceScheduleTemplateBase):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)
    #: Empty means every study type. Requiring each to be listed would make
    #: adding a study type silently stop billing it.
    study_type_ids: list[UUID] = Field(default_factory=list)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class InvoiceScheduleTemplateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    percentage: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    sequence: int | None = None
    status_to_invoice_at_id: UUID | None = None
    is_default: bool | None = None
    is_active: bool | None = None
    study_type_ids: list[UUID] | None = None


class InvoiceScheduleTemplateResponse(InvoiceScheduleTemplateBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    study_type_ids: list[UUID] = Field(default_factory=list)


class InvoiceScheduleContainerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    template_id: UUID | None
    change_order_id: UUID | None
    name: str
    percentage: Decimal
    amount_to_invoice: Decimal
    status_to_invoice_at_id: UUID | None
    needs_invoicing: bool
    invoice_id: UUID | None
    estimated_date: date | None
    start_date: date | None
    completion_date: date | None
    sequence: int
    notes: str | None
    version: int


class InvoiceScheduleContainerUpdate(BaseModel):
    """PATCH payload.

    The amount is fixed at generation so it keeps matching the invoice raised
    against it, and ``needs_invoicing`` is derived from the study's status --
    neither is settable.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    estimated_date: date | None = None
    sequence: int | None = None
    notes: str | None = None

    reason: str | None = None
    expected_version: int | None = None


class InvoiceScheduleGenerateRequest(BaseModel):
    """Instantiate the billing stages for a study, or for one change order."""

    change_order_id: UUID | None = None


class InvoiceGenerateRequest(BaseModel):
    """Raise one customer invoice covering a study's billable containers.

    The journal and revenue account come from the caller, matching
    ``sales.create_invoice_from_order``: the person raising the invoice is the
    one who knows which journal it belongs in.
    """

    journal_id: UUID
    account_id: UUID
    invoice_date: date
    due_date: date | None = None
    #: Empty bills whatever the queue says is due. An explicit list can bill
    #: ahead of the schedule, which finance sometimes has to.
    container_ids: list[UUID] = Field(default_factory=list)
    #: Posting is what makes an invoice count towards revenue -- the bridge
    #: reads posted documents only.
    post: bool = True

    @model_validator(mode="after")
    def due_date_not_before_invoice_date(self) -> InvoiceGenerateRequest:
        if self.due_date and self.due_date < self.invoice_date:
            raise ValueError("due_date cannot be before the invoice date")
        return self


class InvoiceGenerateResponse(BaseModel):
    """What was raised, and against what."""

    invoice_id: UUID
    invoice_number: str
    invoice_status: str
    amount_total: Decimal
    container_ids: list[UUID]


class WorkQueueItem(BaseModel):
    """One container waiting to be invoiced, with its study attached.

    Denormalised deliberately: the finance screen renders a flat list, and
    fetching each study to draw a row would be one request per line.
    """

    container_id: UUID
    study_id: UUID
    study_number: str | None
    study_title: str
    sponsor_id: UUID | None
    client_id: UUID | None
    status_name: str | None
    name: str
    percentage: Decimal
    amount_to_invoice: Decimal
    estimated_date: date | None
    currency: str


# ── Revenue (spec 5.3) ────────────────────────────────────────────────────────


class RevenueResponse(BaseModel):
    """Recognised, invoiced and the variance between them.

    Computed on every read. There is no cached column behind any of these, and
    deliberately so: the legacy cache did not depend on the dates that bucket
    the figures, so editing a milestone date left them wrong with nothing to
    invalidate (spec 5.3, defect 3).
    """

    study_id: UUID
    as_of: date
    currency: str
    study_value: Decimal
    percent_complete: Decimal
    revenue_recognized: Decimal
    revenue_invoiced: Decimal
    revenue_variance: Decimal
    #: Earned but not yet billed.
    wip: Decimal
    #: Billed but not yet earned -- inferred from the variance.
    deferred: Decimal
    #: Advances received and not yet applied, summed live from
    #: ``sr_customer_advance``. Distinct from ``deferred``: that figure infers
    #: "billed ahead of the work" from the variance, this one is real money
    #: held. The legacy system could only ever see the first, and called it
    #: deferred revenue (spec 9.3).
    unapplied_advance_balance: Decimal = Decimal("0.00")


class ResyncBaseValueRequest(BaseModel):
    """Re-read the study's value from its quotation.

    Audited and reasoned, because it restates a number finance has signed off.
    """

    reason: str = Field(min_length=1)


class StudyInvoiceItem(BaseModel):
    """One accounting document attributable to this study.

    Unlike `RevenueResponse.revenue_invoiced` (posted customer invoices only,
    the revenue engine's strict view), this is every status — draft included —
    so a caller asking "what's been invoiced for this study" also sees one
    still awaiting posting, not just the ones safe to recognise revenue from.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    number: str
    invoice_type: InvoiceType
    partner_id: UUID
    date: date
    status: InvoiceStatus
    currency: str
    amount_total: Decimal
    amount_residual: Decimal
    ref: str | None


# ── Assumptions ───────────────────────────────────────────────────────────────


class AssumptionCreate(BaseModel):
    #: Null marks a study-type default. A default belongs to a type, never to a
    #: study; the database says the same thing.
    study_id: UUID | None = None
    study_type_id: UUID | None = None
    text_body: str = Field(min_length=1)
    is_default: bool = False
    sequence: int = 10


class AssumptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text_body: str | None = Field(default=None, min_length=1)
    study_type_id: UUID | None = None
    sequence: int | None = None


class AssumptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID | None
    study_type_id: UUID | None
    text_body: str
    is_default: bool
    sequence: int


# ── Customer advances (spec 9.3) ──────────────────────────────────────────────


class AdvanceCreate(BaseModel):
    """Record money received against a study, and post the receipt.

    The bank and liability accounts and the journal come from the caller, the
    same way the invoicing endpoint takes them: the person recording the receipt
    is the one who knows which bank it landed in.
    """

    study_id: UUID
    #: Defaults to the study's client, then its sponsor. Named explicitly when
    #: the money came from somewhere else -- a parent company, say.
    partner_id: UUID | None = None
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    currency: str | None = Field(default=None, max_length=3)
    received_date: date
    reference: str | None = Field(default=None, max_length=255)
    #: DR this.
    bank_account_id: UUID
    #: CR this. Customer deposits -- a liability, not income.
    liability_account_id: UUID
    journal_id: UUID
    notes: str | None = None


class AdvanceUpdate(BaseModel):
    """Correct the paperwork. The money is not editable: the amount and the
    accounts are what the postings were made against, and changing them would
    leave the row disagreeing with the ledger."""

    model_config = ConfigDict(extra="forbid")

    reference: str | None = Field(default=None, max_length=255)
    notes: str | None = None

    reason: str | None = None
    expected_version: int | None = None


class AdvanceApplicationRequest(BaseModel):
    """Use part or all of an advance.

    ``invoice`` settles a customer invoice (DR deposits, CR receivable);
    ``direct_recognition`` takes the money to income with no invoice raised
    (DR deposits, CR revenue). Spec 9.3 keeps the two apart because they post to
    different accounts -- getting it wrong misstates income rather than merely
    mislabelling a row.
    """

    applied_to: AdvanceAppliedTo
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    applied_date: date
    journal_id: UUID
    #: Required when applying to an invoice, forbidden otherwise.
    invoice_id: UUID | None = None
    #: Required when recognising directly, forbidden otherwise.
    revenue_account_id: UUID | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def check_target(self) -> AdvanceApplicationRequest:
        if self.applied_to is AdvanceAppliedTo.invoice:
            if self.invoice_id is None:
                raise ValueError("applying to an invoice means naming one")
            if self.revenue_account_id is not None:
                raise ValueError(
                    "an invoice application credits the receivable, not a "
                    "revenue account"
                )
        else:
            if self.invoice_id is not None:
                raise ValueError(
                    "a direct recognition raises no invoice; drop invoice_id"
                )
            if self.revenue_account_id is None:
                raise ValueError(
                    "recognising directly credits revenue, so name the account"
                )
        return self


class AdvanceCloseRequest(BaseModel):
    """Retire an advance whose remainder will never be applied."""

    reason: str = Field(min_length=1)


class AdvanceApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    advance_id: UUID
    applied_to: AdvanceAppliedTo
    invoice_id: UUID | None
    amount: Decimal
    applied_by_id: UUID
    applied_at: datetime
    move_id: UUID | None
    notes: str | None


class AdvanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    partner_id: UUID
    amount: Decimal
    currency: str
    received_date: date
    reference: str | None
    liability_account_id: UUID
    move_id: UUID | None
    remaining_balance: Decimal
    status: AdvanceStatus
    notes: str | None
    version: int
    applications: list[AdvanceApplicationResponse] = Field(default_factory=list)


# ── WIP / deferred-revenue posting ─────────────────────────────────────────────


class WipSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    wip_account_id: UUID | None
    deferred_revenue_account_id: UUID | None
    default_revenue_account_id: UUID | None
    journal_id: UUID | None


class WipSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wip_account_id: UUID | None = None
    deferred_revenue_account_id: UUID | None = None
    default_revenue_account_id: UUID | None = None
    journal_id: UUID | None = None


class StudyWipEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    move_id: UUID | None
    as_of_date: date
    wip_delta: Decimal
    deferred_delta: Decimal
    revenue_delta: Decimal
    created_at: datetime


class WipRebalanceRequest(BaseModel):
    #: Defaults to today. Never defaults to a *past* date implicitly — the
    #: nightly job passes yesterday explicitly, same discipline as the
    #: existing snapshot task (`tasks.py::nightly_wip_snapshot`).
    as_of_date: date | None = None


class WipRebalanceResult(BaseModel):
    """One study's outcome from a rebalance run — posted, a no-op (the ledger
    already matched), or skipped (settings incomplete, or some other error)."""

    study_id: UUID
    study_number: str | None
    outcome: str  # "posted" | "no_change" | "skipped"
    entry: StudyWipEntryResponse | None = None
    message: str | None = None


# ── Report runs (spec 7, 9.6) ─────────────────────────────────────────────────


class ReportRunCreate(BaseModel):
    """Queue a report.

    ``params`` must carry ``as_of_date``. That is refused rather than defaulted
    on purpose: a builder that could read the clock would make the same report
    disagree with itself across a period end, which is spec 9.6's whole concern.
    Other keys are per-report -- ``archived_only`` for the Master Study Schedule,
    ``window_start``/``window_end`` for predicted revenue, ``study_id`` for the
    study financial.
    """

    report_type: ReportType
    params: dict[str, Any] = Field(default_factory=dict)
    output_format: ReportFormat | None = None
    #: Run it inline instead of queueing. For small reports, and for a caller
    #: who would rather wait than poll; the work is identical either way.
    run_now: bool = False


class ReportRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    report_type: ReportType
    params: dict[str, Any]
    status: ReportStatus
    requested_by_id: UUID | None
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None
    output_format: ReportFormat | None
    output_filename: str | None
    row_count: int | None
    previous_run_id: UUID | None
    #: Whether there is a file to fetch. Derived rather than exposing the
    #: storage key, which is an internal address a caller has no use for.
    has_artifact: bool = False


class RecognitionSnapshotResponse(BaseModel):
    """One study's revenue, frozen when a report ran (spec 9.2).

    Read-only everywhere. These rows are written once and never updated: an
    inspector asking what the March report said must get March's answer.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    report_run_id: UUID
    study_id: UUID
    as_of_date: date
    study_number: str | None
    study_title: str | None
    status_code: str | None
    currency: str
    study_value: Decimal
    base_study_value: Decimal
    percent_complete: Decimal
    revenue_recognized: Decimal
    base_revenue_recognized: Decimal
    revenue_invoiced: Decimal
    revenue_variance: Decimal
    unapplied_advance_balance: Decimal
    frozen_at: datetime


# ── Saved views (spec 6) ──────────────────────────────────────────────────────


class SavedViewCreate(BaseModel):
    screen_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    #: Whatever the screen's filter bar produced. Deliberately untyped -- a
    #: saved view that needed migrating every time a filter was added would be
    #: abandoned.
    params: dict[str, Any] = Field(default_factory=dict)
    is_shared: bool = False


class SavedViewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    params: dict[str, Any] | None = None
    is_shared: bool | None = None


class SavedViewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    screen_key: str
    name: str
    params: dict[str, Any]
    is_shared: bool


# ── PPS (spec 4.4) ────────────────────────────────────────────────────────────


class PpsSpeciesTimePayload(BaseModel):
    species_id: UUID
    minutes_per_animal: Decimal = Field(ge=0, max_digits=8, decimal_places=2)


class PpsSpeciesTimeResponse(PpsSpeciesTimePayload):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    program_id: UUID


class PpsProgramCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)
    name: str = Field(min_length=1, max_length=255)
    is_active: bool = True
    #: Per-species time, which is what makes the resourcing estimate possible.
    #: The legacy model carried the field and computed nothing from it.
    species_times: list[PpsSpeciesTimePayload] = Field(default_factory=list)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class PpsProgramUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None
    species_times: list[PpsSpeciesTimePayload] | None = None


class PpsProgramResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    is_active: bool
    species_times: list[PpsSpeciesTimeResponse] = Field(default_factory=list)


class PpsLineCreate(BaseModel):
    """One programme scheduled against a study.

    ``frequencies`` are whole numbers whose meaning depends on
    ``frequency_mode``; ``domain/pps.py`` enforces the rule. The legacy model
    stored them as shared ``Float`` records and explained the rule in a tooltip.
    """

    program_id: UUID
    frequency_mode: FrequencyMode
    frequencies: list[int] = Field(min_length=1)
    time_slot_ids: list[UUID] = Field(min_length=1)
    animal_group_ids: list[UUID] = Field(min_length=1)
    sequence: int = 10
    notes: str | None = None


class PpsLineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Absent: moving a line to a different programme is a different line.
    frequency_mode: FrequencyMode | None = None
    frequencies: list[int] | None = None
    time_slot_ids: list[UUID] | None = None
    animal_group_ids: list[UUID] | None = None
    sequence: int | None = None
    notes: str | None = None

    expected_version: int | None = None


class PpsLineResponse(BaseModel):
    """One line, with its link rows flattened.

    Deliberately NOT ``from_attributes``: ``frequencies`` here is a list of
    integers, while the ORM attribute of the same name is a list of
    ``PpsLineFrequency`` rows. The controller builds this explicitly.
    """

    id: UUID
    study_id: UUID
    program_id: UUID
    frequency_mode: FrequencyMode
    sequence: int
    notes: str | None
    version: int
    #: Flattened from the link rows: a caller wants the numbers, not the join.
    frequencies: list[int] = Field(default_factory=list)
    time_slot_ids: list[UUID] = Field(default_factory=list)
    animal_group_ids: list[UUID] = Field(default_factory=list)


class PpsWorkloadLine(BaseModel):
    line_id: UUID
    program_id: UUID
    program_name: str | None
    frequency_mode: FrequencyMode
    animal_count: int
    minutes_per_animal: Decimal
    occurrences_per_week: int
    minutes_per_week: Decimal


class PpsWorkload(BaseModel):
    """Technician-minutes per week for a study's in-life programme.

    Lines pinned to specific study days do not repeat weekly and contribute
    zero; ``study_day_lines`` counts them so the figure is not read as the whole
    story.
    """

    study_id: UUID
    minutes_per_week: Decimal
    lines: list[PpsWorkloadLine] = Field(default_factory=list)
    study_day_lines: int = 0


class PpsConfirmRequest(BaseModel):
    """Confirm a programme as Study Coordinator or Study Director.

    Re-authenticates: the legacy equivalent was a boolean with no signer, no
    time and no attestation.
    """

    password: str = Field(min_length=1)
    reason: str | None = None


class PpsWithdrawRequest(BaseModel):
    reason: str = Field(min_length=1)


# ── Study attachments (spec 4.5) ──────────────────────────────────────────────


class AttachmentUpdate(BaseModel):
    """Rename or re-file. The bytes are not editable -- replacing a document
    means uploading a new version, which supersedes rather than overwrites."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    document_type_code: str | None = Field(default=None, min_length=1, max_length=64)
    reason: str | None = None


class AttachmentReview(BaseModel):
    """Record a costing review. The reviewer and date come from the request."""

    outcome_of_review: str | None = None
    costing_value: Decimal | None = Field(
        default=None, ge=0, max_digits=16, decimal_places=2
    )
    is_invoiced: bool | None = None
    date_reviewed: date | None = None


class AttachmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    study_id: UUID
    name: str
    document_type_code: str
    version_no: int
    supersedes_id: UUID | None
    is_current: bool
    mime_type: str | None
    size_bytes: int
    uploaded_by_id: UUID | None
    is_reviewed: bool
    reviewed_by_id: UUID | None
    date_reviewed: date | None
    outcome_of_review: str | None
    costing_value: Decimal | None
    is_invoiced: bool
    created_at: datetime | None = None


# ── Bulk operations (spec 9.8) ────────────────────────────────────────────────


class BulkPreviewRequest(BaseModel):
    """Ask what a batch would do. Nothing is written.

    ``params`` is per-kind: ``milestone_ids``/``study_ids`` plus ``days`` for a
    date shift, ``user_responsible_id`` for a reassignment, ``field``/``value``
    for a study update.
    """

    kind: BulkOperationKind
    params: dict[str, Any] = Field(default_factory=dict)
    #: Carried onto every audit event the apply writes, so the whole batch
    #: explains itself with one sentence rather than none.
    reason: str | None = None


class BulkPlanEntry(BaseModel):
    """One row the batch would change, with its before and after."""

    entity_type: str
    id: UUID
    study_id: UUID | None = None
    label: str | None = None
    changes: dict[str, dict[str, Any]] = Field(default_factory=dict)


class BulkOperationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: BulkOperationKind
    status: BulkOperationStatus
    params: dict[str, Any]
    plan: list[BulkPlanEntry] = Field(default_factory=list)
    #: Shared by every audit event the apply wrote. Querying the audit log by
    #: it answers "what did that bulk edit do" exactly.
    batch_id: UUID
    requested_by_id: UUID | None
    previewed_at: datetime
    applied_at: datetime | None
    applied_by_id: UUID | None
    affected_count: int
    error_message: str | None
    reason: str | None


# ── Notifications (spec 5.6) ──────────────────────────────────────────────────


class SubscriptionRequest(BaseModel):
    """Turn one kind of message on or off.

    ``study_id`` null means every study. The legacy arrangement had no opt-out:
    the only way to stop the messages was to be removed from the study.
    """

    notification_type: NotificationType
    study_id: UUID | None = None
    is_active: bool = True


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    notification_type: NotificationType
    study_id: UUID | None
    is_active: bool


class DeliveryResponse(BaseModel):
    """One message, and what happened to it.

    The legacy cron fired and forgot, so "was the study director actually told"
    had no answer and a transient mail failure looked identical to a message
    nobody was owed.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    notification_type: NotificationType
    recipient_id: UUID | None
    entity_type: str
    entity_id: UUID
    study_id: UUID | None
    subject: str
    state: DeliveryState
    attempts: int
    last_error: str | None
    sent_at: datetime | None
    created_at: datetime | None = None


class SweepRequest(BaseModel):
    """Run the milestone sweep for a given date.

    ``as_of`` is a parameter rather than today's date so the sweep is testable
    at a fixed point and reproducible — the same rule the reports follow.
    """

    as_of: date | None = None


class SweepResult(BaseModel):
    considered: int
    queued: int


# ── Data quality (spec 9.10) ──────────────────────────────────────────────────


class DataQualityCheck(BaseModel):
    """One check's answer, with the rows rather than just a count.

    "You have 14 problems" is a worse answer than a list somebody can work
    through.
    """

    code: str
    title: str
    #: "error" means a number will be wrong; "warning" means it looks untidy.
    #: A screen that shouts equally about both gets ignored.
    severity: str
    explanation: str
    count: int
    rows: list[dict[str, Any]] = Field(default_factory=list)
