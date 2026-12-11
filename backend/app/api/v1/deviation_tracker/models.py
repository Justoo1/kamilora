"""Deviation Tracker — Sprint 1 (ERP-601/602) core tables + lookups, Sprint 2
(ERP-606) e-signature ledger + lifecycle history.

Standalone module. Depends one-way on ``sr_study`` (Study Radar) and
``facility_rooms`` (Facility) for FKs, and on the ``chatter``/``sequences``
cross-cutting platform modules — the same kind of dependency every other
module in this codebase takes on those two, not a link to ``qadm``. No table
here is read from or written to by ``qadm``; see
``docs/JIRA_DEVIATION_TRACKER_SPRINTS.md`` for the standing decision record.

``DeviationTrackerSignature``/``DeviationTrackerLifecycleHistory`` below are
fresh tables local to this module — they call into the same shared
``core/esignature.py`` hash-chaining algorithm ``qadm.QadmSignature`` does
(that module is cross-cutting platform infra, same tier as ``chatter``), but
keep their own table and their own ``meaning`` vocabulary, for the same
reason ``qadm.QadmSignature`` doesn't share a table with ``study_radar``'s:
coupling this module's signature meanings into another module's hash-chained,
already-signed compliance ledger would force an ``ALTER TYPE`` on a live
ledger it has no business touching.
"""

import enum

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import object_session, relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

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
    DeviationTrackerSignatureMeaning,
    RootCauseMethod,
)

APP_NAME = "deviation_tracker"

# ── Lookups (ERP-602) ───────────────────────────────────────────────────


class DeviationCategory(BaseModel):
    """Configurable catalog of deviation categories, company-scoped.

    Addressed by a stable ``code`` — the same code-addressed contract
    ``sequences``/``qadm.AuditType`` already use — so renaming or
    resequencing a category never breaks a ``Deviation``'s reference.
    """

    __tablename__ = "dvt_category"

    code = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index("ix_dvt_category_company_code", "company_id", "code", unique=True),
    )


class GlpSubsection(BaseModel):
    """Configurable catalog of 21 CFR Part 58 (GLP) subsections, e.g. ``58.33``.

    Same shape as ``DeviationCategory``; seeded from the legacy module's
    ``data/glp_subsection_data.xml`` (30 entries) via
    ``services/lookups.py::seed_glp_subsections_for_company``.
    """

    __tablename__ = "dvt_glp_subsection"

    code = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index("ix_dvt_glp_subsection_company_code", "company_id", "code", unique=True),
    )


# ── Deviation / NCR ─────────────────────────────────────────────────────


