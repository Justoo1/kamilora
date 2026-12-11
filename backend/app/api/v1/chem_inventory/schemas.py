"""Pydantic v2 schemas for Chemical Inventory.

Mirrors models.py. Update schemas are all-optional so PATCH payloads can be
applied with `model_dump(exclude_unset=True)` and touch only what the caller
actually sent — the service layer still refuses an explicit null on a field
the Odoo form marks required (storage condition, storage location, storage
options), since the column itself stays nullable at the database level
(§2.1 of the port spec: "Required-ness in Odoo's view is a UI rule"). Fate
was originally in that required set too but is now optional throughout.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

# ── Lookups ──────────────────────────────────────────────────────────────────


class LookupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class LookupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)


class LookupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class ContainerCreate(LookupCreate):
    description: str | None = Field(default=None, max_length=255)
    container_weight: Decimal | None = Field(default=None, ge=0)
    container_weight_unit_id: UUID | None = None


class ContainerUpdate(LookupUpdate):
    description: str | None = Field(default=None, max_length=255)
    container_weight: Decimal | None = Field(default=None, ge=0)
    container_weight_unit_id: UUID | None = None


class ContainerResponse(LookupResponse):
    description: str | None
    container_weight: Decimal | None
    container_weight_unit_id: UUID | None


class LookupBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)


class LookupBulkDeleteResponse(BaseModel):
    deleted: int


# ── Safety information (13 flags, all default false) ──────────────────────────

SAFETY_FIELDS: tuple[str, ...] = (
    "hazardous_to_health",
    "seriously_harmful",
    "environmentally_hazardous",
    "corrosive",
    "flammable",
    "gas_under_pressure",
    "explosive",
    "oxidizing",
    "toxic",
    "radioactive",
    "drug",
    "drug_precursor",
    "controlled_substance",
)


class SafetyFlags(BaseModel):
    hazardous_to_health: bool = False
    seriously_harmful: bool = False
    environmentally_hazardous: bool = False
    corrosive: bool = False
    flammable: bool = False
    gas_under_pressure: bool = False
    explosive: bool = False
    oxidizing: bool = False
    toxic: bool = False
    radioactive: bool = False
    drug: bool = False
    drug_precursor: bool = False
    controlled_substance: bool = False


# ── Chemicals ──────────────────────────────────────────────────────────────────


class ChemicalBase(SafetyFlags):
    #: Blank/omitted auto-generates a unique barcode; a caller may instead
    #: supply one. Read-only on the Odoo form — the UI never lets this change
    #: after creation, but the API does not forbid it (imports use it).
    barcode: str | None = Field(default=None, max_length=32)
    barcode_print_size: int = Field(default=100, ge=1, le=100)

    user_id: UUID | None = None
    department: str | None = Field(default=None, max_length=255)
    manufacturer_id: UUID | None = None
    client_id: UUID | None = None

    batch_lot_number: str | None = Field(default=None, max_length=128)
    date_open_start: date | None = None
    date_received: date | None = None
    expiration_date: date | None = None
    expiration_based_on: str | None = Field(default=None, max_length=128)

    amount_received: Decimal | None = Field(default=None, ge=0)
    amount_received_unit_id: UUID | None = None
    chemical_and_container_weight: Decimal | None = Field(default=None, ge=0)
    chemical_and_container_weight_unit_id: UUID | None = None
    chemical_concentration: str | None = Field(default=None, max_length=128)
    test_article_concentration: str | None = Field(default=None, max_length=128)

    #: FKs into `maintenance`'s equipment register — see
    #: `models.py::Chemical.balance_used_equipment_id`.
    balance_used_equipment_id: UUID | None = None

    physical_characterization: str | None = None
    final_disposition: date | None = None

    fate_id: UUID | None = None
    storage_condition_id: UUID | None = None
    storage_location_id: UUID | None = None
    receipt_condition_id: UUID | None = None
    container_id: UUID | None = None
    container_description: str | None = Field(default=None, max_length=255)

    comments: str | None = None
    is_exclude_from_mss: bool = False


#: Required on create per the Odoo form (§2.1), though the columns themselves
#: stay nullable — enforced by `ChemicalCreate.check_required` below, and
#: again on update in the service layer if the caller tries to null one out.
#: Fate was originally in this set too but is now optional.
_REQUIRED_ON_CREATE: tuple[str, ...] = (
    "storage_condition_id",
    "storage_location_id",
)


class ChemicalCreate(ChemicalBase):
    name: str = Field(min_length=1, max_length=255)
    storage_option_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_required(self) -> ChemicalCreate:
        missing = [f for f in _REQUIRED_ON_CREATE if getattr(self, f) is None]
        if not self.storage_option_ids:
            missing.append("storage_option_ids")
        if missing:
            raise ValueError("missing required field(s): " + ", ".join(missing))
        return self


class ChemicalUpdate(BaseModel):
    """PATCH payload.

    ``chemical_number`` is absent: re-numbering would orphan every document
    that already quotes it. ``barcode`` is present — see `ChemicalBase` — but
    the required-on-create fields and ``storage_option_ids`` are refused as
    an explicit null in the service layer, not here, since a PATCH that
    omits them entirely (leaving them unchanged) must still be valid.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    barcode: str | None = Field(default=None, max_length=32)
    barcode_print_size: int | None = Field(default=None, ge=1, le=100)

    user_id: UUID | None = None
    department: str | None = Field(default=None, max_length=255)
    manufacturer_id: UUID | None = None
    client_id: UUID | None = None

    batch_lot_number: str | None = Field(default=None, max_length=128)
    date_open_start: date | None = None
    date_received: date | None = None
    expiration_date: date | None = None
    expiration_based_on: str | None = Field(default=None, max_length=128)

    amount_received: Decimal | None = Field(default=None, ge=0)
    amount_received_unit_id: UUID | None = None
    chemical_and_container_weight: Decimal | None = Field(default=None, ge=0)
    chemical_and_container_weight_unit_id: UUID | None = None
    chemical_concentration: str | None = Field(default=None, max_length=128)
    test_article_concentration: str | None = Field(default=None, max_length=128)
    balance_used_equipment_id: UUID | None = None

    physical_characterization: str | None = None
    final_disposition: date | None = None

    fate_id: UUID | None = None
    storage_condition_id: UUID | None = None
    storage_location_id: UUID | None = None
    receipt_condition_id: UUID | None = None
    container_id: UUID | None = None
    container_description: str | None = Field(default=None, max_length=255)

    comments: str | None = None
    is_exclude_from_mss: bool | None = None
    active: bool | None = None

    storage_option_ids: list[UUID] | None = None

    hazardous_to_health: bool | None = None
    seriously_harmful: bool | None = None
    environmentally_hazardous: bool | None = None
    corrosive: bool | None = None
    flammable: bool | None = None
    gas_under_pressure: bool | None = None
    explosive: bool | None = None
    oxidizing: bool | None = None
    toxic: bool | None = None
    radioactive: bool | None = None
    drug: bool | None = None
    drug_precursor: bool | None = None
    controlled_substance: bool | None = None

    expected_version: int | None = None


class ChemicalListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chemical_number: str
    name: str
    barcode: str
    date_open_start: date | None
    date_received: date | None
    department: str | None
    active: bool
    version: int
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def entered_date(self) -> str:
        """ "Entered Date" — Odoo's `DD-Mon-YY` reading of `created_at`,
        derived rather than stored (§2.1)."""
        return self.created_at.strftime("%d-%b-%y")


class ChemicalResponse(ChemicalBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    chemical_number: str
    barcode: str
    active: bool
    version: int
    created_at: datetime

    storage_option_ids: list[UUID] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def entered_date(self) -> str:
        return self.created_at.strftime("%d-%b-%y")


class ChemicalBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)


class ChemicalBulkDeleteResponse(BaseModel):
    deleted: int


class ChemicalLabelsPdfRequest(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)
    fmt: str = Field(default="a4", pattern="^(a4|ql800)$")


# ── Bulk import ───────────────────────────────────────────────────────────────


class ChemicalImportRow(BaseModel):
    row: int
    #: "create" or "error" — a chemical's number and barcode are both
    #: server-assigned when left blank, so there is no "skip" case.
    action: str
    name: str | None = None
    messages: list[str] = []
    chemical_id: UUID | None = None


class ChemicalImportResult(BaseModel):
    imported: bool
    total_rows: int
    to_create: int
    errors: int
    unknown_lookup_values: list[str] = []
    ignored_columns: list[str] = []
    rows: list[ChemicalImportRow] = []
