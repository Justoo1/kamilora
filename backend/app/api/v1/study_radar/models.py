"""Study Radar ORM models.

Organised in sections matching the plan's data model. Phase 0 covers the
configuration layer: the polymorphic reference table that replaces the legacy
module's ~34 near-identical pick-lists (spec 4.3), the status ladder that drives
revenue and the kanban, the activity catalogue, and the milestone templates a
study's default schedule is generated from.

Two conventions run through every table here:

* **Table names are prefixed ``sr_``.** This module introduces tables with names
  generic enough to collide (``study``, ``milestone``, ``activity``,
  ``reference_value``), and a future Odoo ETL may want a literal ``studies``
  staging table.
* **Business logic keys on ``code``, never on a display name** (spec 9.5). The
  legacy system matched rules against translatable strings
  (``status.name like 'Experimental'``), which breaks on a rename.
"""

from __future__ import annotations

import enum

from sqlalchemy import (
    BigInteger,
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

from .domain.pps import FrequencyMode
from .domain.state_machine import SignatureMeaning, StudyState

# ── Reference data ────────────────────────────────────────────────────────────


class ReferenceDomain(str, enum.Enum):
    """The pick-lists collapsed into ``sr_reference_value``.

    Each legacy model became one value here. ``study_status``,
    ``study_activity`` and the milestone templates are deliberately absent:
    they carry behaviour (percentages, a next/previous chain, notification
    routing) and so keep their own tables. So are the substance pick lists —
    units, containers, storage conditions and the rest belong to
    ``substance_tracker``, which owns a table of this shape for itself.
    """

    # Classification
    species = "species"
    site = "site"
    study_code = "study_code"
    category = "category"
    study_type = "study_type"
    study_subtype = "study_subtype"
    functional_endpoint = "functional_endpoint"
    dose_route = "dose_route"
    dose_route_complexity = "dose_route_complexity"
    duration = "duration"
    recovery = "recovery"
    frequency_of_administration = "frequency_of_administration"
    guideline = "guideline"
    length = "length"
    post_in_life_duration = "post_in_life_duration"
    design_template = "design_template"
    agency = "agency"
    nature = "nature"
    grouping = "grouping"
    contributor_type = "contributor_type"
    wip_status = "wip_status"
    # Documents and scheduling
    attachment_type = "attachment_type"
    pps_frequency_type = "pps_frequency_type"
    pps_time_slot = "pps_time_slot"


class ExternalSystem(str, enum.Enum):
    """Where a record came from, for the migration that is not built yet.

    Carrying this now — rather than adding it during an ETL — is what lets the
    migration be idempotent by natural key instead of by row order.
    """

    odoo_study_tracker = "odoo_study_tracker"
    odoo_substance_tracker = "odoo_substance_tracker"
    salesforce = "salesforce"


class ReferenceValue(BaseModel):
    """One row per entry in any of the collapsed pick-lists.

    ``extra`` holds the handful of domain-specific attributes that would
    otherwise justify a table of their own — ``number_value`` for the three
    domains that feed study-number composition (spec 5.2), a container's tare
    weight, and so on. Anything the *application* branches on belongs in a real
    column; ``extra`` is for values it merely carries.
    """

    __tablename__ = "sr_reference_value"

    domain = Column(
        String(64),
        nullable=False,
        comment="A ReferenceDomain value. Stored as text, not a PG enum, so "
        "adding a domain is a code change rather than a migration.",
    )
    code = Column(String(64), nullable=False)
    label = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=10)
    is_active = Column(Boolean, nullable=False, default=True)
    # Self-FK: species -> strain, dose_route -> complexity.
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    extra = Column(JSONB, nullable=False, server_default="{}")

    external_system = Column(String(32), nullable=True)
    external_id = Column(String(64), nullable=True)

    parent = relationship("ReferenceValue", remote_side="ReferenceValue.id")

    __table_args__ = (
        UniqueConstraint(
            "company_id", "domain", "code", name="uq_sr_reference_value_code"
        ),
        Index(
            "ix_sr_reference_value_domain",
            "company_id",
            "domain",
            "is_active",
        ),
        Index(
            "ix_sr_reference_value_external",
            "company_id",
            "external_system",
            "external_id",
            unique=True,
            postgresql_where=Column("external_id").isnot(None),
        ),
    )

    def __repr__(self) -> str:
        return f"<ReferenceValue({self.domain}:{self.code})>"


class SpeciesStrain(BaseModel):
    """A strain of a species.

    Kept out of ``sr_reference_value`` because it is a genuine relationship
    (every strain belongs to exactly one species) rather than a flat list, and
    a study selects the two independently.
    """

    __tablename__ = "sr_species_strain"

    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="CASCADE"),
        nullable=False,
    )
    code = Column(String(64), nullable=False)
    label = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=10)
    is_active = Column(Boolean, nullable=False, default=True)

    species = relationship("ReferenceValue", foreign_keys=[species_id])

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_species_strain_code"),
        Index("ix_sr_species_strain_species", "company_id", "species_id"),
    )

    def __repr__(self) -> str:
        return f"<SpeciesStrain({self.code})>"


# ── Study programs ───────────────────────────────────────────────────────────


class StudyProgram(BaseModel):
    """A client's study program — a named package of studies.

    ``studies_included`` is entered by whoever set up the package, not derived
    from a live count of linked studies: a program is agreed with the client up
    front, commonly before any of its studies have been created to count.
    """

    __tablename__ = "sr_study_program"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    client_partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    studies_included = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_study_program_code"),
        CheckConstraint(
            "studies_included >= 0", name="ck_sr_study_program_count_non_negative"
        ),
        Index("ix_sr_study_program_client", "company_id", "client_partner_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyProgram({self.code})>"


# ── Date months ───────────────────────────────────────────────────────────────


class DateMonth(BaseModel):
    """A calendar month definition used to plan study scheduling.

    A flat table of explicit rows rather than a computed calendar: business-day
    counts vary by site holiday calendar, and the point of this config is to let
    scheduling pick up a number someone actually verified, not one derived from
    a generic weekday rule.
    """

    __tablename__ = "sr_date_month"

    name = Column(String(64), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    business_days = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "start_date", name="uq_sr_date_month_start"),
        CheckConstraint("end_date >= start_date", name="ck_sr_date_month_range"),
        CheckConstraint(
            "business_days >= 0", name="ck_sr_date_month_business_days_non_negative"
        ),
        Index("ix_sr_date_month_range", "company_id", "start_date", "end_date"),
    )

    def __repr__(self) -> str:
        return f"<DateMonth({self.name})>"


# ── Status ladder ─────────────────────────────────────────────────────────────


class StatusOperation(str, enum.Enum):
    """Which phase of the business a status belongs to."""

    sales = "sales"
    operational = "operational"
    post_operational = "post_operational"


class StudyStatus(BaseModel):
    """A stage on the ordered ladder that drives revenue recognition.

    Distinct from ``StudyState``: state is the coarse lifecycle enum, status is
    the finer-grained, percentage-bearing stage derived from milestones
    (spec 5.1). ``state_association`` is the bridge between them.

    ``percentage`` is what ``domain/revenue.py`` sums, so it is ``Numeric``, not
    a float, and constrained to 0..100 at the database.
    """

    __tablename__ = "sr_study_status"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False)
    percentage = Column(Numeric(5, 2), nullable=False, default=0)
    operation = Column(
        String(32), nullable=False, default=StatusOperation.operational.value
    )
    #: The StudyState this status corresponds to, if any. "Terminated" has none.
    state_association = Column(String(64), nullable=True)
    next_status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="SET NULL"),
        nullable=True,
    )
    previous_status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Whether this status appears on the Master Study Schedule.
    valid_for_reporting = Column(Boolean, nullable=False, default=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_study_status_code"),
        UniqueConstraint("company_id", "sequence", name="uq_sr_study_status_sequence"),
        CheckConstraint(
            "percentage >= 0 AND percentage <= 100",
            name="ck_sr_study_status_percentage_range",
        ),
        Index("ix_sr_study_status_company_sequence", "company_id", "sequence"),
    )

    def __repr__(self) -> str:
        return f"<StudyStatus({self.code} @{self.sequence} {self.percentage}%)>"


# ── Activity catalogue ────────────────────────────────────────────────────────


class StudyActivity(BaseModel):
    """A kind of work that becomes a milestone on a study.

    ``notify_group_code`` is a stable string the notification service resolves
    to a security group. The legacy model held a direct FK to ``res.groups``,
    which coupled activity configuration to RBAC internals and broke whenever a
    group was renamed.
    """

    __tablename__ = "sr_study_activity"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=10)
    is_default = Column(Boolean, nullable=False, default=False)
    is_core_milestone = Column(Boolean, nullable=False, default=False)
    include_on_email = Column(Boolean, nullable=False, default=False)
    related_activity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_activity.id", ondelete="SET NULL"),
        nullable=True,
    )
    notify_group_code = Column(String(64), nullable=True)
    start_notification_buffer_days = Column(Integer, nullable=False, default=10)
    completion_notification_buffer_days = Column(Integer, nullable=False, default=10)
    is_active = Column(Boolean, nullable=False, default=True)

    status = relationship("StudyStatus", foreign_keys=[status_id])
    related_activity = relationship("StudyActivity", remote_side="StudyActivity.id")

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_study_activity_code"),
        CheckConstraint(
            "start_notification_buffer_days >= 0 "
            "AND completion_notification_buffer_days >= 0",
            name="ck_sr_study_activity_buffers_non_negative",
        ),
        Index("ix_sr_study_activity_status", "company_id", "status_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyActivity({self.code})>"


# ── Milestone templates ───────────────────────────────────────────────────────


class MilestoneTemplate(BaseModel):
    """A named set of activities a study's default milestones are built from."""

    __tablename__ = "sr_milestone_template"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    study_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_default_for_type = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)

    lines = relationship(
        "MilestoneTemplateLine",
        back_populates="template",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="MilestoneTemplateLine.sequence",
    )
    study_type = relationship("ReferenceValue", foreign_keys=[study_type_id])

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_milestone_template_code"),
        # At most one default template per study type, so template selection is
        # deterministic. Partial, so any number of non-default templates coexist.
        Index(
            "uq_sr_milestone_template_one_default_per_type",
            "company_id",
            "study_type_id",
            unique=True,
            postgresql_where=Column("is_default_for_type"),
        ),
    )

    def __repr__(self) -> str:
        return f"<MilestoneTemplate({self.code})>"