class Deviation(Chattered, BaseModel):
    """A deviation or non-conformance report.

    One table with a ``record_type`` discriminator rather than two parallel
    tables — a deviation and a non-conformance share an identical workflow
    shape (same reasoning ``qadm.Audit`` applies to its own ``audit_type``
    discriminator, arrived at independently here).

    ``capa_id`` is the one real, FK-enforced linkage pointer — a deviation
    needing more than one CAPA is out of scope for v1 (``qadm`` makes the
    same simplifying assumption for its own Deviation/Finding). The state
    machine (ERP-605) enforces that a disposition of ``capa_required``
    cannot close until this is set.

    ``recurrence_of_id`` is a self-FK (SET NULL — a deviation this one
    recurred from can still be archived independently without blocking this
    row) recording that this is a repeat of an earlier deviation;
    ``recurrence_flag`` surfaces that without a join.
    """

    __tablename__ = "dvt_deviation"

    __chatter_model__ = "dvt_deviation"
    # Every user-editable column is tracked (CB-24 / DEV-BUG-01), but not all
    # of them here: enum columns would be logged by their stored code
    # (``in_progress``) and the rich-text ones (description, directive,
    # impact_note) as raw HTML, so ``services/audit.py`` logs those with
    # labels / readable text.
    # ``state`` is logged once per transition by ``chatter_log.log_transition``
    # (with the reason), so it is not tracked a second time here. Who is
    # responsible lives in DeviationResponsible rows, so set_responsible_users
    # logs that change explicitly.
    __chatter_track__ = {
        "study_id": "Study",
        "study_number": "Study Number",
        "room_id": "Room",
        "category_id": "Category",
        "glp_subsection_id": "GLP Subsection",
        "reported_by_id": "Reported By",
        "study_contributor_id": "Study Contributor",
        "study_director_id": "Study Director",
        "responsible_party_id": "Responsible Party",
        "assigned_to_id": "Assigned To",
        "date_completed": "Date Completed",
        "date_of_occurrence": "Date of Occurrence",
        "date_initiated": "Date Initiated",
        "due_date": "Due Date",
        "capa_required": "CAPA Required",
        "protocol_deviation_number": "Protocol Deviation No.",
        "facility_deviation_number": "Facility Deviation No.",
        "sop_number": "SOP Number",
        "sop_section": "SOP Section",
        "sop_section_title": "SOP Section Title",
        "protocol_section": "Protocol Section",
        "protocol_section_title": "Protocol Section Title",
        "method_number": "Method Number",
        "method_section": "Method Section",
        "method_section_title": "Method Section Title",
        "method_sequence": "Method Sequence",
        "external_study_director": "External Study Director",
        "affected_animal": "Affected Animal",
        "study_day": "Study Day",
        "additional_information": "Additional Information",
        "immediate_containment_action": "Immediate Containment Action",
        "investigation_summary": "Investigation Summary",
        "root_cause_summary": "Root Cause Summary",
        "disposition_reason": "Disposition Reason",
        "recurrence_of_id": "Recurrence Of",
        "capa_id": "CAPA",
        "notify_on_overdue": "Notify on Overdue",
        "is_active": "Active",
    }

    deviation_number = Column(String(32), nullable=False, index=True)
    record_type = Column(
        Enum(DeviationRecordType, name="dvt_deviation_record_type", native_enum=True),
        nullable=False,
    )

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The study's number as typed, for a study not in Study Radar yet (as
    #: Facility's reservations keep theirs). Once a study with this number
    #: exists, ``services/study_links.py`` links it (nightly, or on demand);
    #: with a study linked it holds that study's number.
    study_number = Column(String(64), nullable=True)
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )

    classification = Column(
        Enum(
            DeviationClassification,
            name="dvt_deviation_classification",
            native_enum=True,
        ),
        nullable=True,
    )
    secondary_classification = Column(
        Enum(
            DeviationSecondaryClassification,
            name="dvt_deviation_secondary_classification",
            native_enum=True,
        ),
        nullable=True,
    )
    #: Conditional on secondary_classification — only the fields matching it
    #: may be set, enforced in DeviationCreate/Update's validator, not a DB
    #: CHECK constraint (see schemas.py for why).
    sop_number = Column(String(64), nullable=True)
    sop_section = Column(String(128), nullable=True)
    sop_section_title = Column(String(255), nullable=True)
    protocol_section = Column(String(128), nullable=True)
    protocol_section_title = Column(String(255), nullable=True)
    method_number = Column(String(64), nullable=True)
    method_section = Column(String(128), nullable=True)
    method_section_title = Column(String(255), nullable=True)
    #: Legacy's "Sequence" field ("order of the method section") — renamed to
    #: avoid any confusion with this module's catalog ``sequence`` columns
    #: (DeviationCategory.sequence / GlpSubsection.sequence, which are
    #: display-order integers, not method ordering text).
    method_sequence = Column(String(64), nullable=True)
    #: Free-text name for an external study director with no system account —
    #: only meaningful (and only shown) under secondary_classification=method.
    external_study_director = Column(String(255), nullable=True)
    study_contributor_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    glp_subsection_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_glp_subsection.id", ondelete="SET NULL"),
        nullable=True,
    )
    functional_area = Column(
        Enum(
            DeviationFunctionalArea,
            name="dvt_deviation_functional_area",
            native_enum=True,
        ),
        nullable=True,
    )
    department_impacted = Column(
        Enum(DeviationDepartment, name="dvt_deviation_department", native_enum=True),
        nullable=True,
    )
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_category.id", ondelete="SET NULL"),
        nullable=True,
    )

    #: Manual, study/facility-level deviation numbers — distinct from the
    #: system-generated ``deviation_number`` above.
    protocol_deviation_number = Column(String(64), nullable=True)
    facility_deviation_number = Column(String(64), nullable=True)

    reported_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Legacy's "Study Director (SD)": filled from the study's own Study
    #: Director unless the deviation is against a method (where the SD may be
    #: an external one, ``external_study_director``), and editable after —
    #: legacy computed it with ``readonly=False``, the same posture.
    study_director_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Legacy's "Responsible Party" (its ``director`` field): who answers for
    #: a facility deviation, as the Study Director does for a study one.
    responsible_party_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Legacy's "Assigned To": whose work the deviation is now. Defaults to
    #: whoever raised it.
    assigned_to_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    #: When the deviation actually happened. Legacy typed this ``Char``
    #: (a bug — fixed here, not carried forward, per the epic's "fix legacy
    #: bugs, don't carry them forward" stance).
    date_of_occurrence = Column(Date, nullable=True)
    #: When it was logged — distinct from the immutable ``created_at``;
    #: legacy defaults this to today but lets it be backdated.
    date_initiated = Column(Date, nullable=True)

    #: "Description of Deviation Event" — rich text (HTML), as legacy's
    #: ``fields.Html``; rows written before 2026-11-26 hold plain text, which
    #: the page shows as such.
    description = Column(Text, nullable=False)
    #: "Directive Deviated From" — rich text (HTML string from the frontend's
    #: shared RichTextEditor), stored as plain Text same as every other
    #: free-text column here; no separate markup validation at this layer.
    directive = Column(Text, nullable=True)
    #: "Impact Assessment" — rich text, same storage convention as above.
    impact_note = Column(Text, nullable=True)
    #: Legacy typed this plain ``Text`` (not ``Html``) despite showing it in
    #: a rich editor — matching the real underlying field type, not the
    #: widget.
    additional_information = Column(Text, nullable=True)
    affected_animal = Column(String(255), nullable=True)
    #: Shown only when classification=study and secondary_classification!=
    #: method (exact legacy visibility rule) — free text, not a number, to
    #: match legacy's own ``Char`` type (e.g. "3" or "Day 3-5").
    study_day = Column(String(32), nullable=True)

    immediate_containment_action = Column(Text, nullable=True)
    investigation_summary = Column(Text, nullable=True)
    root_cause_summary = Column(Text, nullable=True)

    severity = Column(
        Enum(DeviationSeverity, name="dvt_deviation_severity", native_enum=True),
        nullable=False,
        default=DeviationSeverity.none,
        server_default=DeviationSeverity.none.value,
    )
    #: Server-computed from severity + date_initiated (ERP-611); remains
    #: manually overridable afterward, same posture as Capa.due_date.
    due_date = Column(Date, nullable=True)
    #: Throttle field for the overdue-escalation sweep (ERP-613) — this is
    #: the direct fix for the legacy module's un-throttled CAPA cron bug,
    #: applied to both entities from day one.
    last_escalation_sent_at = Column(DateTime(timezone=True), nullable=True)
    #: Computed True when severity is critical/major (ERP-611) — not
    #: directly user-editable.
    capa_required = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    disposition_outcome = Column(
        Enum(
            DeviationDispositionOutcome,
            name="dvt_deviation_disposition_outcome",
            native_enum=True,
        ),
        nullable=True,
    )
    disposition_reason = Column(Text, nullable=True)

    recurrence_flag = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    recurrence_of_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_deviation.id", ondelete="SET NULL"),
        nullable=True,
    )

    capa_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "dvt_capa.id", ondelete="SET NULL", name="dvt_deviation_capa_id_fkey"
        ),
        nullable=True,
    )

    state = Column(
        Enum(DeviationState, name="dvt_deviation_state", native_enum=True),
        nullable=False,
        default=DeviationState.draft,
        server_default=DeviationState.draft.value,
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    #: Legacy's "Date Completed": the company's date the record completed on
    #: (``closed_at`` is the instant, in UTC).
    date_completed = Column(Date, nullable=True)
    cancelled_reason = Column(Text, nullable=True)

    #: Archive flag. Gated by the ``archive`` verb in PATCH /deviations/{id}
    #: (controllers.py) — the same single-enforcement-point pattern already
    #: used for ``severity``/``deviation_edit_severity`` just below it in that
    #: handler.
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    #: Per-record opt-out from the overdue-escalation sweep (tasks.py).
    notify_on_overdue = Column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    responsible_users = relationship(
        "DeviationResponsible", backref="deviation", cascade="all, delete-orphan"
    )

    #: Read-only, one way, for the deviation page's Study and Room lines: a
    #: Deviation Reporter need not hold a Study Radar or Facility right to see
    #: which study or room a deviation is on (Nii, 2026-10-17: the page used to
    #: ask those apps and get 403). Fully qualified names, as for
    #: ``Capa.deviation`` below.
    study = relationship(
        "api.v1.study_radar.models.Study", foreign_keys=[study_id], viewonly=True
    )
    room = relationship(
        "api.v1.facility.models.Room", foreign_keys=[room_id], viewonly=True
    )

    @property
    def study_label(self) -> str | None:
        if self.study is None:
            return self.study_number
        return self.study.study_number or self.study.title

    @property
    def room_name(self) -> str | None:
        return self.room.name if self.room is not None else None

    @property
    def sponsor_name(self) -> str | None:
        """The study's sponsor, as legacy's related ``sponsor`` field showed
        it — read off the study, never stored twice."""
        if self.study is None or self.study.sponsor_id is None:
            return None
        from api.v1.partners.models import Partner

        session = object_session(self)
        partner = session.get(Partner, self.study.sponsor_id) if session else None
        return partner.name if partner is not None else None

    __table_args__ = (
        Index("ix_dvt_deviation_company_state", "company_id", "state"),
        Index("ix_dvt_deviation_study", "study_id"),
        Index("ix_dvt_deviation_room", "room_id"),
        Index(
            "ix_dvt_deviation_company_functional_area", "company_id", "functional_area"
        ),
        Index(
            "ix_dvt_deviation_company_department", "company_id", "department_impacted"
        ),
        Index("ix_dvt_deviation_company_category", "company_id", "category_id"),
    )


register_chatter_model(Deviation, app_name=APP_NAME, title_field="deviation_number")


class DeviationResponsible(BaseModel):
    """Plural accountable parties for a Deviation's investigation/closure —
    distinct from ``reported_by_id`` (who raised it). Plain M2M-as-a-table
    (not a bare association table) so it can inherit ``BaseModel``'s
    ``company_id``/timestamps like every other row in this module.
    """

    __tablename__ = "dvt_deviation_responsible"

    deviation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_deviation.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "deviation_id", "user_id", name="uq_dvt_deviation_responsible"
        ),
    )


