"""Cost Estimate — a priced costing worksheet for a study/project that turns
into a sales quotation.

Ported from the Odoo module `pt_costing` (depends on `base`, `mail`, `sale`,
`web_notify`, `product`, and the separate `sales_extra` addon for the
quotation-product flag). Two pricing modes share one `CostEstimate` row:
Standard (direct-cost + labour-task lines, §Pricing Compilation) and
Pharmacokinetics/PK (its own four Cost Detail tables), picked by
`cost_type_id`.

Reuses, one-way: `products` (`product_variants`, plus a `use_in_quotation`
flag added directly onto `product_templates` — see that module's own
docstring note by the field, mirroring the precedent `test_management`
already set with `is_test_system`/`species_id`/`sex` on the same table),
`sales` (the quotation is a real `SaleOrder` + one `SaleOrderLine`),
`partners`, `sequences` (plain `next_by_code`, no custom counter table — the
`EST/00042` format never resets, unlike `chem_inventory`'s per-day number).
Nothing in `products`/`sales`/`partners`/`sequences` imports from here.

Not ported: `cost_phase_durations` (Odoo's `phase.duration`) — the Odoo form
group holding it is `invisible`, and the only thing reading it (a Gantt
chart) has its own view commented out in the source. Nothing in this port
needs a study's phase start/end dates, so there is no `no_of_week` to derive
and nothing to keep in sync.
"""

from __future__ import annotations

import enum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

# ── Catalogue (Manager+ maintained) ─────────────────────────────────────────


class CostType(BaseModel):
    """The "Study Type" picker. Seeded: Pharmacokinetics, Toxicology, Safety
    Pharmacology, Other — only Pharmacokinetics changes which tabs/tables an
    estimate uses (§Pricing modes); the rest are labels."""

    __tablename__ = "cost_types"

    name = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    #: Not in the Odoo source — added so the two pricing modes (§Pricing
    #: modes) can be told apart reliably. Odoo picked Pharmacokinetics mode by
    #: matching the row's label against a literal string, which breaks the
    #: moment a tenant renames or translates it. Exactly one row should carry
    #: this per company; enforced in the service layer, not a DB constraint,
    #: since "exactly one" is awkward to express as one and needs a clear
    #: error either way.
    is_pk = Column(Boolean, nullable=False, default=False, server_default=text("false"))

    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_cost_type_name"),)


class TaskPhase(BaseModel):
    __tablename__ = "task_phases"

    name = Column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_task_phase_name"),
    )


class CostTask(BaseModel):
    """A "Sub Task" under a phase. (Odoo labels `phase_id` "Task" and this
    row's own name "Sub Task" — swapped labels this port does not carry
    over; see the module's own build notes.)"""

    __tablename__ = "cost_tasks"

    name = Column(String(255), nullable=False)
    phase_id = Column(
        UUID(as_uuid=True),
        ForeignKey("task_phases.id", ondelete="RESTRICT"),
        nullable=False,
    )
    work_code = Column(String(64), nullable=True)
    is_default = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    phase = relationship("TaskPhase", foreign_keys=[phase_id])


class CostKind(str, enum.Enum):
    """The direct-cost type label (§3.1). Not the same as `products.ProductType`
    — this port's real products are only ever `consu`/`service`; the other four
    values here (`product`, `animal`, `study`, `courier`) are this module's own
    classification with no counterpart on an actual product record, so a
    catalogue maintainer picks this explicitly rather than it being read
    through from the product. Defaulted from the chosen product's real type
    (`consu`→`consumable`, `service`→`service`) when adding a catalogue row,
    and freely editable to any of the six afterward."""

    product = "product"
    consumable = "consumable"
    service = "service"
    animal = "animal"
    study = "study"
    courier = "courier"


class DirectCost(BaseModel):
    """A purchasable catalogue item priced for the Pricing Compilation tab.

    `cost`/`description`/`category_id` are independent columns, defaulted
    from the product at creation and then this catalogue row's own — a later
    price change on the product does not retroactively reprice this entry or
    any estimate line that already read through it.
    """

    __tablename__ = "direct_costs"

    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    cost_kind = Column(
        Enum(CostKind, name="pt_cost_kind", native_enum=True),
        nullable=False,
        default=CostKind.consumable,
    )
    cost = Column(Numeric(16, 4), nullable=False, default=0)
    description = Column(Text, nullable=True)
    is_default = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    __table_args__ = (
        UniqueConstraint("company_id", "product_id", name="uq_direct_cost_product"),
    )


class PkModel(BaseModel):
    __tablename__ = "pk_models"

    name = Column(String(255), nullable=False)
    cost = Column(Numeric(16, 4), nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))


class PkSample(BaseModel):
    __tablename__ = "pk_samples"

    name = Column(String(255), nullable=False)
    #: "Sample Time" — hours per sample, defaulted onto a line and editable
    #: there (§Odoo lets the user override looked-up values).
    time = Column(Numeric(16, 4), nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))