class MilestoneTemplateLine(BaseModel):
    """One activity in a template, with the offsets the cascade uses.

    ``offset_days_from_previous`` and ``duration_days`` are business days, fed
    to ``domain/scheduling.py::derive_window``.
    """

    __tablename__ = "sr_milestone_template_line"

    template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_milestone_template.id", ondelete="CASCADE"),
        nullable=False,
    )
    activity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_activity.id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_activity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_activity.id", ondelete="SET NULL"),
        nullable=True,
    )
    sequence = Column(Integer, nullable=False, default=10)
    offset_days_from_previous = Column(Integer, nullable=False, default=0)
    duration_days = Column(Integer, nullable=False, default=0)
    is_core_milestone = Column(Boolean, nullable=False, default=False)
    notes = Column(Text, nullable=True)

    template = relationship("MilestoneTemplate", back_populates="lines")
    activity = relationship("StudyActivity", foreign_keys=[activity_id])
    previous_activity = relationship(
        "StudyActivity", foreign_keys=[previous_activity_id]
    )

    __table_args__ = (
        # One line per activity per template: the generated milestones carry a
        # UNIQUE (study_id, activity_id), so a duplicate line here would make
        # generation fail halfway rather than up front.
        UniqueConstraint(
            "template_id", "activity_id", name="uq_sr_milestone_template_line_activity"
        ),
        CheckConstraint(
            "offset_days_from_previous >= 0 AND duration_days >= 0",
            name="ck_sr_milestone_template_line_non_negative",
        ),
        # A line cannot depend on itself; the cascade would not terminate.
        CheckConstraint(
            "previous_activity_id IS NULL OR previous_activity_id <> activity_id",
            name="ck_sr_milestone_template_line_no_self_dependency",
        ),
        Index("ix_sr_milestone_template_line_template", "template_id", "sequence"),
    )

    def __repr__(self) -> str:
        return f"<MilestoneTemplateLine({self.template_id}/{self.activity_id})>"


# ── Core aggregate: the study ─────────────────────────────────────────────────
#
# Spec 9.4 splits the legacy ~110-column `study` god object into five tables,
# exposed through the API as one aggregate. The split is by lifetime and by
# audience: identity changes rarely and everyone reads it; design is set once
# during costing; schedule moves constantly; financials are restricted to the
# `view_financials` verb; integration is written only by a sync process.


class Study(Chattered, BaseModel):
    """A research project for one client. The central entity.

    ``state`` is written by exactly one code path --
    ``services/transitions.py::change_state`` -- which validates every move
    against ``domain/state_machine.TRANSITIONS``. The legacy system maintained
    it ad hoc inside ``write()`` overrides, so "which moves are legal" was
    whatever the last override happened to allow.
    """

    __tablename__ = "sr_study"
    __chatter_model__ = "sr_study"
    #: The study's history. Chatter's listener posts a tracking entry whenever
    #: one of these changes, authored by the acting user -- so an ordinary field
    #: edit needs no code in the service at all. Adding a field here is the
    #: whole of "start recording it"; removing it is the whole of "stop".
    #:
    #: What the listener cannot see -- creates, deletions, bulk operations, and
    #: the 1:1 satellite tables, which have no thread of their own -- the
    #: services post explicitly through `services/chatter_log.py`.
    __chatter_track__ = {
        "study_number": "Study Number",
        "title": "Title",
        "state": "State",
        "status_id": "Status",
        "sale_order_id": "Sale Order",
        "sponsor_id": "Sponsor",
        "client_id": "Client",
        "salesperson_id": "Salesperson",
        "study_director_id": "Study Director",
        "external_study_director": "External Study Director",
        "study_coordinator_id": "Study Coordinator",
        "lead_technician_id": "Lead Technician",
        "agency_id": "Agency",
        "wip_status_id": "WIP Status",
        "is_glp": "GLP",
        "is_active": "Active",
    }
    __chatter_labels__ = {
        "state": {
            "blue_sky": "Blue Sky",
            "protocol_issued": "Protocol Issued",
            "report_typing": "Report Typing",
            "unaudited_draft_report_delivered": "Unaudited Draft Delivered",
            "draft_report_delivered": "Draft Report Delivered",
            "final_report_delivered": "Final Report Delivered",
            "completed": "Archived",
        }
    }

    study_number = Column(String(32), nullable=True)
    title = Column(String(500), nullable=False)

    # The quotation the study originates from. The FK points this way only:
    # `sales.SaleOrder` carries no back-reference, so `sales` stays unaware of
    # `study_radar` and the module dependency graph stays acyclic.
    sale_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # The organisation the work is performed for, and the one that pays. They
    # differ often enough that the legacy system derived `client` from the sale
    # order and kept `sponsor` separate.
    sponsor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=True,
    )
    client_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=True,
    )

    salesperson_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The GLP-accountable scientist. A regulated field: changing it requires a
    # reason, and the transition that assigns it requires a signature.
    study_director_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # A director from the sponsor's own organisation, not this tenant's staff —
    # so free text rather than a `users` FK, mirroring the legacy `ext_study_director`.
    external_study_director = Column(String(255), nullable=True)
    study_coordinator_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    lead_technician_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    agency_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )

    state = Column(
        Enum(StudyState, name="sr_study_state_enum", native_enum=True),
        nullable=False,
        default=StudyState.new,
        server_default=StudyState.new.value,
    )
    # Derived from milestones by domain/status_derivation.py and cached here so
    # the study list can filter and group without recomputing per row.
    # Recomputed whenever a milestone's actual completion changes; never edited
    # directly.
    status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # A manual finance override, independent of the derived status.
    wip_status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="SET NULL"),
        nullable=True,
    )

    is_glp = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    cancelled_reason = Column(Text, nullable=True)
    #: The state this study was in right before it was cancelled or archived,
    #: so "Uncancel"/"Unarchive" restore exactly that instead of guessing a
    #: default. Set in ``services/transitions.py::change_state`` whenever
    #: ``target`` is a terminal state; cleared once restored.
    state_before_terminal = Column(
        Enum(StudyState, name="sr_study_state_enum", native_enum=True),
        nullable=True,
    )

    # Optimistic locking (spec 9.7). Several roles edit one study at once -- a
    # coordinator shifting dates while a director reassigns themselves -- and
    # last-write-wins would silently discard one of them.
    version = Column(Integer, nullable=False, default=1, server_default="1")

    status = relationship("StudyStatus", foreign_keys=[status_id])
    wip_status = relationship("StudyStatus", foreign_keys=[wip_status_id])
    design = relationship(
        "StudyDesign",
        back_populates="study",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    schedule = relationship(
        "StudySchedule",
        back_populates="study",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    financials = relationship(
        "StudyFinancials",
        back_populates="study",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    integration = relationship(
        "StudyIntegration",
        back_populates="study",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    contributors = relationship(
        "StudyContributor",
        back_populates="study",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    change_orders = relationship(
        "StudyChangeOrder",
        back_populates="study",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudyChangeOrder.created_at",
    )
    invoice_schedule = relationship(
        "StudyInvoiceSchedule",
        back_populates="study",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudyInvoiceSchedule.sequence",
    )
    assumptions = relationship(
        "StudyAssumption",
        back_populates="study",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudyAssumption.sequence",
    )
    # RESTRICT rather than CASCADE on the FK: an advance is real money in a
    # liability account, and deleting a study must not silently take it with it.
    advances = relationship(
        "CustomerAdvance",
        back_populates="study",
        order_by="CustomerAdvance.received_date",
    )
    attachments = relationship(
        "StudyAttachment",
        back_populates="study",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="StudyAttachment.created_at",
    )

    __table_args__ = (
        # Spec 5.2. The legacy sequence rolled over past 999 by resetting to 2
        # and returning the literal "001", and nothing stopped the duplicate
        # reaching the table. Partial, because a study has no number until it
        # is won.
        Index(
            "uq_sr_study_number",
            "company_id",
            "study_number",
            unique=True,
            postgresql_where=text("study_number IS NOT NULL"),
        ),
        Index("ix_sr_study_company_state", "company_id", "state"),
        Index("ix_sr_study_company_status", "company_id", "status_id"),
        Index("ix_sr_study_company_director", "company_id", "study_director_id"),
        CheckConstraint("version >= 1", name="ck_sr_study_version_positive"),
    )

    def __repr__(self) -> str:
        return f"<Study({self.study_number or 'unnumbered'} [{self.state}])>"


class StudyDesign(BaseModel):
    """Classification and design: what is being tested, on what, and how.

    One row per study. Set during costing and rarely touched afterwards, which
    is why it is not on the hot ``sr_study`` row.
    """

    __tablename__ = "sr_study_design"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    # The three that compose a study number (spec 5.2).
    study_code_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=True,
    )
    site_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=True,
    )
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=True,
    )

    species_strain_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_species_strain.id", ondelete="SET NULL"),
        nullable=True,
    )
    species_count = Column(Integer, nullable=True)

    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    subtype_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    functional_endpoint_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    length_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    dose_route_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    duration_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    recovery_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    frequency_of_administration_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    guideline_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    post_in_life_duration_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    design_template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )

    is_pk_data_analysis = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_ecg_screening = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_tk_data_analysis = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    drf_vs_main = Column(String(32), nullable=True)

    # Identifiers other people give this study.
    sponsor_study_number = Column(String(64), nullable=True)
    enquiry_number = Column(String(64), nullable=True)
    reference_number = Column(String(64), nullable=True)  # the client's PO
    legacy_index_number = Column(String(64), nullable=True)

    study = relationship("Study", back_populates="design")

    def __repr__(self) -> str:
        return f"<StudyDesign({self.study_id})>"


