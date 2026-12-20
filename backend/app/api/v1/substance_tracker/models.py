"""Substance Tracker ORM models.

The legacy Odoo module this replaces was itself standalone — ``substance_tracker``
("Pharmacy") declared ``depends: ['base', 'study_tracker', 'maintenance', 'sale']``
— so the separation here matches the source rather than inventing one. It is the
lab's register of physical material, used by study operations but owned by the
people who receive, store and weigh it.

**The dependency runs one way.** ``st_substance_study_link.study_id`` points at
``sr_study``; nothing in Study Radar points back. A study can be read without
this module installed, and this module fails loudly rather than silently if
Study Radar is absent.

**It also depends on ``maintenance``, one-way**, the same way
``chem_inventory`` does: ``Substance.balance_used_equipment_id`` and
``SubstanceUsage.balance_used_equipment_id`` both FK into its equipment
register (``MtEquipment``) rather than a typed asset number -- picked from
equipment whose category's ``usage_key == "weighing"`` (``GET
/maintenance/equipment/options?usage=weighing``), the cross-module contract
``maintenance/__init__.py`` documents for exactly this field. Nothing in
``maintenance`` imports from here.

Two things are deliberately shared rather than duplicated:

* **The history convention.** Custody events are posted to the substance's
  Chatter thread through Study Radar's ``services/chatter_log.py``, so the two
  modules write history the same way and it surfaces in the same widget.
* **Nothing else.** Pick lists, permissions, numbering and the router are all
  this module's own, which is what makes it separable.

The legacy module carried four structurally identical entities (test substance,
reagent, controlled substance, veterinary medicine), each with its own usage log
and, in an abandoned earlier design, its own six pick lists. They shared every
field and every custody rule; only the numbering prefix and the controlled
extras differed. Hence one table with a ``kind`` discriminator.
"""

from __future__ import annotations

import enum
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

from .domain.custody import DeaSchedule, SubstanceKind

# ── Reference data ────────────────────────────────────────────────────────────


class ReferenceDomain(str, enum.Enum):
    """The pick-lists this module owns.

    The legacy source declared eighteen of these as separate models —
    ``{substance, reagent, cont_subs, vet_med} x {unit, fate, storage_condition,
    storage_option, receipt_condition, container}`` — then abandoned the
    per-register split and shared six, leaving twelve orphaned classes and a
    ``backup.csv`` of access rules for models that no longer existed.

    One table, keyed by ``(domain, code)``. Study Radar has a table of the same
    shape for study classification; they are separate because each app should be
    configurable without the other installed.
    """

    unit = "unit"
    container = "container"
    storage_location = "storage_location"
    storage_condition = "storage_condition"
    storage_option = "storage_option"
    receipt_condition = "receipt_condition"
    fate = "fate"
    #: Curated drug names for the controlled register. The number prefix is
    #: derived from the code, so this is not free text.
    controlled_substance_name = "controlled_substance_name"


