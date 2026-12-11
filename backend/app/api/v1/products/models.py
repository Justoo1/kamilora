import enum
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.registry import register_chatter_model

# The `test_management` module owns the three test-system columns on
# ProductTemplate below; importing its enum keeps one definition of "sex"
# rather than a second that can drift. One-way: test_management imports
# nothing from products.
from api.v1.test_management.models import Sex as TestSystemSex
from core.model import Base, BaseModel

# ── Enumerations ──────────────────────────────────────────────────────────────


class ProductType(str, enum.Enum):
    """§4.2 — extensible enum. Base `product` knows only consu|service;
    `storable` belongs to the stock module and is NOT ported (the scaffold's
    consumable|storable|service set was a deviation, fixed in PROD-204a).
    """

    consu = "consu"
    service = "service"


class ProductTracking(str, enum.Enum):
    """How precisely inventory is counted for a storable product (NAP-131).

    This is *granularity*, not an on/off switch — ``is_storable`` is what
    decides whether stock is tracked at all. ``none`` means "By Quantity" in
    the UI: we know how many are on hand, not which individual ones.

    ``lot`` and ``serial`` are modelled and stored so the column never needs a
    migration later, but both currently behave exactly like ``none`` — their
    flows are deferred past this epic.
    """

    none = "none"
    lot = "lot"
    serial = "serial"


class CostMethod(str, enum.Enum):
    """How a product's unit cost is arrived at (NAP-139).

    ``standard`` — a fixed cost a human sets and only a human changes.
    ``average``  — a moving weighted average, recomputed on each receipt.

    Either way the number itself lives in ``ProductVariant.standard_price``;
    this only says who is allowed to write it. That's why "the current average
    cost" needs no new column — it *is* standard_price, maintained differently.

    FIFO is deliberately absent: it needs per-layer costing (each receipt kept
    as its own valued layer, consumed oldest-first), and this model carries one
    cost per variant. Adding the enum value without the layers would be a lie.
    """

    standard = "standard"
    average = "average"


class UoMType(str, enum.Enum):
    reference = "reference"
    bigger = "bigger"
    smaller = "smaller"


class AttributeDisplayType(str, enum.Enum):
    radio = "radio"
    select = "select"
    color = "color"


class CreateVariantMode(str, enum.Enum):
    """Variants Creation Mode (§4.4, product_attribute.py:20-29).

    - always: all variants materialize as soon as the attribute is on a product
    - dynamic: variants are created on demand (e.g. from a sales order)
    - no_variant: the attribute never contributes to variants

    Immutable once the attribute is used on any product (enforced in PROD-203b).
    """

    always = "always"
    dynamic = "dynamic"
    no_variant = "no_variant"


class DiscountPolicy(str, enum.Enum):
    """§4.12 — ported as DATA only; consumed by the future sales module."""

    with_discount = "with_discount"
    without_discount = "without_discount"


class PricelistAppliedOn(str, enum.Enum):
    """§4.13 — prefixed so ASC sort = most specific first. Members are
    DECLARED in ascending order so the native Postgres enum sorts the same
    way as the value strings (§5.3 step 2 relies on it)."""

    product_variant = "0_product_variant"
    product = "1_product"
    product_category = "2_product_category"
    global_ = "3_global"


class PricelistComputePrice(str, enum.Enum):
    fixed = "fixed"
    percentage = "percentage"
    formula = "formula"


class PricelistBase(str, enum.Enum):
    list_price = "list_price"
    standard_price = "standard_price"
    pricelist = "pricelist"


# ── Association tables ────────────────────────────────────────────────────────

