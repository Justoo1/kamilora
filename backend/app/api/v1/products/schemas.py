from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.v1.test_management.models import Sex as TestSystemSex
from core.validators import MAX_INT, MAX_QUANTITY, check_date_order

from .models import (
    AttributeDisplayType,
    CostMethod,
    CreateVariantMode,
    ProductTracking,
    ProductType,
    UoMType,
)

# ── UoM ───────────────────────────────────────────────────────────────────────


ROUNDING_MESSAGE = "Rounding must be greater than zero."


def _positive(value: Decimal | None, message: str) -> Decimal | None:
    # The database refuses a rounding of zero or less, but only as a bare
    # conflict; a unit's size had no check at all, so -12 was a legal dozen.
    if value is not None and value <= 0:
        raise ValueError(message)
    return value


class UoMCategoryBaseUnit(BaseModel):
    """The reference unit a new category is created with."""

    name: str = Field(min_length=1)
    rounding: Decimal = Decimal("0.01")

    @field_validator("name")
    @classmethod
    def _named(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("The base unit needs a name.")
        return v.strip()

    @field_validator("rounding")
    @classmethod
    def _rounding_positive(cls, v: Decimal) -> Decimal:
        return _positive(v, ROUNDING_MESSAGE)


class UoMCategoryCreate(BaseModel):
    """A category and its reference unit, created together.

    Every other unit in a category is measured against its reference unit, and
    one cannot be added until it exists — so a category on its own is a dead
    end. Asking for both in one request means there is never one without the
    other, and nobody meets "record the reference unit first" after the fact.
    """

    name: str = Field(min_length=1)
    reference_uom: UoMCategoryBaseUnit

    @field_validator("name")
    @classmethod
    def _named(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("The category needs a name.")
        return v.strip()


class UoMCategoryUpdate(BaseModel):
    name: str | None = None
    active: bool | None = None


class UoMCategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    active: bool
    is_seed: bool = False


class UoMCreate(BaseModel):
    category_id: UUID
    name: str
    # Provide EITHER factor OR factor_inv (§4.15; uom_uom.py:96-108). A reference
    # UoM always resolves to factor = 1. Defaults to factor = 1 when neither given.
    factor: Decimal | None = None
    factor_inv: Decimal | None = None
    uom_type: UoMType = UoMType.reference
    rounding: Decimal = Decimal("0.01")

    @field_validator("rounding")
    @classmethod
    def _rounding_positive(cls, v: Decimal | None) -> Decimal | None:
        return _positive(v, ROUNDING_MESSAGE)

    @field_validator("factor", "factor_inv")
    @classmethod
    def _size_positive(cls, v: Decimal | None) -> Decimal | None:
        return _positive(v, "A unit's size must be greater than zero.")


class UoMUpdate(BaseModel):
    name: str | None = None
    factor: Decimal | None = None
    factor_inv: Decimal | None = None
    uom_type: UoMType | None = None
    rounding: Decimal | None = None
    active: bool | None = None

    @field_validator("rounding")
    @classmethod
    def _rounding_positive(cls, v: Decimal | None) -> Decimal | None:
        return _positive(v, ROUNDING_MESSAGE)

    @field_validator("factor", "factor_inv")
    @classmethod
    def _size_positive(cls, v: Decimal | None) -> Decimal | None:
        return _positive(v, "A unit's size must be greater than zero.")


class UoMResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    category_id: UUID
    name: str
    factor: Decimal
    factor_inv: Decimal
    rounding: Decimal
    uom_type: UoMType
    active: bool
    is_seed: bool = False


# ── Product Category ──────────────────────────────────────────────────────────


class ProductCategoryCreate(BaseModel):
    name: str
    # Omitted means "under the All root", which is what every existing caller
    # expects. An explicit `null` means "a root of its own" — the two have to
    # stay distinguishable or a second top-level category cannot be created.
    parent_id: UUID | None = None
    # The costing method products in this category start on. A default seeded
    # onto the product at creation, not a rule enforced afterwards.
    cost_method: CostMethod | None = None
    # Valuation, previously only settable from a separate screen. `true` is
    # Odoo's Automated (perpetual) — every validated movement posts. `false` is
    # Manual: stock moves, nothing posts. Turning it on backfills any account
    # left blank from the seeded chart.
    stock_valuation: bool | None = None
    stock_valuation_account_id: UUID | None = None
    stock_input_account_id: UUID | None = None
    stock_output_account_id: UUID | None = None
    stock_expense_account_id: UUID | None = None
    stock_price_difference_account_id: UUID | None = None
    # How many days ahead a batch of these products counts as "expiring soon"
    # (NAP-208). Omit or send null to inherit — from the parent category, then
    # the tenant's Inventory Settings, then the built-in 30 days.
    expiry_horizon_days: int | None = Field(default=None, ge=0, le=3650)


class ProductCategoryUpdate(BaseModel):
    name: str | None = None
    parent_id: UUID | None = None
    cost_method: CostMethod | None = None
    stock_valuation: bool | None = None
    stock_valuation_account_id: UUID | None = None
    stock_input_account_id: UUID | None = None
    stock_output_account_id: UUID | None = None
    stock_expense_account_id: UUID | None = None
    stock_price_difference_account_id: UUID | None = None
    # How many days ahead a batch of these products counts as "expiring soon"
    # (NAP-208). Omit or send null to inherit — from the parent category, then
    # the tenant's Inventory Settings, then the built-in 30 days.
    expiry_horizon_days: int | None = Field(default=None, ge=0, le=3650)


class ProductCategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    parent_id: UUID | None
    complete_name: str | None
    is_seed: bool = False
    # Computed at read time — subtree template count (§4.1, never stored).
    product_count: int = 0
    # Counted separately from `product_count`, which is a subtree total: this is
    # what Delete has to refuse on, and it is the number the message quotes.
    direct_product_count: int = 0
    child_count: int = 0
    cost_method: CostMethod = CostMethod.standard
    stock_valuation: bool = False
    stock_valuation_account_id: UUID | None = None
    stock_input_account_id: UUID | None = None
    stock_output_account_id: UUID | None = None
    stock_expense_account_id: UUID | None = None
    stock_price_difference_account_id: UUID | None = None
    # What this category itself says. None means it has not decided.
    expiry_horizon_days: int | None = None
    # What it actually resolves to once inheritance is followed. Computed at
    # read time and never stored, for the same reason the valuation screen
    # shows which account a blank field would land on: a rule described but
    # not resolved is a rule nobody can check before saving.
    effective_expiry_horizon_days: int = 30
    # Whether this category, or anything under it, holds a product tracked by
    # batch or serial. Only those can carry an expiry date, so this is what
    # tells a form whether the expiry window is worth showing at all.
    has_tracked_products: bool = False


# ── Product Attribute ─────────────────────────────────────────────────────────


class ProductAttributeValueCreate(BaseModel):
    name: str
    html_color: str | None = None
    is_custom: bool = False
    sequence: int = 0


class ProductAttributeValueUpdate(BaseModel):
    name: str | None = None
    html_color: str | None = None
    is_custom: bool | None = None
    sequence: int | None = None
    # Immutable once the value is used on any product (PROD-203b guard).
    attribute_id: UUID | None = None


class ProductAttributeValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    html_color: str | None
    is_custom: bool
    sequence: int


class ProductAttributeCreate(BaseModel):
    name: str
    display_type: AttributeDisplayType = AttributeDisplayType.radio
    create_variant: CreateVariantMode = CreateVariantMode.always
    sequence: int = 0


class ProductAttributeUpdate(BaseModel):
    name: str | None = None
    display_type: AttributeDisplayType | None = None
    # Immutable once the attribute is used on any product (PROD-203b guard).
    create_variant: CreateVariantMode | None = None
    sequence: int | None = None


class ProductAttributeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    display_type: AttributeDisplayType
    create_variant: CreateVariantMode
    sequence: int
    values: list[ProductAttributeValueResponse] = []
    # Usage is computed INCLUDING archived lines (product_attribute.py:38-46).
    is_used_on_products: bool = False
    product_tmpl_ids: list[UUID] = []


# ── Tax summary (referenced from accounting, no circular import) ──────────────


class TaxSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    amount: Decimal


# ── Attribute value summary (for variant display) ─────────────────────────────


class AttributeValueSummary(BaseModel):
    id: UUID
    attribute_name: str
    value_name: str


# ── Product Template ──────────────────────────────────────────────────────────


def _not_negative(value: Decimal | None, label: str) -> Decimal | None:
    # The bulk import refuses the same figures, so a price cannot go negative
    # by one route and not the other.
    if value is not None and value < 0:
        raise ValueError(f"{label} cannot be negative.")
    return value


class ProductTemplateCreate(BaseModel):
    # §4.2 defaults: type consu, list_price 1.0, sale/purchase True, categ
    # "All", UoM "Units". The D-1 proxy fields (standard_price, barcode,
    # default_code, volume, weight) are accepted here and re-applied to the
    # first variant after variant creation (product_template.py:414-431) —
    # they are NOT template columns. `lst_price` is a writable alias of
    # `list_price`.
    name: str
    type: ProductType = ProductType.consu
    # NAP-131: off by default, so a new product is never silently counted.
    # The product form starts it ticked (Nii, 2026-10-20) and sends it; a
    # caller that leaves it out (an integration, a script) still gets off.
    is_storable: bool = False
    tracking: ProductTracking = ProductTracking.none
    # How many units are in one batch of this product (NAP-211). Only
    # meaningful alongside `tracking = lot`; null means nobody said.
    units_per_batch: Decimal | None = Field(default=None, ge=0)
    # NAP-139: how standard_price is maintained.
    #
    # Omitted now means "whatever the category says", the way Odoo has the
    # product inherit `property_cost_method`. It defaulted to `standard` here,
    # which meant the value was never absent and the category default could
    # never be consulted. Naming it explicitly still wins.
    cost_method: CostMethod | None = None
    list_price: Decimal | None = None
    lst_price: Decimal | None = None
    sequence: int = 1
    description: str | None = None
    description_purchase: str | None = None
    description_sale: str | None = None
    uom_id: UUID | None = None
    uom_po_id: UUID | None = None
    categ_id: UUID | None = None
    sale_ok: bool = True
    purchase_ok: bool = True
    color: int | None = None
    # ── Test system intake (owned by the `test_management` module) ────────────
    # A purchasable product that IS a live animal. Off by default; the product
    # form hides species and sex until the flag is on, so a tenant that never
    # buys animals sees nothing new.
    is_test_system: bool = False
    species_id: UUID | None = None
    sex: TestSystemSex | None = None
    # ── Owned by the `pt_costing` module ──────────────────────────────────────
    # Flags this product selectable as a Cost Estimate's "Quotation Product".
    use_in_quotation: bool = False
    tax_ids: list[UUID] = []
    # Vendor prices given with the product (2026-10-20): created in the same
    # transaction, so the product and its prices are saved together or not
    # at all. product_tmpl_id on each is ignored; it is the new product.
    suppliers: list["ProductSupplierCreate"] = []
    # Proxy fields (single-variant write-through).
    default_code: str | None = None
    barcode: str | None = None
    standard_price: Decimal | None = None
    volume: float | None = None
    weight: float | None = None

    @field_validator("list_price", "lst_price")
    @classmethod
    def _price_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Sales Price")

    @field_validator("standard_price")
    @classmethod
    def _cost_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Cost")


class ProductTemplateUpdate(BaseModel):
    name: str | None = None
    type: ProductType | None = None
    is_storable: bool | None = None
    tracking: ProductTracking | None = None
    # How many units are in one batch of this product (NAP-211). Only
    # meaningful alongside `tracking = lot`; null means nobody said.
    units_per_batch: Decimal | None = Field(default=None, ge=0)
    cost_method: CostMethod | None = None
    list_price: Decimal | None = None
    lst_price: Decimal | None = None
    sequence: int | None = None
    description: str | None = None
    description_purchase: str | None = None
    description_sale: str | None = None
    uom_id: UUID | None = None
    uom_po_id: UUID | None = None
    categ_id: UUID | None = None
    sale_ok: bool | None = None
    purchase_ok: bool | None = None
    active: bool | None = None
    color: int | None = None
    tax_ids: list[UUID] | None = None
    is_test_system: bool | None = None
    species_id: UUID | None = None
    sex: TestSystemSex | None = None
    use_in_quotation: bool | None = None
    # Proxy fields — propagate to the single variant only (D-1).
    default_code: str | None = None
    barcode: str | None = None
    standard_price: Decimal | None = None
    volume: float | None = None
    weight: float | None = None

    @field_validator("list_price", "lst_price")
    @classmethod
    def _price_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Sales Price")

    @field_validator("standard_price")
    @classmethod
    def _cost_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Cost")


class ProductImportRow(BaseModel):
    """What the import does, or did, with one row of the file."""

    #: The row number in the sheet, counting the heading as row 1 — the number
    #: the person sees beside the row in Excel.
    row: int
    #: "create", "skip" (reference already exists, or repeated in the file) or
    #: "error" (left out; the messages say why).
    action: str
    name: str | None = None
    default_code: str | None = None
    category: str | None = None
    messages: list[str] = []
    #: Set once imported.
    product_id: UUID | None = None


class ProductImportResult(BaseModel):
    """The preview, or the import's result — the same shape for both, so
    what the preview promised and what the import did can be compared."""

    #: False for a preview: nothing has been written.
    imported: bool
    total_rows: int
    to_create: int
    to_skip: int
    errors: int
    #: Category names the file gives that match no category — those products go
    #: into Default. Listed so a typo is caught before the import.
    unknown_categories: list[str] = []
    #: Headings the import did not recognise, and so ignored.
    ignored_columns: list[str] = []
    rows: list[ProductImportRow] = []


class ProductTemplateGroup(BaseModel):
    """One heading of the grouped product list."""

    #: A category id, "none" for products with no category, or a product type.
    key: str
    label: str
    count: int


class ProductTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    display_name: str = ""
    type: ProductType
    # NAP-131 inventory config.
    is_storable: bool = False
    tracking: ProductTracking = ProductTracking.none
    units_per_batch: Decimal | None = None
    cost_method: CostMethod = CostMethod.standard
    list_price: Decimal
    lst_price: Decimal
    sequence: int
    description: str | None
    description_purchase: str | None
    description_sale: str | None
    uom_id: UUID
    uom_po_id: UUID
    categ_id: UUID | None
    sale_ok: bool
    purchase_ok: bool
    active: bool
    currency: str
    color: int | None
    has_configurable_attributes: bool
    taxes: list[TaxSummary] = []
    product_variant_count: int = 0
    # D-1 proxy fields (single-variant read-through; None otherwise).
    default_code: str | None = None
    # Only when there is no default_code: the preferred vendor's code for the
    # product, labelled with the vendor ("Fisher: TIP-200").
    vendor_reference: str | None = None
    barcode: str | None = None
    # None when masked (caller lacks read_cost, D-13) or >1 variant reads 0.0.
    standard_price: Decimal | None = None
    volume: float | None = None
    weight: float | None = None
    # §4.2/§7 display-only unit labels from tenant settings (never stored).
    volume_uom_name: str = "m³"
    weight_uom_name: str = "kg"
    # §4.2 — rules on the template or its variants (drives §8.5 Extra Prices).
    pricelist_item_count: int = 0
    # NAP-131: computed stock figures, always present so the product list's
    # "Quantity on Hand"/"Forecasted" columns can bind now. They read 0 until
    # NAP-132 lands quants and open moves to compute them from.
    qty_available: Decimal = Decimal("0")
    incoming_qty: Decimal = Decimal("0")
    outgoing_qty: Decimal = Decimal("0")
    virtual_available: Decimal = Decimal("0")
    # Test system intake (see ProductTemplateCreate).
    is_test_system: bool = False
    species_id: UUID | None = None
    sex: TestSystemSex | None = None
    use_in_quotation: bool = False


# ── Product Variant ───────────────────────────────────────────────────────────


class ProductVariantUpdate(BaseModel):
    # True variant fields only (D-1) — identity fields are template-side and
    # silently ignored (pydantic drops extras).
    default_code: str | None = None
    barcode: str | None = None
    active: bool | None = None
    standard_price: Decimal | None = None
    volume: float | None = None
    weight: float | None = None
    # §4.3 inverse (product.py:271-296): writing the variant's lst_price
    # subtracts price_extra and writes list_price through the TEMPLATE.
    lst_price: Decimal | None = None

    @field_validator("lst_price")
    @classmethod
    def _price_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Sales Price")

    @field_validator("standard_price")
    @classmethod
    def _cost_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Cost")


class ProductVariantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_tmpl_id: UUID
    default_code: str | None
    barcode: str | None
    active: bool
    # Masked (None) for callers lacking read_cost — D-13, wired in PROD-204b.
    standard_price: Decimal | None = None
    volume: float
    weight: float
    attribute_values: list[AttributeValueSummary] = []
    display_name: str = ""
    # §4.3 variant pricing computes (PROD-209a).
    price_extra: Decimal = Decimal("0")
    lst_price: Decimal | None = None
    # D-19 concurrency stamp: max(variant.updated_at, template.updated_at).
    updated_at: datetime | None = None
    # §4.3 — variant rules + template-wide rules (single-GET only).
    pricelist_item_count: int = 0
    # D-1: variant responses embed the template block.
    template: "ProductTemplateResponse | None" = None


# ── Attribute line management ─────────────────────────────────────────────────


class AttributeLineCreate(BaseModel):
    attribute_id: UUID
    value_ids: list[UUID]


class AttributeLineSet(BaseModel):
    """One desired line of the declarative PUT (D-6b)."""

    attribute_id: UUID
    value_ids: list[UUID]


class AttributeLinesPut(BaseModel):
    """The FULL desired attribute-line set — lines absent from the payload
    are unlinked-or-archived (§4.6)."""

    lines: list[AttributeLineSet]


class PTAVExclusionCreate(BaseModel):
    """§4.8 — PTAVs excluded by the owner PTAV. `product_tmpl_id` defaults to
    the owner's template (same-template exclusion); pass another template for
    directional cross-template (parent) exclusions. An EMPTY value set means
    the whole target template is excluded under the owner value."""

    value_ids: list[UUID] = []
    product_tmpl_id: UUID | None = None


class PTAVExclusionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_template_attribute_value_id: UUID
    product_tmpl_id: UUID
    value_ids: list[UUID] = []


class PTAVResponse(BaseModel):
    """§4.7 PTAV — read surface for the Configure Variants form (§8.3)."""

    id: UUID
    product_attribute_value_id: UUID
    name: str
    html_color: str | None = None
    is_custom: bool = False
    price_extra: Decimal
    ptav_active: bool
    exclusions: list["PTAVExclusionResponse"] = []


class PTAVUpdate(BaseModel):
    """§8.3 — only price_extra/ptav_active are editable; lifecycle is
    engine-managed (create/delete disabled)."""

    price_extra: Decimal | None = None
    ptav_active: bool | None = None


class AttributeLineResponse(BaseModel):
    id: UUID
    attribute_id: UUID
    attribute_name: str
    display_type: AttributeDisplayType
    create_variant: CreateVariantMode
    sequence: int
    active: bool
    value_ids: list[UUID] = []
    ptavs: list[PTAVResponse] = []


class ProductTemplateWithVariantsResponse(ProductTemplateResponse):
    """PROD-206b: mutation endpoints return the refreshed template together
    with its active variants."""

    variants: list[ProductVariantResponse] = []


# ── Configurator support (D-6, PROD-207a) ─────────────────────────────────────


class PossibleCombinationsResponse(BaseModel):
    """A page of the §5.2 pruning iterator — each combination is a list of
    PTAV ids in attribute-sequence order."""

    combinations: list[list[UUID]]
    offset: int
    limit: int
    has_more: bool


class VariantOnDemandCreate(BaseModel):
    """POST /products/{id}/create-variant — the combination MUST include
    no_variant PTAVs (needed for the possibility check); they are stripped
    from the created variant (§5.1 on-demand)."""

    ptav_ids: list[UUID]


class ClosestCombinationRequest(BaseModel):
    """PTAV ids to include if possible; on failure the LAST one is dropped
    first (§5.2 closest-combination) — order matters."""

    ptav_ids: list[UUID] = []


class ClosestCombinationResponse(BaseModel):
    combination: list[UUID]


# ── Product Packaging (§4.10, PROD-210a) ──────────────────────────────────────


class ProductPackagingCreate(BaseModel):
    name: str
    product_id: UUID | None = None
    qty: Decimal = Decimal("0")
    barcode: str | None = None
    sequence: int = 1


class ProductPackagingUpdate(BaseModel):
    name: str | None = None
    product_id: UUID | None = None
    qty: Decimal | None = None
    barcode: str | None = None
    sequence: int | None = None


class ProductPackagingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    sequence: int
    product_id: UUID | None
    qty: Decimal
    barcode: str | None
    # Related readonly echo of the product's UoM (§4.10).
    product_uom_id: UUID | None = None


# ── Pricelists (§4.12/§4.13, PROD-301) ────────────────────────────────────────


class PricelistCreate(BaseModel):
    name: str
    active: bool = True
    currency: str | None = None  # defaults to the tenant currency (D-3)
    sequence: int = 16
    discount_policy: str = "with_discount"
    country_codes: list[str] = []


class PricelistUpdate(BaseModel):
    name: str | None = None
    active: bool | None = None
    currency: str | None = None
    sequence: int | None = None
    discount_policy: str | None = None
    country_codes: list[str] | None = None


class PricelistResponse(BaseModel):
    id: UUID
    name: str
    active: bool
    currency: str
    sequence: int
    discount_policy: str
    country_codes: list[str] = []
    is_seed: bool = False
    item_count: int = 0


class PricelistItemCreate(BaseModel):
    applied_on: str = "3_global"
    product_tmpl_id: UUID | None = None
    product_id: UUID | None = None
    categ_id: UUID | None = None
    min_quantity: Decimal = Decimal("0")
    date_start: datetime | None = None
    date_end: datetime | None = None
    compute_price: str = "fixed"
    fixed_price: Decimal | None = None
    percent_price: float = 0.0
    base: str = "list_price"
    base_pricelist_id: UUID | None = None
    price_discount: Decimal = Decimal("0")
    price_round: Decimal = Decimal("0")
    price_surcharge: Decimal = Decimal("0")
    price_min_margin: Decimal = Decimal("0")
    price_max_margin: Decimal = Decimal("0")


class PricelistItemUpdate(BaseModel):
    applied_on: str | None = None
    product_tmpl_id: UUID | None = None
    product_id: UUID | None = None
    categ_id: UUID | None = None
    min_quantity: Decimal | None = None
    date_start: datetime | None = None
    date_end: datetime | None = None
    compute_price: str | None = None
    fixed_price: Decimal | None = None
    percent_price: float | None = None
    base: str | None = None
    base_pricelist_id: UUID | None = None
    price_discount: Decimal | None = None
    price_round: Decimal | None = None
    price_surcharge: Decimal | None = None
    price_min_margin: Decimal | None = None
    price_max_margin: Decimal | None = None
    # Items cannot be archived independently — a differing value → 422
    # (product_pricelist.py:576-577).
    active: bool | None = None


class PricelistItemResponse(BaseModel):
    id: UUID
    pricelist_id: UUID
    applied_on: str
    product_tmpl_id: UUID | None
    product_id: UUID | None
    categ_id: UUID | None
    min_quantity: Decimal
    date_start: datetime | None
    date_end: datetime | None
    compute_price: str
    fixed_price: Decimal | None
    percent_price: float
    base: str
    base_pricelist_id: UUID | None
    price_discount: Decimal
    price_round: Decimal
    price_surcharge: Decimal
    price_min_margin: Decimal
    price_max_margin: Decimal
    active: bool


# ── Pricelist report (D-20, PROD-305a) ────────────────────────────────────────


class PricelistSummary(BaseModel):
    id: UUID
    name: str
    currency: str


class PricelistReportRow(BaseModel):
    """One grid row — a template header, or a per-variant sub-row for
    multi-variant templates."""

    kind: str  # "template" | "variant"
    product_tmpl_id: UUID
    variant_id: UUID | None = None
    name: str
    prices: list[Decimal]


class PricelistReportResponse(BaseModel):
    pricelist: PricelistSummary
    columns: list[int]
    rows: list[PricelistReportRow]


# ── Pricing endpoint (D-7, PROD-303b) ─────────────────────────────────────────


class PricingEntry(BaseModel):
    """One priced product — `price` is the unit price in the requested UoM,
    expressed in the pricelist currency; `rule_id` is null when no rule
    matched (plain list price)."""

    product_id: UUID
    price: Decimal
    currency: str
    rule_id: UUID | None = None


# ── Typeahead search (D-6a, PROD-212) ─────────────────────────────────────────


class ProductSearchResult(BaseModel):
    """One typeahead row — a variant hit, or a template-only hit for
    templates with no active variants (variant_id null)."""

    variant_id: UUID | None = None
    product_tmpl_id: UUID
    display_name: str
    default_code: str | None = None
    # Only when there is no default_code: the preferred vendor's code for the
    # product, labelled with the vendor ("Fisher: TIP-200").
    vendor_reference: str | None = None
    barcode: str | None = None
    # Carried so a caller (e.g. accounting's invoice/bill line picker) can
    # prefill a free-text description on selection without a second
    # round-trip to fetch the full template.
    description: str | None = None
    description_sale: str | None = None
    description_purchase: str | None = None


# ── Product Images (D-11, foundations PROD-106 — routes wired in PROD-221) ───


class ProductImageResponse(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    url: str
    url_1024: str | None = None
    url_512: str | None = None
    url_256: str | None = None
    url_128: str | None = None
    mime_type: str
    sequence: int
    is_main: bool


# ── Product Supplierinfo (§4.11, PROD-211) ────────────────────────────────────# ── Product Supplierinfo (§4.11, PROD-211) ────────────────────────────────────


class ProductSupplierCreate(BaseModel):
    partner_id: UUID
    product_tmpl_id: UUID | None = None
    product_id: UUID | None = None
    product_name: str | None = Field(None, max_length=255)
    product_code: str | None = Field(None, max_length=64)
    sequence: int = Field(1, ge=0, le=MAX_INT)
    min_qty: Decimal = Field(Decimal("0"), ge=0, le=MAX_QUANTITY)
    price: Decimal = Decimal("0")
    currency: str | None = Field(None, max_length=3)  # the tenant currency (D-3)
    date_start: date | None = None
    date_end: date | None = None
    delay: int = Field(1, ge=0, le=MAX_INT)

    @field_validator("price")
    @classmethod
    def _price_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Vendor price")

    @model_validator(mode="after")
    def _dates_in_order(self):
        check_date_order(
            self.date_start,
            self.date_end,
            start_label="Start date",
            end_label="End date",
            end_field="date_end",
        )
        return self


class ProductSupplierUpdate(BaseModel):
    partner_id: UUID | None = None
    product_tmpl_id: UUID | None = None
    product_id: UUID | None = None
    product_name: str | None = Field(None, max_length=255)
    product_code: str | None = Field(None, max_length=64)
    sequence: int | None = Field(None, ge=0, le=MAX_INT)
    min_qty: Decimal | None = Field(None, ge=0, le=MAX_QUANTITY)
    price: Decimal | None = None
    currency: str | None = Field(None, max_length=3)
    date_start: date | None = None
    date_end: date | None = None
    delay: int | None = Field(None, ge=0, le=MAX_INT)
    # When the row was last saved, as the editor loaded it. A save over a newer
    # version is refused rather than silently overwriting someone else's edit.
    expected_updated_at: datetime | None = None

    @field_validator("price")
    @classmethod
    def _price_non_negative(cls, v: Decimal | None) -> Decimal | None:
        return _not_negative(v, "Vendor price")


class ProductSupplierResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    partner_id: UUID
    product_tmpl_id: UUID | None
    product_id: UUID | None
    product_name: str | None
    product_code: str | None
    sequence: int
    min_qty: Decimal
    price: Decimal
    currency: str
    date_start: date | None
    date_end: date | None
    delay: int
    # Related readonly echo of the template's uom_po_id (§4.11).
    product_uom: UUID | None = None
    # Sent back as expected_updated_at on an edit (ProductSupplierUpdate).
    updated_at: datetime | None = None


# ── Product Settings (§7) ──────────────────────────────────────────────────────


class ProductSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    variants_enabled: bool
    packaging_enabled: bool
    pricelists_enabled: bool
    discount_per_line_enabled: bool
    uom_enabled: bool
    pricelist_mode: str
    weight_in_lbs: bool
    volume_in_cubic_feet: bool
    digits_product_price: int
    digits_discount: int
    digits_stock_weight: int
    digits_volume: int
    digits_product_uom: int


class ProductSettingsUpdate(BaseModel):
    variants_enabled: bool | None = None
    packaging_enabled: bool | None = None
    pricelists_enabled: bool | None = None
    discount_per_line_enabled: bool | None = None
    uom_enabled: bool | None = None
    pricelist_mode: str | None = None
    weight_in_lbs: bool | None = None
    volume_in_cubic_feet: bool | None = None
    digits_product_price: int | None = None
    digits_discount: int | None = None
    digits_stock_weight: int | None = None
    digits_volume: int | None = None
    digits_product_uom: int | None = None


# ProductTemplateCreate names ProductSupplierCreate before it is defined.
ProductTemplateCreate.model_rebuild()