class PkProduction(BaseModel):
    __tablename__ = "pk_productions"

    name = Column(String(255), nullable=False)
    labor_rate = Column(Numeric(16, 4), nullable=False, default=0)
    est_hours = Column(Numeric(16, 4), nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))


class PkExpense(BaseModel):
    __tablename__ = "pk_expenses"

    name = Column(String(255), nullable=False)
    cost = Column(Numeric(16, 4), nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))


# ── Settings (one row per company) ──────────────────────────────────────────


class CostingSettings(BaseModel):
    """Get-or-created, never listed — mirrors `products.ProductSettings`'s own
    one-row-per-company shape (`services.get_or_create_settings`), not a
    unique constraint."""

    __tablename__ = "pt_costing_settings"

    cost_per_man_hour = Column(Numeric(16, 4), nullable=False, default=0)
    margin_percentage = Column(Numeric(7, 4), nullable=False, default=0)


# ── The estimate ─────────────────────────────────────────────────────────────


class CostEstimateState(str, enum.Enum):
    draft = "draft"
    locked = "locked"
    cancel = "cancel"


class CostEstimate(Chattered, BaseModel):
    __tablename__ = "cost_estimates"
    __chatter_model__ = "cost_estimate"
    __chatter_track__ = {
        "description": "Description",
        "comments": "Assumptions / Comments",
        "adj_percentage": "Adjustment %",
        "state": "Status",
    }
    __chatter_labels__ = {"state": {"cancel": "Cancelled"}}

    #: "ID" on the form. Hidden until Build Costing has run (service-layer
    #: concern, not a DB one — the column is always populated at creation).
    name = Column(String(32), nullable=False, index=True)
    #: The number before any `-NN` revision suffix (§Revisions).
    unrevisioned_name = Column(String(32), nullable=False)

    description = Column(Text, nullable=True)
    comments = Column(Text, nullable=True)

    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    cost_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_types.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quotation_product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: The service product created for this estimate alone (§Create), so the
    #: quotation line references something unique to it rather than the
    #: shared catalogue item picked above.
    rel_product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    rel_sale_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="SET NULL"),
        nullable=True,
    )

    state = Column(
        Enum(CostEstimateState, name="pt_cost_estimate_state", native_enum=True),
        nullable=False,
        default=CostEstimateState.draft,
    )
    is_generated = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_quoted = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    revised = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_revised = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    revision_number = Column(Integer, nullable=False, default=0, server_default="0")
    revised_date = Column(DateTime(timezone=True), nullable=True)
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="SET NULL"),
        nullable=True,
    )
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    #: Snapshotted from `CostingSettings` at creation — a later settings
    #: change must not retro-price an estimate already in flight.
    man_hour_rate = Column(Numeric(16, 4), nullable=False, default=0)
    margin_percentage = Column(Numeric(7, 4), nullable=False, default=0)
    #: "Adjustment Percentage %" — Super User only (§Permissions).
    adj_percentage = Column(
        Numeric(7, 4), nullable=False, default=0, server_default="0"
    )
    #: PK multiplier (e.g. `1.25`), NOT a percent — keep the Odoo semantics
    #: but label it "Margin multiplier" in the UI so it reads correctly.
    profit_margin = Column(Numeric(7, 4), nullable=True)
    #: "Bioanalytical Report" flat amount, PK only.
    pk = Column(Numeric(16, 4), nullable=True)

    #: A plain company-currency-code snapshot, not a `currencies` FK — this
    #: port has no currency table; `sales.SaleOrderCreate.currency` is the
    #: same plain string, and this just mirrors it.
    currency = Column(String(3), nullable=False, default="USD")
    version = Column(Integer, nullable=False, default=1, server_default="1")

    cost_type = relationship("CostType", foreign_keys=[cost_type_id])
    task_lines = relationship(
        "CostTaskLine",
        back_populates="estimate",
        order_by="CostTaskLine.sequence",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    direct_lines = relationship(
        "CostDirectLine",
        back_populates="estimate",
        order_by="CostDirectLine.sequence",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    pk_model_lines = relationship(
        "CostPkModelLine",
        back_populates="estimate",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    pk_expense_lines = relationship(
        "CostPkExpenseLine",
        back_populates="estimate",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    pk_sample_lines = relationship(
        "CostPkSampleLine",
        back_populates="estimate",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    pk_production_lines = relationship(
        "CostPkProductionLine",
        back_populates="estimate",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_cost_estimate_name"),
        Index("ix_cost_estimates_state", "state"),
        Index("ix_cost_estimates_parent_id", "parent_id"),
    )


register_chatter_model(CostEstimate, app_name="pt_costing", title_field="name")


# ── Estimate lines (all cascade-deleted with the estimate) ─────────────────


class LineDisplayType(str, enum.Enum):
    """Null on a priced line; set on a row that is only a heading."""

    section = "section"
    note = "note"


class CostTaskLine(BaseModel):
    """ "Pricing Compilation" tab, labour side. `total_hours`,
    `current_cost_per_man_hour` and `total_cost` are derived at read time
    (services.py), not stored — `current_cost_per_man_hour` is always just
    the parent estimate's own `man_hour_rate`, so storing it would be a
    second copy to keep in sync for no benefit."""

    __tablename__ = "cost_task_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    display_type = Column(
        Enum(LineDisplayType, name="pt_line_display_type", native_enum=True),
        nullable=True,
    )
    #: Section/note text, or blank on a priced line.
    name = Column(String(255), nullable=True)

    phase_id = Column(
        UUID(as_uuid=True),
        ForeignKey("task_phases.id", ondelete="RESTRICT"),
        nullable=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_tasks.id", ondelete="RESTRICT"),
        nullable=True,
    )
    repeat = Column(Integer, nullable=True)
    hour_per_repeat = Column(Numeric(10, 2), nullable=True)
    #: "# of FTEs"
    num_of_workers = Column(Integer, nullable=True)

    estimate = relationship(
        "CostEstimate", foreign_keys=[cost_estimate_id], back_populates="task_lines"
    )
    phase = relationship("TaskPhase", foreign_keys=[phase_id])
    task = relationship("CostTask", foreign_keys=[task_id])


class CostDirectLine(BaseModel):
    """ "Pricing Compilation" tab, direct-cost side. `cost`/`description`/
    `category` always read through live from `direct_cost_id`'s own current
    row (never copied onto the line), so `direct_cost_id` cascades: deleting
    a catalogue item removes every line that depended on it, across every
    estimate — there is nothing left for an orphaned line to show."""

    __tablename__ = "cost_direct_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    display_type = Column(
        Enum(LineDisplayType, name="pt_line_display_type", native_enum=True),
        nullable=True,
    )
    name = Column(String(255), nullable=True)

    direct_cost_id = Column(
        UUID(as_uuid=True),
        ForeignKey("direct_costs.id", ondelete="CASCADE"),
        nullable=True,
    )
    units = Column(Integer, nullable=True)

    estimate = relationship(
        "CostEstimate", foreign_keys=[cost_estimate_id], back_populates="direct_lines"
    )
    direct_cost = relationship("DirectCost", foreign_keys=[direct_cost_id])

    __table_args__ = (
        UniqueConstraint(
            "cost_estimate_id", "direct_cost_id", name="uq_cost_direct_line_item"
        ),
    )


# ── Pharmacokinetics tables (Cost Detail tab) ───────────────────────────────
#
# No section rows, no display_type — each is a flat editable table.


class CostPkModelLine(BaseModel):
    __tablename__ = "cost_pk_model_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    model_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pk_models.id", ondelete="RESTRICT"),
        nullable=True,
    )
    cost_per_animal = Column(Numeric(16, 4), nullable=True)
    num_animals = Column(Integer, nullable=True)
    num_spares = Column(Integer, nullable=True)

    estimate = relationship(
        "CostEstimate", foreign_keys=[cost_estimate_id], back_populates="pk_model_lines"
    )
    model = relationship("PkModel", foreign_keys=[model_id])


class CostPkExpenseLine(BaseModel):
    __tablename__ = "cost_pk_expense_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    expense_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pk_expenses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    unit_cost = Column(Numeric(16, 4), nullable=True)
    units = Column(Integer, nullable=True)

    estimate = relationship(
        "CostEstimate",
        foreign_keys=[cost_estimate_id],
        back_populates="pk_expense_lines",
    )
    expense = relationship("PkExpense", foreign_keys=[expense_id])


class CostPkSampleLine(BaseModel):
    __tablename__ = "cost_pk_sample_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    sample_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pk_samples.id", ondelete="RESTRICT"),
        nullable=False,
    )
    num_samples = Column(Integer, nullable=True)
    time_per_sample = Column(Numeric(10, 2), nullable=True)

    estimate = relationship(
        "CostEstimate",
        foreign_keys=[cost_estimate_id],
        back_populates="pk_sample_lines",
    )
    sample = relationship("PkSample", foreign_keys=[sample_id])


class CostPkProductionLine(BaseModel):
    __tablename__ = "cost_pk_production_lines"

    cost_estimate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("cost_estimates.id", ondelete="CASCADE"),
        nullable=False,
    )
    production_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pk_productions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    est_hours = Column(Numeric(10, 2), nullable=True)
    labor_rate = Column(Numeric(16, 4), nullable=True)

    estimate = relationship(
        "CostEstimate",
        foreign_keys=[cost_estimate_id],
        back_populates="pk_production_lines",
    )
    production = relationship("PkProduction", foreign_keys=[production_id])


__all__ = [
    "CostDirectLine",
    "CostEstimate",
    "CostEstimateState",
    "CostKind",
    "CostPkExpenseLine",
    "CostPkModelLine",
    "CostPkProductionLine",
    "CostPkSampleLine",
    "CostTask",
    "CostTaskLine",
    "CostType",
    "CostingSettings",
    "DirectCost",
    "LineDisplayType",
    "PkExpense",
    "PkModel",
    "PkProduction",
    "PkSample",
    "TaskPhase",
]