product_template_taxes = Table(
    "product_template_taxes",
    Base.metadata,
    Column(
        "template_id",
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tax_id",
        UUID(as_uuid=True),
        ForeignKey("taxes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

# PTAL.value_ids m2m — the value side is RESTRICT (§4.6): a raw attribute
# value on a line cannot be hard-deleted out from under it.
product_template_attr_line_values = Table(
    "product_template_attr_line_values",
    Base.metadata,
    Column(
        "line_id",
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_lines.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "value_id",
        UUID(as_uuid=True),
        ForeignKey("product_attribute_values.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
)

# NOTE: the scaffold's raw-value m2m (product_variant_attribute_values) was
# retired in PROD-206a — variants carry PTAVs via product_variant_combination.


# ── UoM ───────────────────────────────────────────────────────────────────────


class UoMCategory(BaseModel):
    __tablename__ = "uom_categories"

    # Tenant-scoped: company_id is NOT NULL (override BaseModel's nullable default).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(100), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    # Seeded/system categories (Unit, Weight, Working Time) are undeletable —
    # archive instead (uom_uom.py:14-20, 110-121).
    is_seed = Column(Boolean, nullable=False, default=False)

    uoms = relationship("UoM", back_populates="category", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_uom_category_name_per_company"),
    )


class UoM(BaseModel):
    __tablename__ = "uoms"

    # Tenant-scoped: company_id is NOT NULL (override BaseModel's nullable default).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uom_categories.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(100), nullable=False)
    # factor: UNCONSTRAINED-precision NUMERIC — NOT Numeric(18,6). §4.15 / D-9.
    # `1 reference unit = factor * this unit` (smaller units > 1, bigger < 1).
    # 1/12 truncated at 6 dp makes 1 Dozen convert to 12.000048 Units → rounds
    # UP to 13 (regression pinned by modules/uom/tests/test_uom.py:27-38).
    # Do NOT "fix" this to Numeric(18,6).
    factor = Column(Numeric, nullable=False, default=Decimal("1.0"))
    # rounding: deliberately Numeric(18,6) (accepted deviation, PROD-101a). The
    # source declares it digits=0 like factor, but every seeded rounding
    # (0.01/0.5/1.0) fits in 6 dp and no precision-sensitive test depends on it
    # (unlike factor). Do NOT "fix" this either direction.
    rounding = Column(Numeric(18, 6), nullable=False, default=Decimal("0.01"))
    uom_type = Column(String(20), nullable=False, default="reference")
    active = Column(Boolean, nullable=False, default=True, index=True)
    # Seeded rows are undeletable (archive instead) — uom_uom.py:110-121.
    is_seed = Column(Boolean, nullable=False, default=False)

    category = relationship("UoMCategory", back_populates="uoms")

    @property
    def factor_inv(self) -> Decimal:
        """How many reference units this UoM equals (1 / factor)."""
        return (Decimal(1) / self.factor) if self.factor else Decimal(0)

    __table_args__ = (
        Index("ix_uoms_category_id", "category_id"),
        CheckConstraint("factor != 0", name="ck_uom_factor_nonzero"),
        CheckConstraint("rounding > 0", name="ck_uom_rounding_positive"),
        CheckConstraint(
            "(uom_type = 'reference' AND factor = 1.0) OR (uom_type != 'reference')",
            name="ck_uom_reference_factor_one",
        ),
        # Exactly one ACTIVE reference UoM per category (uom_uom.py:66-94).
        Index(
            "uq_uom_active_reference_per_category",
            "company_id",
            "category_id",
            unique=True,
            postgresql_where=text("uom_type = 'reference' AND active = true"),
        ),
    )


# ── Product Category ──────────────────────────────────────────────────────────


class ProductCategory(BaseModel):
    __tablename__ = "product_categories"

    # Tenant-scoped: company_id is NOT NULL (override BaseModel's nullable default,
    # D-2 — Odoo's company-shared categories collapse to per-tenant rows).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False, index=True)
    # Odoo uses ondelete='cascade' on parent_id (product.py:30) — deleting a
    # parent removes its subtree. Was SET NULL in the scaffold; corrected here.
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="CASCADE"),
        nullable=True,
    )
    # Stored, recomputed on name/parent_id write ("Parent / Child"), §4.1.
    complete_name = Column(String(512), nullable=True)
    # The seeded "All" root is the default generic category — undeletable
    # (product.py:64-68). Flagged like the uom seed (archive/guard, not delete).
    is_seed = Column(Boolean, nullable=False, default=False)

    # ── Stock valuation (NAP-139) ─────────────────────────────────────────────
    # Odoo's placement: the accounts hang off the *category*, so one setting
    # covers a whole family of products rather than being retyped per item.
    #
    # OFF by default, and that is the safety property this story rests on: a
    # tenant that never touches this screen must behave byte-for-byte as it did
    # before. Nothing reads these columns until NAP-140 starts posting.
    stock_valuation = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # All four are nullable and ON DELETE SET NULL: archiving or removing an
    # account must not take the category's other settings with it. NAP-140
    # refuses to post when a required account is missing rather than guessing.
    stock_valuation_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    stock_input_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    stock_output_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    stock_expense_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    # NAP-141 — where the gap between a bill's price and the cost the receipt
    # capitalised goes. Booking it here rather than against stock valuation is
    # what stops a late bill retroactively rewriting the value of goods that
    # may already have been sold.
    stock_price_difference_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )

    # The costing method new products in this category start on.
    #
    # Odoo keeps `property_cost_method` on the category and the product inherits
    # it; ours stayed on the product, which meant every new product was set by
    # hand and a category could hold a mix of standard and average items with
    # nothing saying that was wrong.
    #
    # A DEFAULT, not a constraint: it seeds the product at creation and the
    # product may still differ afterwards. Making it authoritative would mean
    # re-costing every product in a category the moment someone changed a
    # dropdown, which is a stock revaluation, not a settings edit.
    cost_method = Column(
        Enum(CostMethod, name="cost_method_enum", native_enum=True),
        nullable=False,
        default=CostMethod.standard,
        server_default=text("'standard'"),
    )

    # ── Expiry warning horizon (NAP-208) ──────────────────────────────────────
    # How many days ahead a batch of these products counts as "expiring soon",
    # for the daily digest and the overview card. Reagents want 30 days; a box
    # of gloves wants six months, and one number for both is late in one
    # direction and noise in the other.
    #
    # NULL is the whole design: it means "not my decision", so the value is
    # inherited from the parent category, then from the tenant's Inventory
    # Settings, then from the built-in 30. That is what lets every existing
    # tenant keep behaving exactly as it did — nobody has filled anything in,
    # so everything still resolves to 30.
    expiry_horizon_days = Column(Integer, nullable=True)

    parent = relationship(
        "ProductCategory", remote_side="ProductCategory.id", back_populates="children"
    )
    children = relationship(
        "ProductCategory",
        back_populates="parent",
        foreign_keys=[parent_id],
        passive_deletes=True,
    )


# ── Product Attribute ─────────────────────────────────────────────────────────


class ProductAttribute(BaseModel):
    __tablename__ = "product_attributes"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    # Odoo _order = 'sequence, id' (product_attribute.py:14).
    sequence = Column(Integer, nullable=False, default=0, index=True)
    create_variant = Column(
        Enum(CreateVariantMode, name="attr_create_variant_enum", native_enum=True),
        nullable=False,
        default=CreateVariantMode.always,
    )
    display_type = Column(
        Enum(AttributeDisplayType, name="attr_display_enum", native_enum=True),
        nullable=False,
        default=AttributeDisplayType.radio,
    )
    # NOTE: no `active` column — product.attribute has no archive lifecycle in
    # Odoo (§4.4); the scaffold's `active` was dropped in the PROD-203a reshape.

    values = relationship(
        "ProductAttributeValue",
        back_populates="attribute",
        cascade="all, delete-orphan",
        order_by="ProductAttributeValue.sequence",
    )


class ProductAttributeValue(BaseModel):
    __tablename__ = "product_attribute_values"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    attribute_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_attributes.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    # Odoo _order = 'attribute_id, sequence, id' (product_attribute.py:89).
    sequence = Column(Integer, nullable=False, default=0, index=True)
    # "Allow users to input custom values for this attribute value" (§4.5).
    is_custom = Column(Boolean, nullable=False, default=False)
    # HTML color index (e.g. #ff0000) for the 'color' display type (§4.5).
    html_color = Column(String(32), nullable=True)

    attribute = relationship("ProductAttribute", back_populates="values")

    __table_args__ = (
        Index("ix_product_attr_values_attribute_id", "attribute_id"),
        # "You cannot create two values with the same name for the same
        # attribute." (product_attribute.py:107-109) — per tenant via the
        # tenant-scoped attribute.
        UniqueConstraint(
            "attribute_id", "name", name="uq_attr_value_name_per_attribute"
        ),
    )


# ── Product Template ──────────────────────────────────────────────────────────


class ProductTemplate(BaseModel):
    """§4.2 — the catalog-level product. The six single-variant proxy fields
    (standard_price, volume, weight, default_code, barcode, packaging) are NOT
    columns here — they live on the variant and read/write through the D-1
    service-layer proxy (PROD-204b) when ``product_variant_count == 1``.
    """

    __tablename__ = "product_templates"
    __chatter_model__ = "product.template"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, default=1)
    description = Column(Text, nullable=True)
    description_purchase = Column(Text, nullable=True)
    description_sale = Column(Text, nullable=True)
    type = Column(
        Enum(ProductType, name="product_type_enum", native_enum=True),
        nullable=False,
        default=ProductType.consu,
    )
    # ── Inventory (NAP-131, ported from stock/models/product.py) ──────────────
    # `is_storable` is Odoo 18's "Track Inventory" checkbox and the single gate
    # that decides whether a product gets stock quants at all. A Goods product
    # with it OFF is still stocked, just never counted — screws in a drawer.
    # Only non-service products may turn it on (enforced in the service layer).
    is_storable = Column(Boolean, nullable=False, default=False)
    # How standard_price is maintained (NAP-139). Defaults to `standard`, which
    # is exactly today's behaviour — a cost nobody recalculates.
    cost_method = Column(
        Enum(CostMethod, name="cost_method_enum", native_enum=True),
        nullable=False,
        default=CostMethod.standard,
        server_default=CostMethod.standard.value,
    )
    # Counting granularity for a storable product; see ProductTracking.
    tracking = Column(
        Enum(ProductTracking, name="product_tracking_enum", native_enum=True),
        nullable=False,
        default=ProductTracking.none,
    )

    # How many units are in one batch of this product (NAP-211). A reagent
    # arrives 500 to a box; the box is what the supplier ships and what the
    # shelf holds, and the figure lets 4997 read back as "9 batches + 497".
    #
    # One number on the product, not a list of named packs. A product tracked
    # by batches comes one way — that is what tracking by batch means — and a
    # list would be somewhere for two answers to disagree.
    #
    # Nullable, and null means "nobody said". Only meaningful alongside
    # `tracking = lot`, and the form only offers it there, but the column is
    # not conditional: a product that stops being batch-tracked keeps the
    # number rather than losing it silently on the way through.
    units_per_batch = Column(Numeric(18, 6), nullable=True)

    # D-14 numerics: Numeric(18,6), default 1.0 (product_template.py list_price).
    list_price = Column(Numeric(18, 6), nullable=False, default=Decimal("1.0"))
    sale_ok = Column(Boolean, nullable=False, default=True)
    purchase_ok = Column(Boolean, nullable=False, default=True)
    active = Column(Boolean, nullable=False, default=True)
    # CHAR(3) currency code; defaults to the tenant currency (D-3 — USD-only
    # seed today, multi-currency schema).
    currency = Column(String(3), nullable=False, default="USD")
    color = Column(Integer, nullable=True)
    # Stored computed — recomputed by the §5.1 variant engine (PROD-206a):
    # True iff any dynamic attribute OR any line with ≥2 values.
    has_configurable_attributes = Column(Boolean, nullable=False, default=False)

    categ_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    uom_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Required; must share UoM category with uom_id (service check, PROD-204b).
    uom_po_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # ── Test system intake (Odoo test_management_system/models/product.py) ────
    # Owned by the `test_management` module, not by products. A purchasable
    # product flagged here is a live animal, and its PO line grows a "create
    # test systems" action that mints one colony record per unit received.
    #
    # They live on the TEMPLATE, as in Odoo, and are read through the variant
    # (`line.product.template.is_test_system`) — a PO line references a
    # variant, and species and sex are catalog facts, not per-variant ones.
    #
    # OFF by default and read by nothing unless set, so a tenant that never
    # buys animals sees no change: the product form hides all three until the
    # flag is on.
    is_test_system = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Shares the `tms_sex` Postgres type rather than declaring a parallel one:
    # two enums meaning the same thing is how they drift apart.
    sex = Column(Enum(TestSystemSex, name="tms_sex", native_enum=True), nullable=True)

    # Owned by the `pt_costing` module, not by products — same cross-module
    # flag shape as `is_test_system` above. A Cost Estimate's "Quotation
    # Product" picker filters to products with this on; nothing else reads it.
    # OFF by default so an existing catalogue does not silently become quote-
    # able the day this module ships.
    use_in_quotation = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Relationships
    category = relationship("ProductCategory", foreign_keys=[categ_id])
    uom = relationship("UoM", foreign_keys=[uom_id])
    uom_po = relationship("UoM", foreign_keys=[uom_po_id])
    # D-22: product↔tax m2m kept (documented deviation from §4.2 — Odoo's
    # taxes_id arrives via the account module; the sales module depends on it).
    taxes = relationship(
        "Tax",
        secondary=product_template_taxes,
        lazy="selectin",
    )
    attribute_lines = relationship(
        "ProductTemplateAttributeLine",
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="ProductTemplateAttributeLine.sequence",
    )
    variants = relationship(
        "ProductVariant",
        back_populates="template",
        cascade="all, delete-orphan",
    )
    # Images are linked via ProductImage.owner_type/owner_id (D-11 abstraction),
    # not a FK relationship — so the image service stays decoupled from the
    # catalog tables (which get their fidelity rework in the catalog phase).

    species = relationship("Species", foreign_keys=[species_id])

    __table_args__ = (
        Index("ix_product_templates_active", "active"),
        Index("ix_product_templates_type", "type"),
    )


class ProductTemplateAttributeLine(BaseModel):
    """PTAL (§4.6) — one attribute on one template with its selected values.
    Archived (active=False) lines keep their identity so re-adding the same
    attribute REACTIVATES the exact rows (product_attribute.py:201-235).
    product_tmpl_id/attribute_id are immutable after create (service-enforced).
    """

    __tablename__ = "product_template_attribute_lines"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    active = Column(Boolean, nullable=False, default=True)
    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    attribute_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_attributes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=0)

    template = relationship("ProductTemplate", back_populates="attribute_lines")
    attribute = relationship("ProductAttribute")
    values = relationship(
        "ProductAttributeValue",
        secondary=product_template_attr_line_values,
        lazy="selectin",
    )
    product_template_value_ids = relationship(
        "ProductTemplateAttributeValue",
        back_populates="attribute_line",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "product_tmpl_id", "attribute_id", name="uq_template_attribute_line"
        ),
        Index("ix_pt_attr_lines_product_tmpl_id", "product_tmpl_id"),
    )


