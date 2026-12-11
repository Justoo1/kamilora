"""Pydantic v2 schemas for Substance Tracker.

Mirrors models.py. Update schemas are all-optional so PATCH payloads can
be applied with model_dump(exclude_unset=True) and touch only what the caller
actually sent.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import check_date_order

from .domain.custody import DeaSchedule, SubstanceKind
from .models import ReferenceDomain

# A code is a stable identifier, not prose: letters, digits, underscore, dash.
CODE_PATTERN = r"^[a-z0-9][a-z0-9_\-]*$"


def _normalise_code(value: str) -> str:
    """Codes are compared exactly, so they are normalised once, on the way in."""
    cleaned = value.strip().lower()
    if not cleaned:
        raise ValueError("code must not be blank")
    return cleaned


# ── Reference values ──────────────────────────────────────────────────────────


class ReferenceValueCreate(BaseModel):
    domain: ReferenceDomain
    code: str = Field(min_length=1, max_length=64, pattern=CODE_PATTERN)
    label: str = Field(min_length=1, max_length=255)
    sequence: int = 10
    is_active: bool = True
    #: Used today only by the ``container`` domain — see the column's own
    #: comment on ``SubstanceReferenceValue``.
    description: str | None = Field(default=None, max_length=255)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("code", mode="before")
    @classmethod
    def normalise(cls, v: str) -> str:
        return _normalise_code(v)


class ReferenceValueUpdate(BaseModel):
    """No domain and no code — both are identity, not data."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=255)
    sequence: int | None = None
    is_active: bool | None = None
    description: str | None = Field(default=None, max_length=255)
    extra: dict[str, Any] | None = None


class ReferenceValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    domain: str
    code: str
    label: str
    sequence: int
    is_active: bool
    description: str | None = None
    extra: dict[str, Any]


# ── Substances and chain of custody ───────────────────────────────────────────


class SubstanceConcentrationPayload(BaseModel):
    value: Decimal = Field(ge=0)
    unit_id: UUID


class SubstanceConcentrationResponse(SubstanceConcentrationPayload):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    substance_id: UUID


class SubstanceBase(BaseModel):
    #: Blank means auto-generate a checked, unique EAN-13 — the same thing
    #: leaving it out always did. A caller may instead supply one, trimmed and
    #: checked for uniqueness the same way the generated kind is.
    barcode: str | None = Field(default=None, max_length=32)
    #: How wide the printed label renders, as a percentage of its slot.
    barcode_print_size: int = Field(default=100, ge=1, le=100)

    name: str | None = Field(default=None, max_length=255)
    #: Controlled substances pick their name from a curated list instead, so the
    #: DEA log says the same thing every time.
    name_ref_id: UUID | None = None
    dea_schedule: DeaSchedule | None = None

    manufacturer_id: UUID | None = None
    client_id: UUID | None = None
    batch_lot_number: str | None = Field(default=None, max_length=128)
    catalog_number: str | None = Field(default=None, max_length=128)

    retested_date: date | None = None
    amount_received: Decimal | None = Field(default=None, ge=0)
    amount_received_unit_id: UUID | None = None
    substance_and_container_weight: Decimal | None = Field(default=None, ge=0)
    container_weight_unit_id: UUID | None = None

    container_id: UUID | None = None
    container_description: str | None = Field(default=None, max_length=255)
    receipt_condition_id: UUID | None = None
    storage_condition_id: UUID | None = None
    storage_location_id: UUID | None = None
    fate_id: UUID | None = None

    is_radiolabeled: bool = False
    isotope: str | None = Field(default=None, max_length=64)
    specific_activity: str | None = Field(default=None, max_length=128)
    test_article_concentration: str | None = Field(default=None, max_length=128)
    #: FKs into `maintenance`'s equipment register -- see
    #: `models.py::Substance.balance_used_equipment_id`.
    balance_used_equipment_id: UUID | None = None
    physical_characterization: str | None = None

    date_received: date | None = None
    expiration_date: date | None = None
    expiration_based_on: str | None = Field(default=None, max_length=128)
    final_disposition: date | None = None

    is_exclude_from_mss: bool = False
    comments: str | None = None


class SubstanceCreate(SubstanceBase):
    kind: SubstanceKind
    #: Storage options are a set, so they are sent as one — light protection,
    #: desiccation and a nitrogen purge are not mutually exclusive.
    storage_option_ids: list[UUID] = Field(default_factory=list)
    study_ids: list[UUID] = Field(default_factory=list)
    concentrations: list[SubstanceConcentrationPayload] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_identity(self) -> SubstanceCreate:
        """A substance has to be identifiable one way or the other."""
        if self.name is None and self.name_ref_id is None:
            raise ValueError(
                "a substance needs either a name or a name_ref_id "
                "(controlled substances use the curated list)"
            )
        return self

    @model_validator(mode="after")
    def check_dates(self) -> SubstanceCreate:
        check_date_order(
            self.date_received,
            self.expiration_date,
            start_label="Date received",
            end_label="Expiration date",
            end_field="expiration_date",
        )
        return self