# ── CAPA (Sprint 3 builds the behavior; the table ships now per ERP-601) ──


class Capa(Chattered, BaseModel):
    """A Corrective and Preventive Action, always linked to exactly one
    Deviation (``deviation_id`` required) — unlike ``qadm.Capa``, this module
    has no polymorphic source concept to support, since Deviation Tracker has
    only one kind of thing that spawns a CAPA.
    """

    __tablename__ = "dvt_capa"

    __chatter_model__ = "dvt_capa"
    # Enum columns (type, priority, root-cause method) are logged with labels
    # by ``services/audit.py``; ``state`` by the transition note — see
    # ``Deviation.__chatter_track__`` above.
    __chatter_track__ = {
        "owner_id": "Owner",
        "root_cause_summary": "Root Cause Analysis",
        "impact_assessment": "Impact Assessment",
        "corrective_action": "Corrective Action",
        "preventive_action": "Preventive Action",
        "target_completion_date": "Target Completion Date",
        "actual_completion_date": "Actual Completion Date",
        "effectiveness_check_date": "Effectiveness Check Date",
        "effectiveness_verified": "Effectiveness Verified",
        "effectiveness_comments": "Effectiveness Comments",
    }

    capa_number = Column(String(32), nullable=False, index=True)
    deviation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_deviation.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: Read-only convenience relationship (e.g. CSV export's deviation-number
    #: column). Two things SQLAlchemy needs spelled out explicitly here:
    #: (1) ``qadm.models`` also defines a class literally named ``Deviation``,
    #: so the bare class-name string normally used to resolve a relationship
    #: is ambiguous across the whole declarative registry — this broke the
    #: *entire app's* startup (an unrelated hr/sqlalchemy mapper-configuration
    #: pass triggers full-registry resolution) until fully qualified below;
    #: (2) ``dvt_deviation.capa_id`` is a second FK between these same two
    #: tables (the reverse pointer), so ``foreign_keys=`` is required too —
    #: without it, "multiple foreign key paths" is ambiguous the same way.
    deviation = relationship(
        "api.v1.deviation_tracker.models.Deviation",
        foreign_keys=[deviation_id],
        viewonly=True,
    )
    capa_type = Column(
        Enum(CapaType, name="dvt_capa_type", native_enum=True),
        nullable=False,
        default=CapaType.corrective,
        server_default=CapaType.corrective.value,
    )
    problem_description = Column(Text, nullable=False)

    root_cause_method = Column(
        Enum(RootCauseMethod, name="dvt_root_cause_method", native_enum=True),
        nullable=True,
    )
    root_cause_summary = Column(Text, nullable=True)
    impact_assessment = Column(Text, nullable=True)
    corrective_action = Column(Text, nullable=True)
    preventive_action = Column(Text, nullable=True)

    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Auto-mapped from the linked deviation's severity at creation
    #: (critical->urgent/major->high/minor->medium/none->low), ERP-608 —
    #: user-overridable afterward.
    priority = Column(
        Enum(CapaPriority, name="dvt_capa_priority", native_enum=True),
        nullable=False,
        default=CapaPriority.low,
        server_default=CapaPriority.low.value,
    )
    target_completion_date = Column(Date, nullable=True)
    actual_completion_date = Column(Date, nullable=True)
    #: Auto-scheduled +30 days on completion (ERP-608).
    effectiveness_check_date = Column(Date, nullable=True)
    effectiveness_verified = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    effectiveness_comments = Column(Text, nullable=True)

    #: Throttled from day one — the direct fix for the legacy module's
    #: un-throttled CAPA overdue cron (ERP-613).
    last_escalation_sent_at = Column(DateTime(timezone=True), nullable=True)

    state = Column(
        Enum(CapaState, name="dvt_capa_state", native_enum=True),
        nullable=False,
        default=CapaState.draft,
        server_default=CapaState.draft.value,
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_reason = Column(Text, nullable=True)

    @property
    def study_label(self) -> str | None:
        """Legacy's related ``study_id``: the deviation's study, read through."""
        return self.deviation.study_label if self.deviation is not None else None

    @property
    def deviation_severity(self) -> DeviationSeverity | None:
        """Legacy's related ``severity``: the deviation's, read through."""
        return self.deviation.severity if self.deviation is not None else None

    __table_args__ = (
        Index("ix_dvt_capa_company_state", "company_id", "state"),
        Index("ix_dvt_capa_deviation", "deviation_id"),
    )


register_chatter_model(Capa, app_name=APP_NAME, title_field="capa_number")


class CapaAction(BaseModel):
    """One multi-owner sub-task under a CAPA's corrective action plan.

    Plain CRUD with a simple state field, not a permission-gated transition
    table — same reasoning ``qadm.CapaAction`` applies: a corrective action
    plan's sub-tasks are owned by different people doing different things,
    not a single-role ordered checklist. Row-scoping (an owner may only
    touch their own row) is enforced in the service layer (ERP-610).
    """

    __tablename__ = "dvt_capa_action"

    capa_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_capa.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description = Column(Text, nullable=False)
    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date = Column(Date, nullable=True)
    state = Column(
        Enum(CapaActionState, name="dvt_capa_action_state", native_enum=True),
        nullable=False,
        default=CapaActionState.pending,
        server_default=CapaActionState.pending.value,
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_dvt_capa_action_capa", "capa_id"),)


# ── E-signature + lifecycle history (ERP-606) ───────────────────────────


class DeviationTrackerSignature(BaseModel):
    """A 21 CFR Part 11 electronic signature for Deviation Tracker records.

    Same shape and hash-chaining algorithm as ``qadm.QadmSignature`` (both
    call into ``core/esignature.py``), but its own table and its own
    ``meaning`` enum — see the module docstring for why.
    """

    __tablename__ = "dvt_signature"

    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    meaning = Column(
        Enum(
            DeviationTrackerSignatureMeaning,
            name="dvt_signature_meaning_enum",
            native_enum=True,
        ),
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

    #: A drawn/typed signature image (base64 PNG data URL from the shared
    #: `components/hr/SignaturePad.tsx` canvas widget), captured alongside
    #: password re-auth at signing time. Deliberately outside the
    #: tamper-evident chain (not part of content_hash/prev_hash/hash) — same
    #: tier as ip_address/user_agent, supplementary visual evidence rather
    #: than the cryptographic attestation itself. Nullable so signatures
    #: created before this field existed render as plain text, same as today.
    signature_image_base64 = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_dvt_signature_entity", "entity_type", "entity_id", "signed_at"),
        Index("ix_dvt_signature_company_time", "company_id", "signed_at"),
    )


class DeviationTrackerLifecycleAction(str, enum.Enum):
    transition = "transition"
    disposition = "disposition"
    closure = "closure"
    cancel = "cancel"


class DeviationTrackerLifecycleHistory(BaseModel):
    """Immutable, append-only record of every state change across Deviation
    Tracker. Polymorphic across Deviation and Capa via
    ``entity_type``/``entity_id`` — a single physical FK is impossible here
    since the table spans several source tables, the same trade-off
    Chatter's ``Message.res_id`` and ``DeviationTrackerSignature.entity_id``
    already make.

    Ordinary field edits ride on Chatter's automatic ``__chatter_track__``;
    this table exists specifically because a Deviation/CAPA's state history
    *is* the compliance record, same reasoning ``qadm.QadmLifecycleHistory``
    applies.
    """

    __tablename__ = "dvt_lifecycle_history"

    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    from_state = Column(String(64), nullable=True)
    to_state = Column(String(64), nullable=False)
    action = Column(
        Enum(
            DeviationTrackerLifecycleAction,
            name="dvt_lifecycle_action",
            native_enum=True,
        ),
        nullable=False,
    )
    reason = Column(Text, nullable=True)
    signature_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dvt_signature.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index(
            "ix_dvt_lifecycle_history_entity_created",
            "entity_type",
            "entity_id",
            "created_at",
        ),
    )