class StudySchedule(BaseModel):
    """Every date on a study, plus the confirmations that gate the in-life phase.

    ``date_initiated`` and ``date_completed`` are written explicitly by the
    state transitions that cause them, not computed-and-stored. The legacy
    versions were stored computes whose declared dependencies did not include
    everything they read -- the same class of bug as the stale revenue totals.
    """

    __tablename__ = "sr_study_schedule"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    milestone_template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_milestone_template.id", ondelete="SET NULL"),
        nullable=True,
    )

    date_estimated_initiated = Column(Date, nullable=True)
    date_initiated = Column(Date, nullable=True)
    date_completed = Column(Date, nullable=True)
    date_in_life_end = Column(Date, nullable=True)

    date_costing_requested = Column(Date, nullable=True)
    date_costing_provided = Column(Date, nullable=True)
    date_scheduling_requested = Column(Date, nullable=True)
    date_scheduling_provided = Column(Date, nullable=True)
    date_study_director_requested = Column(Date, nullable=True)
    date_study_director_assigned = Column(Date, nullable=True)

    draft_report_due_date = Column(Date, nullable=True)
    draft_report_send_date_estimated = Column(Date, nullable=True)
    draft_report_send_date_actual = Column(Date, nullable=True)

    # Provantis Program Setup is confirmed separately by the coordinator and the
    # director; both are signed acts (spec 4.4, 9.1).
    # Who confirmed, and when. The legacy module set a bare boolean, so the
    # schedule said it had been agreed without saying by whom -- which is not a
    # confirmation anybody can rely on, and not a record an inspector accepts.
    pps_sc_confirmed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    pps_sc_confirmed_at = Column(DateTime(timezone=True), nullable=True)
    pps_sd_confirmed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    pps_sd_confirmed_at = Column(DateTime(timezone=True), nullable=True)

    is_pps_sc_confirmed = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_pps_sd_confirmed = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_exclude_from_mss = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    study = relationship("Study", back_populates="schedule")

    __table_args__ = (
        # Spec 9.7 asks for real date-ordering constraints. These are the pairs
        # where an inversion is unambiguously wrong: a thing cannot be provided
        # before it was requested.
        CheckConstraint(
            "date_costing_requested IS NULL OR date_costing_provided IS NULL "
            "OR date_costing_requested <= date_costing_provided",
            name="ck_sr_study_schedule_costing_order",
        ),
        CheckConstraint(
            "date_scheduling_requested IS NULL OR date_scheduling_provided IS NULL "
            "OR date_scheduling_requested <= date_scheduling_provided",
            name="ck_sr_study_schedule_scheduling_order",
        ),
        CheckConstraint(
            "date_study_director_requested IS NULL "
            "OR date_study_director_assigned IS NULL "
            "OR date_study_director_requested <= date_study_director_assigned",
            name="ck_sr_study_schedule_director_order",
        ),
        CheckConstraint(
            "date_initiated IS NULL OR date_completed IS NULL "
            "OR date_initiated <= date_completed",
            name="ck_sr_study_schedule_initiated_before_completed",
        ),
    )

    def __repr__(self) -> str:
        return f"<StudySchedule({self.study_id})>"


class StudyFinancials(BaseModel):
    """A study's money, minus the numbers that must never be cached.

    ``revenue_recognized``, ``revenue_invoiced`` and ``revenue_variance`` are
    deliberately ABSENT. The legacy system stored them, and their declared
    dependencies did not include the dates that bucket them, so editing a date
    left the totals wrong (spec 5.3, defect 3). They are computed on read by
    ``services/financials.py``; the only place they are ever persisted is
    ``sr_recognition_snapshot``, written once per report run and never updated.

    Money is ``Numeric(16, 2)`` per spec 3.5 -- never float. The accounting
    module stores ``Numeric(18, 6)``, so amounts crossing that boundary are
    quantized half-up to 2dp in ``services/accounting_bridge.py``.
    """

    __tablename__ = "sr_study_financials"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    currency = Column(String(3), nullable=False, default="USD", server_default="USD")

    # A snapshot taken when the study is won, not a live view of the quotation:
    # re-reading the sale order later would restate history every time sales
    # edited a closed quote.
    base_study_value = Column(
        Numeric(16, 2), nullable=False, default=0, server_default="0"
    )
    change_order_value = Column(
        Numeric(16, 2), nullable=False, default=0, server_default="0"
    )
    study_value = Column(Numeric(16, 2), nullable=False, default=0, server_default="0")

    # There is deliberately no `deferred_revenue_balance` column. Real money
    # received before an invoice exists lives in `sr_customer_advance`
    # (spec 9.3), and a study's unapplied balance is SUM(remaining_balance) over
    # those rows, summed on read. A column here would be a second figure for the
    # same money, free to drift from the liability account it is supposed to
    # mirror -- which is the shape of spec 5.3's third defect, in a new place.

    # A WIP/deferred-revenue rebalance's revenue leg: this study's own override
    # if set, else `sr_wip_settings.default_revenue_account_id` for the whole
    # company (`services/wip_posting.py::_resolve_revenue_account`). Studies
    # billed to different income accounts (different service lines, different
    # invoice `account_id`s) need their rebalance to land on the same account
    # their own invoices do -- `domain/revenue.py::plan_wip_posting`'s own
    # docstring is why that has to match for the posted figures to mean what
    # the report says they mean. RESTRICT, not SET NULL: silently falling
    # back to the company default on a deleted account would post to the
    # wrong account rather than failing loudly.
    revenue_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )

    is_accounting_information_verified = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    study = relationship("Study", back_populates="financials")

    __table_args__ = (
        # The invariant, enforced by the database rather than by remembering to
        # recompute both sides in every service that touches either.
        CheckConstraint(
            "study_value = base_study_value + change_order_value",
            name="ck_sr_study_financials_value_sums",
        ),
        CheckConstraint(
            "base_study_value >= 0",
            name="ck_sr_study_financials_non_negative",
        ),
    )

    def __repr__(self) -> str:
        return f"<StudyFinancials({self.study_id} {self.study_value})>"