class SubstanceUpdate(BaseModel):
    """PATCH payload.

    ``kind`` and ``number`` are absent: the first decides the numbering scheme
    and the custody rules, and re-numbering would orphan every document that
    already quotes it. ``barcode`` is present and re-validated for uniqueness
    the same way creation validates one — the caller is choosing to print a
    fresh label, which is on them to do.
    """

    model_config = ConfigDict(extra="forbid")

    barcode: str | None = Field(default=None, max_length=32)
    barcode_print_size: int | None = Field(default=None, ge=1, le=100)
    name: str | None = Field(default=None, max_length=255)
    name_ref_id: UUID | None = None
    dea_schedule: DeaSchedule | None = None
    manufacturer_id: UUID | None = None
    client_id: UUID | None = None
    batch_lot_number: str | None = Field(default=None, max_length=128)
    catalog_number: str | None = Field(default=None, max_length=128)
    retested_date: date | None = None
    amount_received: Decimal | None = Field(default=None, ge=0)
    amount_received_unit_id: UUID | None = None
    substance_and_container_weight: Decimal | None = Field(default=None, ge=0)
    container_weight_unit_id: UUID | None = None
    container_id: UUID | None = None
    container_description: str | None = Field(default=None, max_length=255)
    receipt_condition_id: UUID | None = None
    storage_condition_id: UUID | None = None
    storage_location_id: UUID | None = None
    fate_id: UUID | None = None
    is_radiolabeled: bool | None = None
    isotope: str | None = Field(default=None, max_length=64)
    specific_activity: str | None = Field(default=None, max_length=128)
    test_article_concentration: str | None = Field(default=None, max_length=128)
    balance_used_equipment_id: UUID | None = None
    physical_characterization: str | None = None
    date_received: date | None = None
    expiration_date: date | None = None
    expiration_based_on: str | None = Field(default=None, max_length=128)
    final_disposition: date | None = None
    is_exclude_from_mss: bool | None = None
    comments: str | None = None
    is_active: bool | None = None

    storage_option_ids: list[UUID] | None = None
    study_ids: list[UUID] | None = None

    expected_version: int | None = None


class CustodyBalanceResponse(BaseModel):
    """What the usage log says is left.

    Computed on read from the ledger, never stored. The legacy field was stored
    and its compute depended on the study link, so usage recorded before a
    substance was attached to a study was invisible to it.
    """

    amount_received: Decimal
    total_removed: Decimal
    amount_remaining: Decimal
    #: Containers currently out on the bench. The legacy log could not tell
    #: these from completed checkouts.
    open_checkouts: int
    #: More has left the container than ever entered it. Reported, not clamped:
    #: it is a real discrepancy somebody has to explain.
    is_overdrawn: bool


class StudyLookupItem(BaseModel):
    """One study in the substance forms' study picker."""

    id: UUID
    study_number: str | None = None
    title: str


class SubstanceListItem(BaseModel):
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
    is_active: bool
    version: int


class SubstanceResponse(SubstanceBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: SubstanceKind
    number: str
    barcode: str
    is_active: bool
    version: int

    storage_option_ids: list[UUID] = Field(default_factory=list)
    study_ids: list[UUID] = Field(default_factory=list)
    concentrations: list[SubstanceConcentrationResponse] = Field(default_factory=list)
    balance: CustodyBalanceResponse | None = None


class SubstanceUsageCreate(BaseModel):
    """Record a checkout.

    ``ending_weight`` and ``datetime_in`` are omitted while the container is
    still out and filled in on return, which is why they are optional here and
    why a row with neither is a distinct, reportable state.
    """

    study_id: UUID | None = None
    study_number: str | None = Field(default=None, max_length=32)
    datetime_out: datetime
    starting_weight: Decimal = Field(ge=0)
    ending_weight: Decimal | None = Field(default=None, ge=0)
    datetime_in: datetime | None = None
    #: FKs into `maintenance`'s equipment register -- see
    #: `models.py::SubstanceUsage.balance_used_equipment_id`.
    balance_used_equipment_id: UUID | None = None
    notes: str | None = None


class SubstanceUsageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    study_id: UUID | None = None
    study_number: str | None = Field(default=None, max_length=32)
    ending_weight: Decimal | None = Field(default=None, ge=0)
    datetime_in: datetime | None = None
    balance_used_equipment_id: UUID | None = None
    notes: str | None = None


class SubstanceUsageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    substance_id: UUID
    study_id: UUID | None
    study_number: str | None
    datetime_out: datetime
    starting_weight: Decimal
    ending_weight: Decimal | None
    datetime_in: datetime | None
    performed_by_user_id: UUID
    balance_used_equipment_id: UUID | None
    notes: str | None
    #: Derived, not stored: starting minus ending, and zero while still out.
    amount_removed: Decimal
    is_open: bool


class SubstanceBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)
    reason: str = Field(
        min_length=1, description="Why these records are being deleted."
    )


class SubstanceBulkDeleteResponse(BaseModel):
    deleted: int


class SubstanceLabelsPdfRequest(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)
    fmt: str = Field(default="a4", pattern="^(a4|ql800)$")


class SubstanceImportRow(BaseModel):
    """What the import does, or did, with one row of the file."""

    row: int
    #: "create" or "error" (left out; the messages say why). There is no
    #: "skip": a substance's number is server-assigned, so a row can never
    #: collide with one that already exists the way a product's reference can.
    action: str
    kind: str | None = None
    name: str | None = None
    batch_lot_number: str | None = None
    messages: list[str] = []
    #: Set once imported.
    substance_id: UUID | None = None


class SubstanceImportResult(BaseModel):
    """The preview, or the import's result — the same shape for both."""

    imported: bool
    total_rows: int
    to_create: int
    to_skip: int
    errors: int
    #: Storage/container/unit labels the file gives that match no reference
    #: value — that field is left blank on import. Listed so a typo is caught.
    unknown_reference_values: list[str] = []
    ignored_columns: list[str] = []
    rows: list[SubstanceImportRow] = []


class SubstanceLabel(BaseModel):
    """What goes on a printed label.

    The barcode is a real EAN-13 with a check digit, so a scanner can reject a
    misread instead of returning a plausible wrong substance. The legacy
    generator emitted a random string that was often not even twelve digits.
    """

    substance_id: UUID
    number: str
    name: str
    barcode: str
    barcode_is_valid: bool
    barcode_print_size: int
    batch_lot_number: str | None
    expiration_date: date | None