# PTAV ↔ variant junction (§4.7): the PTAV side is RESTRICT — a PTAV
# materialized on any variant cannot be hard-deleted (archive instead).
product_variant_combination = Table(
    "product_variant_combination",
    Base.metadata,
    Column(
        "product_product_id",
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "product_template_attribute_value_id",
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_values.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
)

# Exclusion.value_ids m2m — PTAVs (of the same template) excluded by the owner.
product_template_attribute_exclusion_values = Table(
    "product_template_attribute_exclusion_values",
    Base.metadata,
    Column(
        "exclusion_id",
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_exclusions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "product_template_attribute_value_id",
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_values.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ProductTemplateAttributeValue(BaseModel):
    """PTAV (§4.7) — the per-template materialization of an attribute value,
    carrying price_extra and its own lifecycle flag. Deliberately named
    ``ptav_active`` (NOT ``active``) so Odoo's active_test machinery has no
    accidental analogue. product_attribute_value_id / attribute_line_id /
    product_tmpl_id / attribute_id are immutable after create (service-
    enforced); the related product_tmpl_id/attribute_id are stored + indexed.
    """

    __tablename__ = "product_template_attribute_values"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    ptav_active = Column(Boolean, nullable=False, default=True)
    product_attribute_value_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_attribute_values.id", ondelete="CASCADE"),
        nullable=False,
    )
    attribute_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    price_extra = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Related stored fields (denormalized from the line, §4.7).
    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attribute_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_attributes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    attribute_line = relationship(
        "ProductTemplateAttributeLine", back_populates="product_template_value_ids"
    )
    # selectin: the §5.2 iterator and response builders touch these on every
    # PTAV — per-row lazy loads blow the 0.5s §14 budget on 10×50 templates.
    product_attribute_value = relationship("ProductAttributeValue", lazy="selectin")
    attribute = relationship(
        "ProductAttribute", foreign_keys=[attribute_id], lazy="selectin"
    )
    # Exclusions OWNED by this PTAV (§4.7 exclude_for) — writing them triggers
    # variant regeneration (PROD-206b endpoint).
    exclude_for = relationship(
        "ProductTemplateAttributeExclusion",
        back_populates="owner_ptav",
        foreign_keys="ProductTemplateAttributeExclusion.product_template_attribute_value_id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        # One PTAV per (line, value) — §4.7.
        UniqueConstraint(
            "attribute_line_id",
            "product_attribute_value_id",
            name="uq_ptav_line_value",
        ),
    )


class ProductTemplateAttributeExclusion(BaseModel):
    """§4.8 — 'PTAV X excludes PTAVs Y on template T'. Same-template
    exclusions are symmetric at evaluation time (§5.2); cross-template
    (parent) exclusions are directional.
    """

    __tablename__ = "product_template_attribute_exclusions"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    product_template_attribute_value_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_values.id", ondelete="CASCADE"),
        nullable=True,
    )
    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    owner_ptav = relationship(
        "ProductTemplateAttributeValue",
        back_populates="exclude_for",
        foreign_keys=[product_template_attribute_value_id],
    )
    value_ids = relationship(
        "ProductTemplateAttributeValue",
        secondary=product_template_attribute_exclusion_values,
        lazy="selectin",
    )


class ProductAttributeCustomValue(BaseModel):
    """§4.9 — a user-entered custom value for an ``is_custom`` PTAV. Consumers
    arrive with the sale configurator; storage only for now.
    """

    __tablename__ = "product_attribute_custom_values"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    custom_product_template_attribute_value_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_template_attribute_values.id", ondelete="RESTRICT"),
        nullable=False,
    )
    custom_value = Column(String(255), nullable=True)

    custom_ptav = relationship("ProductTemplateAttributeValue")