class StudyIntegration(BaseModel):
    """External system identity.

    Neither the Odoo ETL nor the Salesforce sync is built yet. This table exists
    now so that when they are, they can be idempotent by natural key -- adding
    the columns at migration time would mean the first run has nothing to
    reconcile against.
    """

    __tablename__ = "sr_study_integration"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    external_system = Column(String(32), nullable=True)
    external_id = Column(String(64), nullable=True)

    salesforce_id = Column(String(64), nullable=True)
    salesforce_opportunity_number = Column(String(64), nullable=True)
    salesforce_mapping_state = Column(String(32), nullable=True)
    date_created_in_salesforce = Column(Date, nullable=True)
    date_last_modified_in_salesforce = Column(Date, nullable=True)

    sync_status = Column(
        String(32), nullable=False, default="not_synced", server_default="not_synced"
    )
    last_synced_at = Column(DateTime(timezone=True), nullable=True)

    study = relationship("Study", back_populates="integration")

    __table_args__ = (
        Index(
            "uq_sr_study_integration_external",
            "company_id",
            "external_system",
            "external_id",
            unique=True,
            postgresql_where=text("external_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<StudyIntegration({self.study_id})>"


class StudyContributor(BaseModel):
    """A role-typed person on a study, beyond the four named on ``sr_study``."""

    __tablename__ = "sr_study_contributor"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    contribution = Column(String(255), nullable=True)
    contributor_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Whether this person is printed on the Master Study Schedule.
    show_on_mss = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    study = relationship("Study", back_populates="contributors")

    __table_args__ = (
        UniqueConstraint(
            "study_id",
            "user_id",
            "contributor_type_id",
            name="uq_sr_study_contributor_role",
        ),
        Index("ix_sr_study_contributor_study", "study_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyContributor({self.study_id}/{self.user_id})>"


# ── Audit trail and electronic signature (spec 9.1) ───────────────────────────


class Signature(BaseModel):
    """A 21 CFR Part 11 electronic signature.

    Three things distinguish this from a click-through confirmation, and the
    regulation requires all three:

    * **Re-authentication.** ``services/esignature.py`` re-verifies the signer's
      password through ``core.security.verify_password`` before writing.
      Holding a session is not signing.
    * **Signed meaning.** ``signed_meaning`` stores the attestation as it was
      shown, so the record says what the signer agreed to rather than merely
      that they clicked.
    * **Tamper evidence.** ``content_hash`` fixes the state that was signed, and
      ``prev_hash`` chains to the previous signature on the same record, so
      altering an old one breaks every hash after it.
    """

    __tablename__ = "sr_signature"

    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    meaning = Column(
        Enum(SignatureMeaning, name="sr_signature_meaning_enum", native_enum=True),
        nullable=False,
    )
    signed_meaning = Column(Text, nullable=False)

    signer_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    signed_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reauth_method = Column(
        String(32), nullable=False, default="password", server_default="password"
    )
    reason = Column(Text, nullable=True)

    content_hash = Column(String(64), nullable=False)
    prev_hash = Column(String(64), nullable=True)
    hash = Column(String(64), nullable=False)

    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(512), nullable=True)

    __table_args__ = (
        Index("ix_sr_signature_entity", "entity_type", "entity_id", "signed_at"),
        Index("ix_sr_signature_company_time", "company_id", "signed_at"),
    )

    def __repr__(self) -> str:
        return f"<Signature({self.entity_type}/{self.entity_id} {self.meaning})>"


# ── Chatter registration (after the class definitions) ────────────────────────
#
# Chatter provides the discussion thread and follower notifications users know
# from HR and Partners. `app_name` must match permissions.py, so a caller who
# can read a study can read its thread and no more.
register_chatter_model(Study, app_name="study_radar", title_field="study_number")


# ── Animal groups ─────────────────────────────────────────────────────────────
#
# Study design, not custody: which animals are dosed, in what groups. The
# substance registers live in their own module (`substance_tracker`), which
# references studies but is referenced by none of this.


class AnimalGroup(BaseModel):
    """A dosing group on a study."""

    __tablename__ = "sr_animal_group"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(128), nullable=False)
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    male_count = Column(Integer, nullable=False, default=0, server_default="0")
    female_count = Column(Integer, nullable=False, default=0, server_default="0")
    sequence = Column(Integer, nullable=False, default=10, server_default="10")

    __table_args__ = (
        UniqueConstraint("study_id", "name", name="uq_sr_animal_group_name"),
        CheckConstraint(
            "male_count >= 0 AND female_count >= 0",
            name="ck_sr_animal_group_counts_non_negative",
        ),
        Index("ix_sr_animal_group_study", "study_id", "sequence"),
    )

    def __repr__(self) -> str:
        return f"<AnimalGroup({self.study_id}/{self.name})>"


# ── Milestones ────────────────────────────────────────────────────────────────
#
# A milestone is one dated activity on one study. Milestones drive the study's
# status (spec 5.1), and through it the recognised revenue — which is why the
# constraints below are at the database rather than in a service that could be
# bypassed by an import.


class MilestoneRelation(str, enum.Enum):
    """How one milestone's dates constrain another's.

    The legacy system had two separate implementations of this — one for study
    milestones, one for the pre-sale estimate rows — with identical fields and a
    0-3 integer for the relation. Named values, one table.
    """

    finish_to_start = "fs"
    start_to_start = "ss"
    finish_to_finish = "ff"
    start_to_finish = "sf"


class ChangeRequestStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class StudyMilestone(Chattered, BaseModel):
    """One dated activity on a study.

    The requested-date fields the legacy model carried
    (``requested_date_estimated_start`` / ``_completion`` /
    ``reason_for_requested_date_changes``) are deliberately absent. A request to
    move a date is a thing that happens, with someone asking and someone
    deciding — spec 5.5 asks for it as a first-class entity, and loose fields on
    the milestone cannot record who approved what, or that a request was
    refused. See ``MilestoneDateChangeRequest``.
    """

    __tablename__ = "sr_study_milestone"
    __chatter_model__ = "sr_study_milestone"
    #: Deliberately no `__chatter_track__`. A milestone is read, and asked
    #: about, as part of its study -- nobody opens one on its own -- so
    #: `services/milestones.py` posts its changes to the *study's* thread. Left
    #: to the listener they would land on a thread of the milestone's own, and
    #: "what happened to this study" would be a hunt through forty sub-records
    #: instead of one list.

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    activity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_activity.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: Denormalised from the activity so status derivation can order and group
    #: without a join on every row. Set at generation and kept in step by
    #: services/milestones.py if the activity is ever re-pointed.
    status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=10)
    is_core_milestone = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    date_estimated_start = Column(Date, nullable=True)
    date_estimated_completion = Column(Date, nullable=True)
    date_actual_start = Column(Date, nullable=True)
    #: The single field status derivation reads. A milestone is incomplete iff
    #: this is NULL — never compared against True or False, which is what made
    #: the legacy implementation so hard to follow.
    date_actual_completion = Column(Date, nullable=True)

    #: The sibling milestone whose timeline this one is held to, when
    #: ``is_enforce_related_timeline`` is set.
    related_milestone_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_milestone.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_enforce_related_timeline = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    user_responsible_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Forces the invoice schedule for this status even if the status is not
    #: fully complete. The legacy escape hatch, kept because finance uses it.
    bill_milestone = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")

    change_requests = relationship(
        "MilestoneDateChangeRequest",
        back_populates="milestone",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="MilestoneDateChangeRequest.created_at",
    )

    __table_args__ = (
        # Spec 9.7. One milestone per activity per study — the legacy system had
        # no such constraint, so regenerating a study's defaults silently
        # doubled them.
        UniqueConstraint(
            "study_id", "activity_id", name="uq_sr_study_milestone_activity"
        ),
        # Spec 9.7 asks for real date-ordering constraints. A window that ends
        # before it starts is not a schedule, and the Gantt cannot draw it.
        CheckConstraint(
            "date_estimated_start IS NULL OR date_estimated_completion IS NULL "
            "OR date_estimated_start <= date_estimated_completion",
            name="ck_sr_study_milestone_estimated_order",
        ),
        CheckConstraint(
            "date_actual_start IS NULL OR date_actual_completion IS NULL "
            "OR date_actual_start <= date_actual_completion",
            name="ck_sr_study_milestone_actual_order",
        ),
        # A milestone cannot be its own predecessor.
        CheckConstraint(
            "related_milestone_id IS NULL OR related_milestone_id <> id",
            name="ck_sr_study_milestone_no_self_relation",
        ),
        Index("ix_sr_study_milestone_study", "study_id", "sequence"),
        # Status derivation reads (study, sequence, completion) for every
        # milestone on a study, on every status recompute.
        Index(
            "ix_sr_study_milestone_derivation",
            "study_id",
            "sequence",
            "date_actual_completion",
        ),
        Index("ix_sr_study_milestone_status", "company_id", "status_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyMilestone({self.study_id}/{self.activity_id})>"


class MilestoneDependency(BaseModel):
    """A scheduling link between two milestones, for the Gantt.

    Replaces both legacy link models — ``study.depending.milestone`` for study
    milestones and ``study_activity.depending_tasks`` for the pre-sale estimate
    rows — which were the same concept implemented twice.
    """

    __tablename__ = "sr_milestone_dependency"

    predecessor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
        nullable=False,
    )
    successor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_type = Column(
        Enum(MilestoneRelation, name="sr_milestone_relation_enum", native_enum=True),
        nullable=False,
        default=MilestoneRelation.finish_to_start,
    )
    #: Business days to wait after the predecessor's edge. May be negative: an
    #: activity can legitimately overlap the one before it.
    lag_days = Column(Integer, nullable=False, default=0, server_default="0")

    predecessor = relationship("StudyMilestone", foreign_keys=[predecessor_id])
    successor = relationship("StudyMilestone", foreign_keys=[successor_id])

    __table_args__ = (
        UniqueConstraint(
            "predecessor_id", "successor_id", name="uq_sr_milestone_dependency_pair"
        ),
        # A one-step cycle, caught by the database. Longer cycles are caught in
        # services/milestones.py, which can see the whole graph.
        CheckConstraint(
            "predecessor_id <> successor_id",
            name="ck_sr_milestone_dependency_not_self",
        ),
        Index("ix_sr_milestone_dependency_successor", "successor_id"),
    )

    def __repr__(self) -> str:
        return f"<MilestoneDependency({self.predecessor_id}->{self.successor_id})>"


class MilestoneDateChangeRequest(BaseModel):
    """A request to move a milestone's estimated dates, and its decision.

    Spec 5.5. The legacy version was three loose fields on the milestone, which
    could record what was wanted but not who approved it, not when, and not that
    a request had ever been refused — the approve action simply copied the
    requested dates across and blanked the fields, leaving no trace.
    """

    __tablename__ = "sr_milestone_date_change_request"

    milestone_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_milestone.id", ondelete="CASCADE"),
        nullable=False,
    )
    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    requested_estimated_start = Column(Date, nullable=True)
    requested_estimated_completion = Column(Date, nullable=True)
    #: Not nullable. A date change without a stated reason is the thing this
    #: entity exists to prevent.
    reason = Column(Text, nullable=False)

    status = Column(
        Enum(
            ChangeRequestStatus,
            name="sr_change_request_status_enum",
            native_enum=True,
        ),
        nullable=False,
        default=ChangeRequestStatus.pending,
        server_default=ChangeRequestStatus.pending.value,
    )
    decided_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)

    milestone = relationship("StudyMilestone", back_populates="change_requests")

    __table_args__ = (
        CheckConstraint(
            "requested_estimated_start IS NULL "
            "OR requested_estimated_completion IS NULL "
            "OR requested_estimated_start <= requested_estimated_completion",
            name="ck_sr_change_request_date_order",
        ),
        # Asking for nothing is not a request.
        CheckConstraint(
            "requested_estimated_start IS NOT NULL "
            "OR requested_estimated_completion IS NOT NULL",
            name="ck_sr_change_request_has_a_date",
        ),
        # A decision needs a decider, and a pending request has neither.
        CheckConstraint(
            "(status = 'pending' AND decided_by_id IS NULL AND decided_at IS NULL) "
            "OR (status <> 'pending' AND decided_at IS NOT NULL)",
            name="ck_sr_change_request_decision_consistent",
        ),
        Index(
            "ix_sr_change_request_milestone_status",
            "milestone_id",
            "status",
        ),
        Index("ix_sr_change_request_company_status", "company_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<MilestoneDateChangeRequest({self.milestone_id} [{self.status}])>"


register_chatter_model(StudyMilestone, app_name="study_radar", title_field="id")


# ── Commercial: change orders, invoice schedule, assumptions (spec 4.2, 5.4) ──


class ChangeOrderStatus(str, enum.Enum):
    draft = "draft"
    approved = "approved"
    cancelled = "cancelled"


class StudyChangeOrder(Chattered, BaseModel):
    """Work agreed after the study was won.

    Its value rolls into ``sr_study_financials.change_order_value`` only once
    approved. A draft is a proposal, and a proposal that moved the study's value
    would move recognised revenue with it -- the legacy model carried no status
    at all, so every half-finished change order did exactly that.
    """

    __tablename__ = "sr_study_change_order"
    __chatter_model__ = "sr_study_change_order"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    #: Kept in step with the lines by ``services/change_orders.py``, the same way
    #: ``study_value`` is kept in step with its parts.
    total_value = Column(Numeric(16, 2), nullable=False, default=0, server_default="0")
    status = Column(
        Enum(ChangeOrderStatus, name="sr_change_order_status_enum", native_enum=True),
        nullable=False,
        default=ChangeOrderStatus.draft,
        server_default=ChangeOrderStatus.draft.value,
    )
    approved_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")

    study = relationship("Study", back_populates="change_orders")
    lines = relationship(
        "StudyChangeOrderLine",
        back_populates="change_order",
        cascade="all, delete-orphan",
        order_by="StudyChangeOrderLine.sequence",
    )
    invoice_schedule = relationship(
        "StudyInvoiceSchedule", back_populates="change_order"
    )

    __table_args__ = (
        # An approval needs an approver, and an unapproved order must carry no
        # trace of one. The legacy module recorded neither.
        CheckConstraint(
            "(status = 'approved' AND approved_at IS NOT NULL) "
            "OR (status <> 'approved' AND approved_by_id IS NULL "
            "AND approved_at IS NULL)",
            name="ck_sr_change_order_approval_consistent",
        ),
        Index("ix_sr_change_order_study", "study_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<StudyChangeOrder({self.name} {self.total_value} [{self.status}])>"


class StudyChangeOrderLine(BaseModel):
    """One costed item on a change order."""

    __tablename__ = "sr_study_change_order_line"

    change_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_change_order.id", ondelete="CASCADE"),
        nullable=False,
    )
    description = Column(Text, nullable=False)
    price = Column(Numeric(16, 2), nullable=False, default=0, server_default="0")
    sequence = Column(Integer, nullable=False, default=10, server_default="10")

    change_order = relationship("StudyChangeOrder", back_populates="lines")

    __table_args__ = (
        # A negative line is a credit, and a credit against a study is a credit
        # note through accounting -- not a line that quietly reduces its value.
        CheckConstraint(
            "price >= 0", name="ck_sr_change_order_line_price_non_negative"
        ),
        Index("ix_sr_change_order_line_order", "change_order_id", "sequence"),
    )

    def __repr__(self) -> str:
        return f"<StudyChangeOrderLine({self.price})>"


class InvoiceScheduleTemplate(BaseModel):
    """A billing stage: "40% at Protocol Issued".

    Configuration, not per-study data. ``services/invoice_schedule.py``
    instantiates these into ``sr_study_invoice_schedule`` containers.
    """

    __tablename__ = "sr_invoice_schedule_template"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    percentage = Column(Numeric(5, 2), nullable=False)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    #: The status whose arrival makes this stage billable.
    status_to_invoice_at_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
        nullable=True,
    )
    is_default = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    status_to_invoice_at = relationship("StudyStatus")
    study_types = relationship(
        "InvoiceScheduleTemplateStudyType",
        back_populates="template",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_invoice_template_code"),
        CheckConstraint(
            "percentage >= 0 AND percentage <= 100",
            name="ck_sr_invoice_template_percentage_range",
        ),
        Index("ix_sr_invoice_template_company_active", "company_id", "is_active"),
    )

    def __repr__(self) -> str:
        return f"<InvoiceScheduleTemplate({self.code} {self.percentage}%)>"


class InvoiceScheduleTemplateStudyType(BaseModel):
    """Which study types a billing stage applies to.

    No rows means "every type". Requiring every type to be enumerated would make
    adding a study type silently stop billing it.
    """

    __tablename__ = "sr_invoice_schedule_template_study_type"

    template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_invoice_schedule_template.id", ondelete="CASCADE"),
        nullable=False,
    )
    study_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="CASCADE"),
        nullable=False,
    )

    template = relationship("InvoiceScheduleTemplate", back_populates="study_types")

    __table_args__ = (
        UniqueConstraint(
            "template_id", "study_type_id", name="uq_sr_invoice_template_type"
        ),
    )