class SubstanceReferenceValue(BaseModel):
    """One entry in one of this module's pick lists.

    Named ``SubstanceReferenceValue`` rather than ``ReferenceValue`` because
    Study Radar has a class of that name on the same declarative registry, and
    SQLAlchemy resolves ``relationship("ReferenceValue")`` by bare class name —
    two of them makes every such relationship ambiguous. The table is
    ``st_reference_value``; only the Python name carries the prefix.
    """

    __tablename__ = "st_reference_value"

    domain = Column(String(64), nullable=False)
    #: Stable, immutable identifier. All logic keys on this, never on ``label``
    #: — the legacy code matched against translatable display strings.
    code = Column(String(64), nullable=False)
    label = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=10)
    is_active = Column(Boolean, nullable=False, default=True)
    #: Free text, used today only by the ``container`` domain: maintained once
    #: on the container type and copied onto a substance's own
    #: ``container_description`` when that container is picked (still
    #: editable per substance afterward), the same shape
    #: ``chem_container.description`` already has in ``chem_inventory``.
    #: Unused (``NULL``) for every other domain.
    description = Column(String(255), nullable=True)
    #: Domain-specific extras, e.g. a container's tare weight.
    extra = Column(JSONB, nullable=False, server_default="{}")

    external_system = Column(String(32), nullable=True)
    external_id = Column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "domain", "code", name="uq_st_reference_value_code"
        ),
        Index("ix_st_reference_value_domain", "company_id", "domain", "is_active"),
        Index(
            "ix_st_reference_value_external",
            "company_id",
            "external_system",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<SubstanceReferenceValue({self.domain}:{self.code})>"


# ── Substances ────────────────────────────────────────────────────────────────


class Substance(Chattered, BaseModel):
    """A physical article held in the building and consumed by studies.

    Four legacy defects are closed by the schema itself:

    * **The barcode is genuinely unique.** The legacy constraint was declared as
      ``_sql_contraints`` — not ``_sql_constraints`` — in all four models, so
      Odoo silently never created it.
    * **The number is unique too**, which only the controlled-substance model
      managed; the other three counted same-day rows with a comparison that
      never matched (a ``Date`` column against ``datetime.now()``).
    * **Weights are ``Numeric``, not float.** A gram-scale reconciliation in
      binary floating point is how a discrepancy becomes unexplainable.
    * **A controlled substance carries its DEA schedule.** The legacy model had
      no schedule field at all.

    The remaining amount is deliberately NOT a column: it is computed from the
    usage log on read (``domain/custody.py``). Storing it is what let the legacy
    figure drift, and its compute depended on the study link, so material drawn
    for work belonging to no study was invisible to it.
    """

    __tablename__ = "st_substance"
    __chatter_model__ = "st_substance"
    __chatter_track__ = {
        "created_at": "Created",
        "fate_id": "Fate",
        "storage_location_id": "Storage Location",
        "final_disposition": "Final Disposition",
    }

    kind = Column(
        Enum(SubstanceKind, name="st_substance_kind_enum", native_enum=True),
        nullable=False,
    )
    number = Column(String(32), nullable=False)
    barcode = Column(String(32), nullable=False)
    #: How wide the printed label renders, as a percentage of its slot on the
    #: sheet (1-100). The Odoo field this ports kept no guard on the upper
    #: bound in the database, only in its form — the ``ck_`` constraint below
    #: closes that.
    barcode_print_size = Column(
        Integer, nullable=False, default=100, server_default="100"
    )

    #: Free text for most kinds. Controlled substances pick from a curated list
    #: instead, because the DEA log has to say the same thing every time.
    name = Column(String(255), nullable=True)
    name_ref_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="RESTRICT"),
        nullable=True,
    )

    dea_schedule = Column(
        Enum(DeaSchedule, name="st_dea_schedule_enum", native_enum=True),
        nullable=True,
    )

    manufacturer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    client_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )

    batch_lot_number = Column(String(128), nullable=True)
    #: Spelled correctly. The legacy column was `catlog_number` in all four
    #: models; an ETL maps the old name to this one exactly once.
    catalog_number = Column(String(128), nullable=True)

    # Both unit fields FK into `products.uoms`, not `st_reference_value` --
    # these are real convertible units of mass/volume, and `uoms` is the one
    # table every module keeps those in (`services/substances.py`'s
    # `_validate_uom` is the cross-module check `st_reference_value`'s own
    # domain check used to be). Contrast `SubstanceConcentration.unit_id`
    # below, which stays on `st_reference_value`: a concentration ratio
    # (mg/mL, %) has no home in `uoms`' single-factor-per-category model.
    #: When the substance was last re-tested (e.g. a stability/potency
    #: re-check for material held past its original test date).
    retested_date = Column(Date, nullable=True)
    amount_received = Column(Numeric(16, 4), nullable=True)
    amount_received_unit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )
    substance_and_container_weight = Column(Numeric(16, 4), nullable=True)
    container_weight_unit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )

    container_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    container_description = Column(String(255), nullable=True)
    receipt_condition_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    storage_condition_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    storage_location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    fate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )

    is_radiolabeled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    isotope = Column(String(64), nullable=True)
    specific_activity = Column(String(128), nullable=True)
    test_article_concentration = Column(String(128), nullable=True)
    #: The balance the substance itself is associated with, independent of
    #: any one withdrawal -- e.g. the scale it is normally weighed on. FKs
    #: into the real equipment register in `maintenance` (`MtEquipment`)
    #: rather than a typed asset number, the same cross-module contract
    #: `maintenance/__init__.py` documents and `chem_inventory.Chemical`
    #: already uses -- picked from equipment whose category's `usage_key ==
    #: "weighing"` (`GET /maintenance/equipment/options?usage=weighing`).
    #: Distinct from `SubstanceUsage.balance_used_equipment_id` below, which
    #: is the balance a particular checkout was actually weighed on.
    balance_used_equipment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment.id", ondelete="SET NULL"),
        nullable=True,
    )
    physical_characterization = Column(Text, nullable=True)

    date_received = Column(Date, nullable=True)
    expiration_date = Column(Date, nullable=True)
    expiration_based_on = Column(String(128), nullable=True)
    final_disposition = Column(Date, nullable=True)

    #: "Vehicle — not for Master Schedule" in the legacy UI.
    is_exclude_from_mss = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    comments = Column(Text, nullable=True)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    version = Column(Integer, nullable=False, default=1, server_default="1")

    usages = relationship(
        "SubstanceUsage",
        back_populates="substance",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SubstanceUsage.datetime_out",
    )
    concentrations = relationship(
        "SubstanceConcentration",
        back_populates="substance",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    storage_options = relationship(
        "SubstanceStorageOption",
        back_populates="substance",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    study_links = relationship(
        "SubstanceStudyLink",
        back_populates="substance",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "number", name="uq_st_substance_number"),
        # The constraint the legacy typo meant to create.
        UniqueConstraint("company_id", "barcode", name="uq_st_substance_barcode"),
        CheckConstraint(
            "amount_received IS NULL OR amount_received >= 0",
            name="ck_st_substance_amount_received_non_negative",
        ),
        CheckConstraint(
            "barcode_print_size BETWEEN 1 AND 100",
            name="ck_st_substance_print_size_range",
        ),
        CheckConstraint(
            "expiration_date IS NULL OR date_received IS NULL "
            "OR date_received <= expiration_date",
            name="ck_st_substance_received_before_expiry",
        ),
        # A DEA schedule belongs to a controlled substance and to nothing else.
        # Enforced here as well as in the service, so a bulk import cannot
        # produce a reagent with a schedule, or a controlled one without.
        CheckConstraint(
            "(kind = 'controlled' AND dea_schedule IS NOT NULL) "
            "OR (kind <> 'controlled' AND dea_schedule IS NULL)",
            name="ck_st_substance_dea_schedule_matches_kind",
        ),
        CheckConstraint(
            "name IS NOT NULL OR name_ref_id IS NOT NULL",
            name="ck_st_substance_has_a_name",
        ),
        Index("ix_st_substance_company_kind", "company_id", "kind", "is_active"),
        Index("ix_st_substance_expiry", "company_id", "expiration_date"),
    )

    def __repr__(self) -> str:
        return f"<Substance({self.kind}:{self.number})>"


class SubstanceUsage(BaseModel):
    """One checkout: the container left the shelf, and came back lighter.

    The study link is nullable on purpose. Material is drawn for method
    development and for qualification work that belongs to no study, and the
    legacy model's reconciliation could not see any of it — its remaining-amount
    compute was ``@api.depends('study_ids')``.
    """

    __tablename__ = "st_substance_usage"

    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: Points into Study Radar. The only cross-module reference this app makes,
    #: and it points one way. SET NULL so a custody record outlives a deleted
    #: study rather than vanishing with it.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Free-text study number: copied from the linked study when one is picked,
    #: typed by the user otherwise (work for a study that is not in Study Radar).
    study_number = Column(String(32), nullable=True)

    datetime_out = Column(DateTime(timezone=True), nullable=False)
    starting_weight = Column(Numeric(16, 4), nullable=False)
    #: NULL means the container is still out — a state the legacy log could not
    #: tell from a completed return: both counted as zero removed.
    ending_weight = Column(Numeric(16, 4), nullable=True)
    datetime_in = Column(DateTime(timezone=True), nullable=True)

    performed_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    #: The balance this particular checkout was weighed on, for traceability
    #: to its calibration record. FKs into `maintenance`'s equipment register
    #: -- see the comment on `Substance.balance_used_equipment_id` above,
    #: which is the substance's own default rather than a per-checkout one.
    balance_used_equipment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = Column(Text, nullable=True)

    substance = relationship("Substance", back_populates="usages")

    __table_args__ = (
        CheckConstraint(
            "starting_weight >= 0 AND (ending_weight IS NULL OR ending_weight >= 0)",
            name="ck_st_substance_usage_weights_non_negative",
        ),
        # A container cannot gain material on the bench.
        CheckConstraint(
            "ending_weight IS NULL OR ending_weight <= starting_weight",
            name="ck_st_substance_usage_weight_decreases",
        ),
        CheckConstraint(
            "datetime_in IS NULL OR datetime_in >= datetime_out",
            name="ck_st_substance_usage_returned_after_removed",
        ),
        Index("ix_st_substance_usage_substance", "substance_id", "datetime_out"),
        Index("ix_st_substance_usage_study", "study_id"),
    )

    @property
    def amount_removed(self) -> Decimal:
        """Starting minus ending weight, and zero while the container is out.

        Derived rather than stored, matching ``domain/custody.py``. A stored
        copy is what let the legacy totals drift away from the weights they
        were supposed to summarise.
        """
        if self.ending_weight is None:
            return Decimal(0)
        return self.starting_weight - self.ending_weight

    @property
    def is_open(self) -> bool:
        """Still out on the bench."""
        return self.ending_weight is None

    def __repr__(self) -> str:
        return f"<SubstanceUsage({self.substance_id} @{self.datetime_out})>"


class SubstanceConcentration(BaseModel):
    """A structured concentration reading.

    The legacy system had both a free-text ``test_article_concentration`` on the
    substance and a one-to-many of structured values. Both are kept: the text
    carries what the certificate of analysis said, these carry what can be
    calculated with.
    """

    __tablename__ = "st_substance_concentration"

    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="CASCADE"),
        nullable=False,
    )
    value = Column(Numeric(16, 6), nullable=False)
    unit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="RESTRICT"),
        nullable=False,
    )

    substance = relationship("Substance", back_populates="concentrations")

    __table_args__ = (
        CheckConstraint("value >= 0", name="ck_st_substance_concentration_positive"),
        Index("ix_st_substance_concentration_substance", "substance_id"),
    )


class SubstanceStorageOption(BaseModel):
    """Link row: light protection, desiccation, nitrogen purge, and so on."""

    __tablename__ = "st_substance_storage_option"

    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="CASCADE"),
        nullable=False,
    )
    option_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="RESTRICT"),
        nullable=False,
    )

    substance = relationship("Substance", back_populates="storage_options")

    __table_args__ = (
        UniqueConstraint(
            "substance_id", "option_id", name="uq_st_substance_storage_option"
        ),
    )


class SubstanceStudyLink(BaseModel):
    """Which studies a substance is allocated to.

    A link, not an owner: one test article commonly serves several studies, and
    material is also drawn for work belonging to none. This is the module's only
    reference into Study Radar.
    """

    __tablename__ = "st_substance_study_link"

    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="CASCADE"),
        nullable=False,
    )
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )

    substance = relationship("Substance", back_populates="study_links")

    __table_args__ = (
        UniqueConstraint("substance_id", "study_id", name="uq_st_substance_study_link"),
        Index("ix_st_substance_study_link_study", "study_id"),
    )


# Chatter's app_name must match permissions.py, so a caller who can read a
# substance can read its thread and no more.
register_chatter_model(Substance, app_name="substance_tracker", title_field="number")