# ── Product Variant ───────────────────────────────────────────────────────────


class ProductVariant(BaseModel):
    """§4.3 — the sellable unit. Carries the D-1 proxy source columns
    (default_code, barcode, standard_price, volume, weight); identity fields
    are template-side and readonly here.
    """

    __tablename__ = "product_variants"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    default_code = Column(String(64), nullable=True, index=True)
    barcode = Column(String(64), nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    # Cost (D-13: read_cost/update_cost gate visibility at the service layer).
    standard_price = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Deliberate numeric deviation (§4.3 / D-14 exception #2 after uoms.factor):
    # Odoo declares volume/weight as float — kept float, NOT Numeric(18,6).
    volume = Column(Float, nullable=False, default=0.0)
    weight = Column(Float, nullable=False, default=0.0)
    # Comma-joined sorted value ids — the D-4 indexed combination key.
    combination_indices = Column(String(512), nullable=True, index=True)

    template = relationship("ProductTemplate", back_populates="variants")
    # §4.7: the variant's combination — PTAVs via product_variant_combination.
    # Written from the variant side ONLY (product_attribute.py:443-455); the
    # §5.1 engine keeps combination_indices in lockstep.
    product_template_attribute_values = relationship(
        "ProductTemplateAttributeValue",
        secondary=product_variant_combination,
        lazy="selectin",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_product_variants_product_tmpl_id", "product_tmpl_id"),
        # "A barcode can only be assigned to one product!" (§4.3) — per tenant
        # (D-2 collapse of Odoo's global constraint). NULLs exempt.
        UniqueConstraint("company_id", "barcode", name="uq_variant_barcode_per_tenant"),
        # D-4: at most one ACTIVE variant per combination; archived duplicates
        # allowed (regeneration reactivates instead of recreating).
        Index(
            "uq_variant_active_combination",
            "product_tmpl_id",
            "combination_indices",
            unique=True,
            postgresql_where=text("active = true"),
        ),
    )


# ── Product Packaging (§4.10, PROD-210a) ─────────────────────────────────────


class ProductPackaging(BaseModel):
    """§4.10 — per-variant packaging config. `product_uom_id` is a related
    readonly echo of the product's UoM (service-computed, not a column).
    Odoo's m2o default is SET NULL; deviation: CASCADE — packaging is an
    owned child of the variant, so it never blocks D-5 variant deletion
    (CASCADE FKs are excluded from the reference registry) and no orphan
    rows survive. `check_company` collapses per D-2.
    """

    __tablename__ = "product_packagings"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    # First in the sequence is the default packaging (§4.10).
    sequence = Column(Integer, nullable=False, default=1)
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    qty = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # copy=False — never duplicated (§4.10).
    barcode = Column(String(64), nullable=True)

    product = relationship("ProductVariant")


# ── Product Supplierinfo (§4.11, PROD-211a) ──────────────────────────────────


class ProductSupplier(BaseModel):
    """§4.11 — vendor pricelist line (`product.supplierinfo`), with Odoo's
    `name` m2o renamed to `partner_id` (D-16). Model order is
    `sequence, min_qty DESC, price, id` (query-side). `product_uom` is a
    related readonly echo of the template's `uom_po_id` — min_qty/price are
    expressed in that UoM. Validity window uses DATEs (contrast pricelist
    items' datetimes). Deviation: `product_id` is CASCADE — Odoo's SET NULL
    would silently turn a variant-specific line into a template-level one
    when the variant is deleted; the line is owned config, so it goes with
    its variant (and never blocks D-5 deletion).
    """

    __tablename__ = "product_suppliers"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # The vendor (D-16 rename of Odoo's `name`).
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_name = Column(String(255), nullable=True)
    product_code = Column(String(64), nullable=True)
    sequence = Column(Integer, nullable=False, default=1)
    min_qty = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    price = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # CHAR(3) code referencing the currency master (D-3).
    currency = Column(String(3), nullable=False, default="USD")
    date_start = Column(Date, nullable=True)
    date_end = Column(Date, nullable=True)
    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=True,
    )
    delay = Column(Integer, nullable=False, default=1)

    partner = relationship("Partner", foreign_keys=[partner_id], lazy="joined")
    template = relationship("ProductTemplate", foreign_keys=[product_tmpl_id])
    product = relationship("ProductVariant", foreign_keys=[product_id])


# ── Pricelists (§4.12/§4.13, PROD-301a) ───────────────────────────────────────

# Per-country m2m (D-15): partners carry a country field but no country-group
# entity, so pricelist targeting is per ISO 3166-1 alpha-2 code.
pricelist_countries = Table(
    "pricelist_countries",
    Base.metadata,
    Column(
        "pricelist_id",
        UUID(as_uuid=True),
        ForeignKey("pricelists.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("country_code", String(2), primary_key=True),
    Column(
        "company_id",
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
    ),
)


class Pricelist(BaseModel):
    """§4.12 — customer pricelist. The Odoo display string "Name (Currency)"
    is presentation, rebuilt client-side (never stored)."""

    __tablename__ = "pricelists"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    # CHAR(3) code referencing the currency master (D-3); ALL computed prices
    # come back in this currency (§5.3 step 6).
    currency = Column(String(3), nullable=False, default="USD")
    # Lowest sequence wins every "first pricelist" fallback (§4.12, §5.5).
    sequence = Column(Integer, nullable=False, default=16)
    discount_policy = Column(
        Enum(DiscountPolicy, name="pricelist_discount_policy_enum", native_enum=True),
        nullable=False,
        default=DiscountPolicy.with_discount,
    )
    # The seeded per-tenant "Public Pricelist" (§4.12).
    is_seed = Column(Boolean, nullable=False, default=False)

    items = relationship(
        "PricelistItem",
        back_populates="pricelist",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="PricelistItem.pricelist_id",
    )

    __table_args__ = (Index("ix_pricelists_sequence", "sequence"),)


class PricelistItem(BaseModel):
    """§4.13 — one pricing rule. `_order = applied_on, min_quantity DESC,
    categ DESC, id DESC` IS the §5.3 algorithm (the engine reproduces it
    query-side; category depth uses the complete_name proxy). `active` is
    RELATED to pricelist.active (stored) — items cannot be archived
    independently (service-enforced 422)."""

    __tablename__ = "pricelist_items"

    # Tenant-scoped: company_id is NOT NULL (D-2).
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    pricelist_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pricelists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    applied_on = Column(
        Enum(
            PricelistAppliedOn,
            name="pricelist_applied_on_enum",
            native_enum=True,
            values_callable=lambda obj: [e.value for e in obj],
        ),
        nullable=False,
        default=PricelistAppliedOn.global_,
    )
    product_tmpl_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_templates.id", ondelete="CASCADE"),
        nullable=True,
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=True,
    )
    categ_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="CASCADE"),
        nullable=True,
    )
    # Compared in the product's DEFAULT UoM (§5.3 steps 3-4).
    min_quantity = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # DATETIME windows, inclusive both ends — hour precision pinned
    # (contrast supplierinfo's dates, §4.11).
    date_start = Column(DateTime(timezone=True), nullable=True)
    date_end = Column(DateTime(timezone=True), nullable=True)
    compute_price = Column(
        Enum(
            PricelistComputePrice,
            name="pricelist_compute_price_enum",
            native_enum=True,
        ),
        nullable=False,
        default=PricelistComputePrice.fixed,
        index=True,
    )
    # Expressed in the product's default UoM, converted to the requested one.
    fixed_price = Column(Numeric(18, 6), nullable=True)
    percent_price = Column(Float, nullable=False, default=0.0)
    base = Column(
        Enum(PricelistBase, name="pricelist_base_enum", native_enum=True),
        nullable=False,
        default=PricelistBase.list_price,
    )
    base_pricelist_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pricelists.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Per source: Numeric(16,2) — D-14 exception (§4.13).
    price_discount = Column(Numeric(16, 2), nullable=False, default=Decimal("0"))
    price_round = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    price_surcharge = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    price_min_margin = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    price_max_margin = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Related pricelist.active, stored (§4.13).
    active = Column(Boolean, nullable=False, default=True)

    pricelist = relationship(
        "Pricelist", back_populates="items", foreign_keys=[pricelist_id]
    )
    base_pricelist = relationship("Pricelist", foreign_keys=[base_pricelist_id])
    template = relationship("ProductTemplate", foreign_keys=[product_tmpl_id])
    product = relationship("ProductVariant", foreign_keys=[product_id])
    category = relationship("ProductCategory", foreign_keys=[categ_id])

    __table_args__ = (
        # A rule may not chain to its OWN parent pricelist
        # (product_pricelist.py:454-458); deeper cycles are caught at compute
        # time (D-8).
        CheckConstraint(
            "base_pricelist_id IS NULL OR base_pricelist_id != pricelist_id",
            name="ck_pricelist_item_not_self_base",
        ),
        # UNCONDITIONAL min ≤ max (product_pricelist.py:460-464).
        CheckConstraint(
            "price_min_margin <= price_max_margin",
            name="ck_pricelist_item_margin",
        ),
    )