class StudyInvoiceSchedule(BaseModel):
    """One billable container on one study.

    ``amount_to_invoice`` is persisted at generation time rather than derived on
    read: a later ``resync-base-value`` must not silently restate what a sponsor
    already agreed, and once an invoice exists the container has to keep matching
    it.

    ``needs_invoicing`` is recomputed deterministically from the study's status
    sequence and whether an invoice already exists. The legacy equivalent matched
    on ``price_subtotal`` and parsed invoice label text with BeautifulSoup.
    """

    __tablename__ = "sr_study_invoice_schedule"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    template_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_invoice_schedule_template.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: Set when this container bills a change order rather than the base value.
    change_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_change_order.id", ondelete="CASCADE"),
        nullable=True,
    )
    name = Column(String(255), nullable=False)
    percentage = Column(Numeric(5, 2), nullable=False, default=0, server_default="0")
    amount_to_invoice = Column(
        Numeric(16, 2), nullable=False, default=0, server_default="0"
    )
    status_to_invoice_at_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_status.id", ondelete="RESTRICT"),
        nullable=True,
    )
    needs_invoicing = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: The customer invoice this container was billed on. This column is the ONLY
    #: join between a study and an accounting document -- the legacy link was a
    #: generic "any accounting document" relation, which is how payments and
    #: transfers came to inflate revenue (spec 5.3, defect 2).
    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    estimated_date = Column(Date, nullable=True)
    #: Captured from the driving milestones when the invoice is raised, so the
    #: container still says what period it covered after the schedule moves on.
    start_date = Column(Date, nullable=True)
    completion_date = Column(Date, nullable=True)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")

    study = relationship("Study", back_populates="invoice_schedule")
    change_order = relationship("StudyChangeOrder", back_populates="invoice_schedule")
    template = relationship("InvoiceScheduleTemplate")
    status_to_invoice_at = relationship("StudyStatus")

    __table_args__ = (
        CheckConstraint(
            "percentage >= 0 AND percentage <= 100",
            name="ck_sr_invoice_schedule_percentage_range",
        ),
        CheckConstraint(
            "amount_to_invoice >= 0",
            name="ck_sr_invoice_schedule_amount_non_negative",
        ),
        # An invoiced container is not waiting to be invoiced. Enforced at the
        # database because the flag drives the finance work queue, and a
        # container that appeared on it twice would be billed twice.
        CheckConstraint(
            "NOT (needs_invoicing AND invoice_id IS NOT NULL)",
            name="ck_sr_invoice_schedule_not_both",
        ),
        # Generating the schedule twice must not double it. Partial, because
        # several ad-hoc containers may legitimately carry no template.
        Index(
            "uq_sr_invoice_schedule_generated",
            "study_id",
            "template_id",
            "change_order_id",
            unique=True,
            postgresql_where=text("template_id IS NOT NULL"),
        ),
        Index("ix_sr_invoice_schedule_study", "study_id", "sequence"),
        Index("ix_sr_invoice_schedule_queue", "company_id", "needs_invoicing"),
        Index("ix_sr_invoice_schedule_invoice", "invoice_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyInvoiceSchedule({self.name} {self.percentage}%)>"


class StudyAssumption(BaseModel):
    """A costing assumption: either a study-type default or one study's own.

    ``study_id IS NULL`` marks a default. A study's assumptions are copied from
    those defaults rather than referencing them, so that editing a default later
    does not restate what a sponsor already agreed to.
    """

    __tablename__ = "sr_study_assumption"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=True,
    )
    study_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    text_body = Column(Text, nullable=False)
    is_default = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")

    study = relationship("Study", back_populates="assumptions")

    __table_args__ = (
        # A default belongs to a study type, not to a study.
        CheckConstraint(
            "(is_default AND study_id IS NULL) "
            "OR (NOT is_default AND study_id IS NOT NULL)",
            name="ck_sr_assumption_default_has_no_study",
        ),
        Index("ix_sr_assumption_study", "study_id", "sequence"),
        Index("ix_sr_assumption_defaults", "company_id", "is_default", "study_type_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyAssumption({self.sequence})>"


register_chatter_model(StudyChangeOrder, app_name="study_radar", title_field="name")


# ── Customer advances (spec 9.3) ──────────────────────────────────────────────


class AdvanceStatus(str, enum.Enum):
    """Where an advance's money has got to.

    Derived from ``remaining_balance`` rather than set by hand, except for
    ``closed``, which is a decision somebody makes about a remainder that will
    never be applied -- refunded, or written off.

    The plan sketched a fifth value, ``recognized``, for an advance consumed by
    direct revenue recognition rather than against invoices. It is not here,
    because how an advance was consumed is a property of each
    ``StudyAdvanceApplication`` row and an advance may legitimately have both
    kinds. A status trying to encode it would simply be wrong for those, and
    would be a second source of truth that could disagree with the rows.
    """

    open = "open"
    partially_applied = "partially_applied"
    applied = "applied"
    closed = "closed"


class AdvanceAppliedTo(str, enum.Enum):
    """What an application of an advance was set against."""

    #: Settles part of a customer invoice: DR deposits liability, CR receivable.
    invoice = "invoice"
    #: Taken to revenue with no invoice: DR deposits liability, CR revenue.
    direct_recognition = "direct_recognition"


class CustomerAdvance(Chattered, BaseModel):
    """Money received from a sponsor before any invoice exists (spec 9.3).

    The legacy system could not express this at all. It inferred "deferred
    revenue" from ``invoiced > recognised``, which is a different thing: that
    figure says a study was billed ahead of the work, not that cash is sitting
    against it. A real advance is a liability -- the sponsor's money, held --
    and it has an accounting entry of its own.

    ``remaining_balance`` is a stored running figure rather than a computed one,
    and deliberately: it is the balance of a liability account, the CHECK below
    is what makes overdrawing it impossible, and a sum over applications could
    not be constrained that way. Everything *derived* from it -- the study's
    unapplied balance, the WIP report's column -- is summed live.
    """

    __tablename__ = "sr_customer_advance"
    __chatter_model__ = "sr_customer_advance"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="RESTRICT"),
        nullable=False,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    amount = Column(Numeric(16, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="USD", server_default="USD")
    received_date = Column(Date, nullable=False)
    reference = Column(String(255), nullable=True)

    #: The customer-deposits liability the money is held in. Kept on the row
    #: because every later application has to credit its way back out of the
    #: same account, whatever the configuration says by then.
    liability_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: The receipt posting: DR bank, CR customer deposits.
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    remaining_balance = Column(Numeric(16, 2), nullable=False)
    status = Column(
        Enum(AdvanceStatus, name="sr_advance_status_enum", native_enum=True),
        nullable=False,
        default=AdvanceStatus.open,
        server_default=AdvanceStatus.open.value,
    )
    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")

    study = relationship("Study", back_populates="advances")
    applications = relationship(
        "StudyAdvanceApplication",
        back_populates="advance",
        cascade="all, delete-orphan",
        order_by="StudyAdvanceApplication.applied_at",
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_sr_advance_amount_positive"),
        # The guard that matters. An advance cannot be applied for more than was
        # received, and the database says so rather than a service remembering
        # to check -- the legacy negative-stock guards were commented out in
        # every substance model, which is what that looks like in practice.
        CheckConstraint(
            "remaining_balance >= 0 AND remaining_balance <= amount",
            name="ck_sr_advance_balance_within_amount",
        ),
        Index("ix_sr_advance_study", "study_id", "status"),
        Index("ix_sr_advance_company_status", "company_id", "status"),
        Index("ix_sr_advance_partner", "company_id", "partner_id"),
    )

    def __repr__(self) -> str:
        return f"<CustomerAdvance({self.amount} rem {self.remaining_balance})>"


class StudyAdvanceApplication(BaseModel):
    """One use of an advance: against an invoice, or straight to revenue.

    Append-only in practice. Reversing an application is a new row rather than
    a deletion, so the liability account's history and this table still agree.
    """

    __tablename__ = "sr_advance_application"

    advance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_customer_advance.id", ondelete="CASCADE"),
        nullable=False,
    )
    applied_to = Column(
        Enum(AdvanceAppliedTo, name="sr_advance_applied_to_enum", native_enum=True),
        nullable=False,
    )
    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=True,
    )
    amount = Column(Numeric(16, 2), nullable=False)
    applied_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    applied_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    #: The posting this application made: DR deposits liability, CR receivable
    #: or revenue.
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = Column(Text, nullable=True)

    advance = relationship("CustomerAdvance", back_populates="applications")

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_sr_advance_application_positive"),
        # Spec 9.3's mutual exclusivity, in Postgres rather than only in a
        # service: an application against an invoice must name one, and a direct
        # recognition must not. Either half alone would post to the wrong
        # account.
        CheckConstraint(
            "(applied_to = 'invoice' AND invoice_id IS NOT NULL) "
            "OR (applied_to = 'direct_recognition' AND invoice_id IS NULL)",
            name="ck_sr_advance_application_target",
        ),
        Index("ix_sr_advance_application_advance", "advance_id", "applied_at"),
        Index("ix_sr_advance_application_invoice", "invoice_id"),
    )

    def __repr__(self) -> str:
        return f"<StudyAdvanceApplication({self.applied_to} {self.amount})>"


register_chatter_model(CustomerAdvance, app_name="study_radar", title_field="reference")


# ── WIP / deferred-revenue posting ──────────────────────────────────────────


class WipSettings(BaseModel):
    """Get-or-created, one row per company — mirrors `pt_costing.CostingSettings`'s
    shape, with an actual `UniqueConstraint` on `company_id` rather than that
    module's convention-only guarantee: a double-insert race here would let
    two different account configurations both claim to be "the" settings for
    a company, which is a worse failure for financial posting config than it
    is for a costing default.

    All four columns are nullable so the row can exist before an admin
    configures it; `services/wip_posting.py` 422s with a clear message if any
    is still unset at posting time rather than letting `None` reach
    `accounting`'s own FK validation.
    """

    __tablename__ = "sr_wip_settings"

    #: Asset account the earned-but-unbilled balance is debited to.
    wip_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: Liability account the billed-but-unearned balance is credited to.
    deferred_revenue_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: The balancing leg of every posting (§WipSettings docstring, and
    #: `domain/revenue.py::WipPostingPlan`).
    default_revenue_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_sr_wip_settings_company"),
    )


class StudyWipEntry(BaseModel):
    """One rebalance posting for one study (spec 7's `sr_study_wip_entries`,
    extended with the amounts themselves rather than left as a bare link —
    summing `wip_delta`/`deferred_delta` across a study's own rows is how
    `services/wip_posting.py` knows what is already "booked" without having
    to re-parse `account_move_lines` back out of a move that may combine
    both legs in one entry (§WipPostingPlan).

    `study_id` is RESTRICT, matching `CustomerAdvance.study_id` right above —
    a study with a posting history keeps it even if someone tries to delete
    the study.
    """

    __tablename__ = "sr_study_wip_entries"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: SET NULL, not RESTRICT or CASCADE: this row is the audit record of a
    #: rebalance even if the posted move is later voided by hand in
    #: `accounting` directly (which this module has no "void" action of its
    #: own for — see the module docstring).
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    as_of_date = Column(Date, nullable=False)
    wip_delta = Column(Numeric(16, 2), nullable=False, default=0)
    deferred_delta = Column(Numeric(16, 2), nullable=False, default=0)
    revenue_delta = Column(Numeric(16, 2), nullable=False, default=0)

    __table_args__ = (
        Index("ix_sr_study_wip_entries_study", "company_id", "study_id", "as_of_date"),
    )

    def __repr__(self) -> str:
        return (
            f"<StudyWipEntry(wip={self.wip_delta} deferred={self.deferred_delta} "
            f"revenue={self.revenue_delta})>"
        )


# ── Reports and recognition snapshots (spec 7, 9.2, 9.6) ──────────────────────


class ReportType(str, enum.Enum):
    """The reports the business runs.

    Keyed on stable codes, like everything else in the module: the legacy
    reports were selected by their display names, so renaming one in the UI
    changed which query ran.
    """

    wip_deferred_revenue = "wip_deferred_revenue"
    #: Studies on a prior run that are absent from this one. Reads two runs'
    #: snapshots, which is why snapshots exist as rows rather than as a sheet.
    not_on_prior_run = "not_on_prior_run"
    predicted_revenue = "predicted_revenue"
    predicted_quotation_sent = "predicted_quotation_sent"
    master_study_schedule = "master_study_schedule"
    study_financial = "study_financial"


class ReportStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class ReportFormat(str, enum.Enum):
    xlsx = "xlsx"
    pdf = "pdf"
    csv = "csv"


class ReportRun(BaseModel):
    """One execution of one report (spec 7, 9.6).

    The legacy reports built entire workbooks inside the request, which is why
    the Master Study Schedule timed out often enough that people stopped running
    it -- and why nobody noticed it had been broken for months (it called a
    method that was commented out).

    A run is a row first and an artifact second. The row records what was asked
    for, by whom, when, and what happened; the artifact is written to
    ``core/storage.py`` and referenced. A failure therefore leaves evidence
    rather than a blank screen.

    **Reproducibility is structural** (spec 9.6): ``params`` must carry
    ``as_of_date``, and every builder takes only ``(db, params)``. Nothing in a
    builder may read the clock, so the same report and the same as-of date
    produce byte-identical output whenever they are run.
    """

    __tablename__ = "sr_report_run"

    report_type = Column(
        Enum(ReportType, name="sr_report_type_enum", native_enum=True), nullable=False
    )
    #: Must carry ``as_of_date``. Validated in the service rather than by a
    #: CHECK, because the rest of the shape differs per report.
    params = Column(JSONB, nullable=False, server_default="{}")
    status = Column(
        Enum(ReportStatus, name="sr_report_status_enum", native_enum=True),
        nullable=False,
        default=ReportStatus.pending,
        server_default=ReportStatus.pending.value,
    )
    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    requested_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    output_backend = Column(String(16), nullable=True)
    output_key = Column(String(512), nullable=True)
    output_format = Column(
        Enum(ReportFormat, name="sr_report_format_enum", native_enum=True),
        nullable=True,
    )
    output_filename = Column(String(255), nullable=True)
    row_count = Column(Integer, nullable=True)

    #: The run this one is compared against. Drives the delta sheets, and is
    #: what ``not_on_prior_run`` reads.
    previous_run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_report_run.id", ondelete="SET NULL"),
        nullable=True,
    )

    snapshots = relationship(
        "RecognitionSnapshot",
        back_populates="report_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        # A finished run has to say when, and a failed one has to say why.
        CheckConstraint(
            "(status IN ('pending', 'running') AND finished_at IS NULL) "
            "OR (status IN ('succeeded', 'failed') AND finished_at IS NOT NULL)",
            name="ck_sr_report_run_finished_consistent",
        ),
        CheckConstraint(
            "status <> 'failed' OR error_message IS NOT NULL",
            name="ck_sr_report_run_failure_has_a_reason",
        ),
        # An artifact is two halves of one fact.
        CheckConstraint(
            "(output_backend IS NULL AND output_key IS NULL) "
            "OR (output_backend IS NOT NULL AND output_key IS NOT NULL)",
            name="ck_sr_report_run_artifact_complete",
        ),
        Index("ix_sr_report_run_company_type", "company_id", "report_type", "status"),
        Index("ix_sr_report_run_requested", "company_id", "requested_at"),
    )

    def __repr__(self) -> str:
        return f"<ReportRun({self.report_type} [{self.status}])>"