# ── Product Image ─────────────────────────────────────────────────────────────


class ProductImage(BaseModel):
    __tablename__ = "product_images"

    # D-11 owner abstraction: (owner_type, owner_id) instead of FKs, so images are
    # decoupled from the catalog tables. owner_type ∈ {template, variant}.
    # TODO(PROD-2xx): add real FKs to product_templates/product_variants if the
    #   catalog phase decides to enforce them.
    owner_type = Column(String(16), nullable=False)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)

    storage_backend = Column(String(32), nullable=False, default="local")
    storage_key = Column(String(512), nullable=False)  # 1920 original
    key_1024 = Column(String(512), nullable=True)
    key_512 = Column(String(512), nullable=True)
    key_256 = Column(String(512), nullable=True)
    key_128 = Column(String(512), nullable=True)
    mime_type = Column(String(128), nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    sequence = Column(Integer, nullable=False, default=0)
    is_main = Column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_product_images_owner", "company_id", "owner_type", "owner_id"),
    )


# ── Product Settings (per-tenant singleton, §7) ────────────────────────────────


class ProductSettings(BaseModel):
    __tablename__ = "product_settings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Feature flags (§7.1). Conservative defaults; documented per flag.
    variants_enabled = Column(Boolean, nullable=False, default=True)
    packaging_enabled = Column(Boolean, nullable=False, default=False)
    pricelists_enabled = Column(Boolean, nullable=False, default=False)
    discount_per_line_enabled = Column(Boolean, nullable=False, default=False)
    pricelist_mode = Column(
        String(20), nullable=False, default="basic"
    )  # basic|advanced

    # Unit-label settings (§7.2, labels only — never stored values).
    weight_in_lbs = Column(Boolean, nullable=False, default=False)  # '0' kg / '1' lb
    volume_in_cubic_feet = Column(Boolean, nullable=False, default=False)  # m³ / ft³

    # Decimal display digits (D-14, five named precisions, all default 2).
    digits_product_price = Column(Integer, nullable=False, default=2)
    digits_discount = Column(Integer, nullable=False, default=2)
    digits_stock_weight = Column(Integer, nullable=False, default=2)
    digits_volume = Column(Integer, nullable=False, default=2)
    digits_product_uom = Column(Integer, nullable=False, default=2)

    # Odoo's uom.group_uom. Defaults ON, unlike its neighbours above: tenants
    # already hold UoM records (the seed lays them down), so defaulting off
    # would empty a screen that has real data on it — the NAP-143
    # `excluded_index` trap. Lives here rather than on InventorySettings, where
    # the toggle is shown, because the flag describes products: UoM and
    # UoMCategory are both products models (NAP-156).
    uom_enabled = Column(Boolean, nullable=False, default=True)

    # NOTE: multi_currency is an INPUT to the implication graph, not a column
    #   (§7.1); sourced as active-currency-count > 1 in Phase 2.

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_product_settings_per_company"),
    )


# ── Chatter registration (§11 item 4, PROD-204a) ─────────────────────────────
# ProductTemplate carries the message thread (Odoo mail.thread on the product
# cluster). Registered here so auto_import_models always runs it.
# An Inventory grant opens every product screen (products/dependencies.py), so
# it opens the product's Audit Trail too.
register_chatter_model(
    ProductTemplate, app_name="products", title_field="name", also_apps=("inventory",)
)