class RecognitionSnapshot(BaseModel):
    """One study's revenue, frozen at the moment a report ran (spec 9.2).

    **The only place recognised revenue is ever persisted.** Written once, never
    updated -- an inspector asking "what did the March report say" must get
    March's answer, not a recomputation against today's milestone dates.

    That is the whole reason these are rows rather than cells in a spreadsheet:
    a filed figure has to survive the study moving on, and the delta sheets need
    to read a prior run's numbers without rebuilding it.

    Note this does not reintroduce spec 5.3's third defect. A snapshot is not a
    cache: nothing reads it to answer "what is this study's revenue now", and
    the live path (``services/financials.py``) never consults it.
    """

    __tablename__ = "sr_recognition_snapshot"

    report_run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_report_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    # RESTRICT: a study cannot be deleted out from under a filed snapshot.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="RESTRICT"),
        nullable=False,
    )
    as_of_date = Column(Date, nullable=False)

    #: Identity as it read at the time. Denormalised deliberately: the point of
    #: a snapshot is that it still means something when the study has changed.
    study_number = Column(String(32), nullable=True)
    study_title = Column(String(500), nullable=True)
    status_code = Column(String(64), nullable=True)
    currency = Column(String(3), nullable=False, default="USD", server_default="USD")

    study_value = Column(Numeric(16, 2), nullable=False)
    base_study_value = Column(Numeric(16, 2), nullable=False)
    percent_complete = Column(Numeric(5, 2), nullable=False)
    revenue_recognized = Column(Numeric(16, 2), nullable=False)
    #: Recognised against the base value alone, excluding change orders -- the
    #: figure the legacy WIP report showed beside the total.
    base_revenue_recognized = Column(Numeric(16, 2), nullable=False)
    revenue_invoiced = Column(Numeric(16, 2), nullable=False)
    revenue_variance = Column(Numeric(16, 2), nullable=False)
    unapplied_advance_balance = Column(
        Numeric(16, 2), nullable=False, default=0, server_default="0"
    )

    frozen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    report_run = relationship("ReportRun", back_populates="snapshots")

    __table_args__ = (
        UniqueConstraint(
            "report_run_id", "study_id", name="uq_sr_recognition_snapshot_run_study"
        ),
        Index("ix_sr_recognition_snapshot_study", "study_id", "as_of_date"),
        Index("ix_sr_recognition_snapshot_run", "report_run_id"),
    )

    def __repr__(self) -> str:
        return f"<RecognitionSnapshot({self.study_number} @{self.as_of_date})>"


class SavedView(BaseModel):
    """A named set of filters on one screen (spec 6).

    ``params`` is whatever the screen's filter bar produced. Deliberately
    untyped: a saved view that had to be migrated every time a filter was added
    would be abandoned, and the URL-filter layer already treats these as opaque.
    """

    __tablename__ = "sr_saved_view"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    #: Which screen the view belongs to, e.g. ``studies`` or ``invoice_queue``.
    screen_key = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    params = Column(JSONB, nullable=False, server_default="{}")
    is_shared = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    __table_args__ = (
        UniqueConstraint("user_id", "screen_key", "name", name="uq_sr_saved_view_name"),
        Index("ix_sr_saved_view_lookup", "company_id", "screen_key", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<SavedView({self.screen_key}/{self.name})>"


# ── Provantis Program Setup (spec 4.4) ────────────────────────────────────────


class PpsProgram(BaseModel):
    """A named programme of in-life work, with a per-species time cost.

    The legacy model carried ``time_required_per_animal`` and computed nothing
    from it — the field existed and meant nothing. Here it drives the resourcing
    estimate, which is the only reason to record it.
    """

    __tablename__ = "sr_pps_program"

    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    species_times = relationship(
        "PpsProgramSpeciesTime",
        back_populates="program",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_sr_pps_program_code"),
        Index("ix_sr_pps_program_company_active", "company_id", "is_active"),
    )

    def __repr__(self) -> str:
        return f"<PpsProgram({self.code})>"


class PpsProgramSpeciesTime(BaseModel):
    """How long one programme takes per animal, for one species."""

    __tablename__ = "sr_pps_program_species_time"

    program_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_pps_program.id", ondelete="CASCADE"),
        nullable=False,
    )
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=False,
    )
    minutes_per_animal = Column(Numeric(8, 2), nullable=False)

    program = relationship("PpsProgram", back_populates="species_times")

    __table_args__ = (
        UniqueConstraint("program_id", "species_id", name="uq_sr_pps_program_species"),
        CheckConstraint(
            "minutes_per_animal >= 0", name="ck_sr_pps_minutes_non_negative"
        ),
    )


class PpsLine(Chattered, BaseModel):
    """One programme scheduled against one study.

    ``frequency_mode`` is a single enum. The legacy model carried both a
    ``frequency_type`` selection and a ``frequency_type_id`` many2one to a
    lookup table -- two representations of the same fact, free to disagree, and
    they did.
    """

    __tablename__ = "sr_pps_line"
    __chatter_model__ = "sr_pps_line"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    program_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_pps_program.id", ondelete="RESTRICT"),
        nullable=False,
    )
    frequency_mode = Column(
        Enum(FrequencyMode, name="sr_pps_frequency_mode_enum", native_enum=True),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")

    program = relationship("PpsProgram")
    frequencies = relationship(
        "PpsLineFrequency",
        back_populates="line",
        cascade="all, delete-orphan",
        order_by="PpsLineFrequency.value",
    )
    time_slots = relationship(
        "PpsLineTimeSlot", back_populates="line", cascade="all, delete-orphan"
    )
    animal_groups = relationship(
        "PpsLineAnimalGroup", back_populates="line", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("study_id", "program_id", name="uq_sr_pps_line_study_program"),
        Index("ix_sr_pps_line_study", "study_id", "sequence"),
    )

    def __repr__(self) -> str:
        return f"<PpsLine({self.study_id} {self.frequency_mode})>"


class PpsLineFrequency(BaseModel):
    """One frequency value on a line.

    An **integer owned by its line**, not a shared record whose ``name`` is a
    float. The legacy frequencies lived in a global table, so correcting a typo
    on one silently changed every study that referenced it; and being floats,
    "day 2.5 of the week" was expressible.

    What the number means depends on the line's ``frequency_mode``, and
    ``domain/pps.py`` is where that is enforced rather than in a help string.
    """

    __tablename__ = "sr_pps_line_frequency"

    line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
        nullable=False,
    )
    value = Column(Integer, nullable=False)

    line = relationship("PpsLine", back_populates="frequencies")

    __table_args__ = (
        UniqueConstraint("line_id", "value", name="uq_sr_pps_line_frequency"),
        # The widest range any mode allows. The mode-specific rule is narrower
        # and lives in the domain layer, where it can say which mode and why.
        CheckConstraint(
            "value >= 1 AND value <= 3650", name="ck_sr_pps_frequency_range"
        ),
    )


class PpsLineTimeSlot(BaseModel):
    """A time of day a line runs at."""

    __tablename__ = "sr_pps_line_time_slot"

    line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
        nullable=False,
    )
    time_slot_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=False,
    )

    line = relationship("PpsLine", back_populates="time_slots")

    __table_args__ = (
        UniqueConstraint("line_id", "time_slot_id", name="uq_sr_pps_line_slot"),
    )


class PpsLineAnimalGroup(BaseModel):
    """Which animal groups a line covers.

    CASCADE from the group: removing a group from a study removes it from the
    programmes that referenced it, rather than leaving a line whose resourcing
    estimate counts animals that are not there.
    """

    __tablename__ = "sr_pps_line_animal_group"

    line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_pps_line.id", ondelete="CASCADE"),
        nullable=False,
    )
    animal_group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_animal_group.id", ondelete="CASCADE"),
        nullable=False,
    )

    line = relationship("PpsLine", back_populates="animal_groups")
    animal_group = relationship("AnimalGroup")

    __table_args__ = (
        UniqueConstraint("line_id", "animal_group_id", name="uq_sr_pps_line_group"),
    )


# ── Study attachments (spec 4.5) ──────────────────────────────────────────────


class StudyAttachment(BaseModel):
    """A document on a study, with versions rather than overwrites.

    Uploading a replacement supersedes the previous version; it does not
    overwrite it. In a GLP setting the superseded copy is part of the record --
    "what did the protocol say in March" has to have an answer.

    Blobs go to ``core/storage.py``; the row holds ``(backend, key)``. The
    legacy module stored attachments through Odoo's generic ir.attachment and
    emailed hardcoded recipients a link to
    ``http://example.org:2450/...``, which is neither portable nor
    something to reproduce.
    """

    __tablename__ = "sr_study_attachment"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    #: A stable code, not a display name (spec 9.5) -- protocol, report, costing.
    document_type_code = Column(String(64), nullable=False)

    version_no = Column(Integer, nullable=False, default=1, server_default="1")
    supersedes_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study_attachment.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Exactly one current version per (study, document type) -- enforced by a
    #: partial unique index in the migration, because "which one is the protocol"
    #: is a question that must have one answer.
    is_current = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    backend = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    mime_type = Column(String(255), nullable=True)
    size_bytes = Column(BigInteger, nullable=False, default=0, server_default="0")
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Costing review (spec 4.5). Kept on the attachment because what was
    # reviewed is the document, not the study.
    is_reviewed = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    reviewed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    date_reviewed = Column(Date, nullable=True)
    outcome_of_review = Column(Text, nullable=True)
    costing_value = Column(Numeric(16, 2), nullable=True)
    is_invoiced = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    study = relationship("Study", back_populates="attachments")

    __table_args__ = (
        CheckConstraint("version_no >= 1", name="ck_sr_attachment_version_positive"),
        CheckConstraint("size_bytes >= 0", name="ck_sr_attachment_size_non_negative"),
        # A review needs a reviewer and a date; an unreviewed document must
        # carry neither.
        CheckConstraint(
            "(is_reviewed AND date_reviewed IS NOT NULL) "
            "OR (NOT is_reviewed AND reviewed_by_id IS NULL "
            "AND date_reviewed IS NULL)",
            name="ck_sr_attachment_review_consistent",
        ),
        CheckConstraint(
            "supersedes_id IS NULL OR supersedes_id <> id",
            name="ck_sr_attachment_no_self_supersede",
        ),
        Index("ix_sr_attachment_study", "study_id", "document_type_code"),
        Index("ix_sr_attachment_current", "study_id", "is_current"),
        # "Which one is the current protocol" must have exactly one answer.
        # Partial, because every superseded version stays on the table.
        Index(
            "uq_sr_attachment_one_current",
            "study_id",
            "document_type_code",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    def __repr__(self) -> str:
        return f"<StudyAttachment({self.name} v{self.version_no})>"


register_chatter_model(PpsLine, app_name="study_radar", title_field="id")


# ── Bulk operations (spec 9.8) ────────────────────────────────────────────────


class BulkOperationKind(str, enum.Enum):
    """What a batch does. One verb per kind, so a preview can describe it."""

    milestone_date_shift = "milestone_date_shift"
    milestone_responsible = "milestone_responsible"
    study_field_update = "study_field_update"
    regenerate_invoice_schedule = "regenerate_invoice_schedule"


class BulkOperationStatus(str, enum.Enum):
    #: Previewed but not yet applied. A preview is a promise about what would
    #: change, and it expires -- see ``services/bulk_ops.py``.
    previewed = "previewed"
    applied = "applied"
    cancelled = "cancelled"
    failed = "failed"


class BulkOperation(BaseModel):
    """One previewed-and-confirmed batch (spec 9.8).

    The legacy module had no such concept: mass edits were done by hand, one
    record at a time, or through a server action that wrote directly and left
    nothing behind.

    Two properties make this auditable:

    * **Preview first.** The rows a batch would touch, and the values it would
      write, are computed and stored before anything changes. Confirming applies
      exactly that plan -- not a re-derived one, which could have drifted.
    * **One ``batch_id`` for the whole batch.** Every audit event the apply
      writes carries it, so "what did that bulk edit do" is one query rather
      than a guess based on timestamps.
    """

    __tablename__ = "sr_bulk_operation"

    kind = Column(
        Enum(BulkOperationKind, name="sr_bulk_kind_enum", native_enum=True),
        nullable=False,
    )
    status = Column(
        Enum(BulkOperationStatus, name="sr_bulk_status_enum", native_enum=True),
        nullable=False,
        default=BulkOperationStatus.previewed,
        server_default=BulkOperationStatus.previewed.value,
    )
    #: What was asked for: the selection and the change.
    params = Column(JSONB, nullable=False, server_default="{}")
    #: What the preview found -- one entry per row that would change, with its
    #: before and after. Applying replays this, so the result matches what was
    #: shown.
    plan = Column(JSONB, nullable=False, server_default="[]")

    #: Shared by every audit event the apply writes.
    batch_id = Column(UUID(as_uuid=True), nullable=False)

    requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    previewed_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    applied_at = Column(DateTime(timezone=True), nullable=True)
    applied_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    affected_count = Column(Integer, nullable=False, default=0, server_default="0")
    error_message = Column(Text, nullable=True)
    reason = Column(Text, nullable=True)

    __table_args__ = (
        # An applied batch says when and by whom; anything else says neither.
        CheckConstraint(
            "(status = 'applied' AND applied_at IS NOT NULL) "
            "OR (status <> 'applied' AND applied_at IS NULL "
            "AND applied_by_id IS NULL)",
            name="ck_sr_bulk_applied_consistent",
        ),
        CheckConstraint(
            "status <> 'failed' OR error_message IS NOT NULL",
            name="ck_sr_bulk_failure_has_a_reason",
        ),
        UniqueConstraint("batch_id", name="uq_sr_bulk_batch_id"),
        Index("ix_sr_bulk_company_status", "company_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<BulkOperation({self.kind} [{self.status}])>"


# ── Notifications (spec 5.6) ──────────────────────────────────────────────────


class NotificationType(str, enum.Enum):
    """What a person can be told about.

    Individually subscribable, which the legacy module was not: it emailed
    ``users_to_notify_ids`` plus the activity's ``users_to_always_notify``, with
    no way to opt out of one kind of message without losing the rest.
    """

    milestone_start_due = "milestone_start_due"
    milestone_completion_due = "milestone_completion_due"
    milestone_overdue = "milestone_overdue"
    date_change_requested = "date_change_requested"
    date_change_decided = "date_change_decided"
    invoice_ready = "invoice_ready"


class DeliveryState(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"
    #: Nobody to tell. Recorded rather than skipped so the sweep does not
    #: reconsider the same milestone forever -- which is exactly what the legacy
    #: cron did, every minute, for the life of the record.
    no_recipients = "no_recipients"


class NotificationSubscription(BaseModel):
    """Who wants to hear about what.

    A row per (user, type), optionally narrowed to one study. The legacy
    arrangement was two many2many fields on different models with no opt-out,
    so the only way to stop the messages was to be removed from the study.
    """

    __tablename__ = "sr_notification_subscription"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    notification_type = Column(
        Enum(NotificationType, name="sr_notification_type_enum", native_enum=True),
        nullable=False,
    )
    #: Null means every study. A subscription to one study is how somebody
    #: follows work they are not the director of.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=True,
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        # Postgres treats NULLs as distinct in a unique index, so the
        # "every study" subscription needs its own partial index to be unique.
        Index(
            "uq_sr_subscription_scoped",
            "user_id",
            "notification_type",
            "study_id",
            unique=True,
            postgresql_where=text("study_id IS NOT NULL"),
        ),
        Index(
            "uq_sr_subscription_global",
            "user_id",
            "notification_type",
            unique=True,
            postgresql_where=text("study_id IS NULL"),
        ),
        Index(
            "ix_sr_subscription_lookup",
            "company_id",
            "notification_type",
            "is_active",
        ),
    )

    def __repr__(self) -> str:
        return f"<NotificationSubscription({self.user_id} {self.notification_type})>"


class NotificationDelivery(BaseModel):
    """One message to one person, with what happened to it.

    The legacy cron fired emails and recorded nothing but a date on the
    milestone -- and only when at least one recipient existed, so a milestone
    with none was reconsidered every minute forever. There was no attempt count,
    no error, and no way to answer "was the study director actually told".

    ``dedupe_key`` is what makes the sweep idempotent: it names the specific
    occasion (this milestone, this date, this kind of warning), so re-running
    the sweep cannot send the same message twice.
    """

    __tablename__ = "sr_notification_delivery"

    notification_type = Column(
        Enum(NotificationType, name="sr_notification_type_enum", native_enum=True),
        nullable=False,
    )
    recipient_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="CASCADE"),
        nullable=True,
    )

    #: Identifies the occasion, not the row -- e.g. "start due, 2026-06-15".
    #: Re-running the sweep finds the existing delivery and leaves it alone.
    dedupe_key = Column(String(255), nullable=False)

    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=True)

    state = Column(
        Enum(DeliveryState, name="sr_delivery_state_enum", native_enum=True),
        nullable=False,
        default=DeliveryState.pending,
        server_default=DeliveryState.pending.value,
    )
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    last_error = Column(Text, nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # One message per person per occasion. This is the idempotency the
        # legacy every-minute cron had no way to express.
        UniqueConstraint(
            "company_id",
            "notification_type",
            "entity_id",
            "recipient_id",
            "dedupe_key",
            name="uq_sr_delivery_occasion",
        ),
        CheckConstraint("attempts >= 0", name="ck_sr_delivery_attempts_non_negative"),
        CheckConstraint(
            "state <> 'sent' OR sent_at IS NOT NULL",
            name="ck_sr_delivery_sent_has_a_time",
        ),
        # The sweep's working set: what is still waiting to go out.
        Index("ix_sr_delivery_queue", "company_id", "state"),
        Index("ix_sr_delivery_entity", "entity_type", "entity_id"),
        Index("ix_sr_delivery_study", "study_id"),
    )

    def __repr__(self) -> str:
        return f"<NotificationDelivery({self.notification_type} [{self.state}])>"
