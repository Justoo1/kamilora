"""QADM — Quality Assurance / Document Management.

Phase 1 of the rebuild (see the approved plan): Audit + Finding, plus the
shared e-signature and lifecycle-history tables every later phase (Report
Production, CAPA, Deviation/NCR) will also write to. Document Format, CAPA
and Deviation/NCR tables land in their own later migrations — see the
phasing note in each domain/state_machine.py addition.

``qadm_audit``/``qadm_finding`` reference ``sr_study``/``facility_rooms``
directly (both tables already exist), so — unlike the historical
facility-reservation FK, which had to be deferred to a later migration
because its target table did not exist yet at creation time — these FKs are
declared inline from the start.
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
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

from .domain.state_machine import (
    AuditState,
    CapaActionState,
    CapaSourceType,
    CapaState,
    DeviationDispositionOutcome,
    DeviationRecordType,
    DeviationState,
    DocumentFormatActionState,
    DocumentFormatState,
    EffectivenessOutcome,
    FindingDispositionOutcome,
    FindingState,
    FormatTaskState,
    QadmSignatureMeaning,
    RootCauseMethod,
)

# ── Audit ────────────────────────────────────────────────────────────────


class AuditType(BaseModel):
    """Configurable catalog of audit types — replaces the hardcoded Python
    enum Phase 1 shipped with. ``code`` is the stable identifier the API
    (and the pre-conversion data) key off, the same way
    ``sequences/seed.py`` addresses its rows — renaming ``name``,
    resequencing, or deactivating a type never breaks an existing Audit's
    reference. Mirrors the legacy ``study.audit.type`` model.

    ``is_in_life`` drives whether an Audit of this type scopes to a Room
    (+ optionally an ``InLifeAuditType``) instead of a Study — see
    ``Audit`` below.
    """

    __tablename__ = "qadm_audit_type"

    code = Column(String(32), nullable=False)
    name = Column(String(128), nullable=False)
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    description = Column(Text, nullable=True)
    is_in_life = Column(Boolean, nullable=False, default=False, server_default="false")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index("ix_qadm_audit_type_company_code", "company_id", "code", unique=True),
    )


class InLifeAuditType(BaseModel):
    """Configurable sub-catalog for in-life audits (e.g. Facility Inspection,
    Procedure Review) — independent of ``AuditType``, mirroring the legacy's
    separate ``study.in.life.audit.type`` model. Only meaningful when the
    Audit's ``audit_type.is_in_life`` is true; there is no FK from this table
    back to ``AuditType``, matching how the legacy kept the two uncoupled.
    """

    __tablename__ = "qadm_in_life_audit_type"

    code = Column(String(32), nullable=False)
    name = Column(String(128), nullable=False)
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index(
            "ix_qadm_in_life_audit_type_company_code",
            "company_id",
            "code",
            unique=True,
        ),
    )


class AuditPriority(str, enum.Enum):
    normal = "normal"
    low = "low"
    high = "high"
    very_high = "very_high"


class Audit(Chattered, BaseModel):
    """A QA review of study documents, or an in-life facility/procedure audit.

    One table with an ``audit_type`` discriminator rather than split tables:
    document audits (protocol/draft/final report) and in-life audits share an
    identical state machine and Finding model — ``room_id`` simply stays null
    for document audits, and vice versa for ``study_id``. Which of the two
    applies is driven by the referenced ``AuditType.is_in_life``, not a
    hardcoded set of type values — see that model.
    """

    __tablename__ = "qadm_audit"

    __chatter_model__ = "qadm_audit"
    #: Tracked by ``services/chatter_log.py::record_changes`` (readable
    #: values, one entry per save) — not by Chatter's automatic listener,
    #: which wrote raw codes and a second entry for every state change.
    #: ``state`` is deliberately absent: a transition posts its own note.
    __chatter_track__ = {}
    TRACKED_FIELDS = {
        "audit_type_id": "Audit type",
        "in_life_audit_type_id": "In-life audit type",
        "study_id": "Study",
        "room_id": "Room",
        "scope_description": "Scope",
        "lead_auditor_id": "Lead auditor",
        "scheduled_date": "Scheduled date",
        "actual_start_date": "Actual start date",
        "actual_end_date": "Actual end date",
        "priority": "Priority",
        "file_location": "File location",
    }

    audit_number = Column(String(32), nullable=False, index=True)
    audit_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_audit_type.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: Only meaningful when ``audit_type.is_in_life`` is true — see
    #: ``InLifeAuditType``. Left null for document audits.
    in_life_audit_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_in_life_audit_type.id", ondelete="SET NULL"),
        nullable=True,
    )
    audit_type_catalog = relationship("AuditType")
    in_life_audit_type_catalog = relationship("InLifeAuditType")
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    scope_description = Column(Text, nullable=True)
    state = Column(
        Enum(AuditState, name="qadm_audit_state", native_enum=True),
        nullable=False,
        default=AuditState.draft,
        server_default=AuditState.draft.value,
    )
    #: The state to resume into from on_hold. Not an Enum column: it must
    #: hold any non-terminal AuditState, and a second enum type for "every
    #: AuditState except completed/cancelled" would just be this column typed
    #: more narrowly for no real benefit.
    state_before_hold = Column(String(32), nullable=True)
    lead_auditor_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_date = Column(Date, nullable=True)
    actual_start_date = Column(Date, nullable=True)
    actual_end_date = Column(Date, nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    on_hold_reason = Column(Text, nullable=True)
    cancelled_reason = Column(Text, nullable=True)
    #: Same reasoning as DocumentFormat.file_location: a network-share
    #: path the author pastes in, not a managed upload.
    file_location = Column(String(1024), nullable=True)
    priority = Column(
        Enum(AuditPriority, name="qadm_audit_priority", native_enum=True),
        nullable=False,
        default=AuditPriority.normal,
        server_default=AuditPriority.normal.value,
    )

    __table_args__ = (
        Index("ix_qadm_audit_company_state", "company_id", "state"),
        Index("ix_qadm_audit_study", "study_id"),
        Index("ix_qadm_audit_room", "room_id"),
        Index("ix_qadm_audit_audit_type", "audit_type_id"),
    )

    @property
    def audit_type(self) -> str | None:
        """The catalog row's stable ``code`` — what the API and
        pre-conversion data both key off. ``None`` only transiently, before
        ``audit_type_catalog`` is loaded/assigned."""
        return self.audit_type_catalog.code if self.audit_type_catalog else None

    @property
    def in_life_audit_type(self) -> str | None:
        return (
            self.in_life_audit_type_catalog.code
            if self.in_life_audit_type_catalog
            else None
        )


register_chatter_model(
    Audit, app_name="qadm", title_field="audit_number", label="Audit"
)


# ── Finding ──────────────────────────────────────────────────────────────


class FindingSeverity(str, enum.Enum):
    critical = "critical"
    major = "major"
    minor = "minor"
    observation = "observation"


class FindingClassification(str, enum.Enum):
    documentation = "documentation"
    procedural = "procedural"
    data_integrity = "data_integrity"
    equipment_facility = "equipment_facility"
    training = "training"
    sop_deviation = "sop_deviation"
    other = "other"


class Finding(Chattered, BaseModel):
    """A structured, classifiable observation raised during an audit.

    Replaces the legacy's free-text ``study.audit.action`` sub-task. An audit
    is never hard-deleted while it has findings (RESTRICT) — cancel it
    instead; a finding survives its assignee being deleted (SET NULL).

    ``capa_id`` is the real, FK-enforced reverse pointer written atomically
    alongside a CAPA's own polymorphic ``source_type``/``source_id`` by
    ``services/capa.py::spawn_capa_from_finding`` — see that module for why
    both directions exist. A finding whose disposition is ``capa_initiated``
    cannot close until this is set (enforced by the state machine's
    ``capa_linked`` precondition, not just a UI convention).
    """

    __tablename__ = "qadm_finding"

    __chatter_model__ = "qadm_finding"
    __chatter_track__ = {}
    TRACKED_FIELDS = {
        "title": "Title",
        "description": "Description",
        "severity": "Severity",
        "classification": "Classification",
        "assignee_id": "Assignee",
        "due_date": "Due date",
        "disposition_outcome": "Disposition",
        "disposition_reason": "Disposition reason",
        "capa_id": "CAPA",
    }

    audit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_audit.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_in_audit = Column(Integer, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    severity = Column(
        Enum(FindingSeverity, name="qadm_finding_severity", native_enum=True),
        nullable=False,
    )
    classification = Column(
        Enum(
            FindingClassification, name="qadm_finding_classification", native_enum=True
        ),
        nullable=False,
    )
    assignee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    state = Column(
        Enum(FindingState, name="qadm_finding_state", native_enum=True),
        nullable=False,
        default=FindingState.open,
        server_default=FindingState.open.value,
    )
    disposition_outcome = Column(
        Enum(
            FindingDispositionOutcome,
            name="qadm_finding_disposition_outcome",
            native_enum=True,
        ),
        nullable=True,
    )
    disposition_reason = Column(Text, nullable=True)
    due_date = Column(Date, nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    capa_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_capa.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_qadm_finding_audit_state", "audit_id", "state"),
        Index("ix_qadm_finding_company_state", "company_id", "state"),
    )


register_chatter_model(Finding, app_name="qadm", title_field="title", label="Finding")


# ── Shared e-signature (spec 9.1, same pattern as study_radar) ────────────


class QadmSignature(BaseModel):
    """A 21 CFR Part 11 electronic signature for QADM records.

    Same shape and algorithm as ``study_radar.Signature`` (both call into
    ``core/esignature.py``), but its own table and its own meaning enum —
    coupling QADM's vocabulary into ``sr_signature_meaning_enum`` would force
    an ``ALTER TYPE`` on a live, already hash-chained, unrelated compliance
    ledger for every future QADM signature type. Splitting the table while
    sharing the algorithm avoids that risk without duplicating any logic.
    """

    __tablename__ = "qadm_signature"

    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    meaning = Column(
        Enum(
            QadmSignatureMeaning, name="qadm_signature_meaning_enum", native_enum=True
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

    #: The signer's drawn/typed signature (base64 PNG data URL from the shared
    #: ``components/hr/SignaturePad.tsx``), required on audit completion and
    #: document format completion. Outside the tamper-evident chain, like
    #: ip_address/user_agent — supplementary evidence of a deliberate act, not
    #: the cryptographic attestation itself. Nullable: older signatures and
    #: signing steps that don't ask for one have none.
    signature_image_base64 = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_qadm_signature_entity", "entity_type", "entity_id", "signed_at"),
        Index("ix_qadm_signature_company_time", "company_id", "signed_at"),
    )


# ── Lifecycle history (modeled on sop_tracker.DocumentArchiveHistory) ─────


class LifecycleAction(str, enum.Enum):
    transition = "transition"
    disposition = "disposition"
    closure = "closure"
    reopen = "reopen"
    cancel = "cancel"
    hold = "hold"
    resume = "resume"


class QadmLifecycleHistory(BaseModel):
    """Immutable, append-only record of every state change across QADM.

    Polymorphic across all five QADM entity types (Audit, Finding, Report
    Production, CAPA, Deviation) via ``entity_type``/``entity_id`` — a single
    physical FK is impossible here since the table spans several source
    tables, the same trade-off Chatter's ``Message.res_id`` and
    ``QadmSignature.entity_id`` already make. ``from_state``/``to_state`` are
    plain strings, not an Enum column, because the column would otherwise
    need to be a union of several unrelated Python enums.

    Ordinary field edits ride on Chatter's automatic ``__chatter_track__``;
    this table exists specifically because a QADM record's state history
    *is* the compliance record, the same reasoning
    ``sop_document_archive_history`` applied to archive/unarchive events.
    """

    __tablename__ = "qadm_lifecycle_history"

    entity_type = Column(String(64), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=False)
    from_state = Column(String(64), nullable=True)
    to_state = Column(String(64), nullable=False)
    action = Column(
        Enum(LifecycleAction, name="qadm_lifecycle_action", native_enum=True),
        nullable=False,
    )
    reason = Column(Text, nullable=True)
    signature_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_signature.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index(
            "ix_qadm_lifecycle_history_entity_created",
            "entity_type",
            "entity_id",
            "created_at",
        ),
    )


# ── Document Format (Phase 3) ────────────────────────────────────────────


class DocumentFormatType(BaseModel):
    """A configurable report subtype catalog entry (e.g. TK, DFA, ECG,
    Ophthalmology, Integrated Report) — replaces the legacy's hardcoded
    subtype list. ``standard_time_frame_days`` drives the auto-computed due
    date on a new ``DocumentFormat``.
    """

    __tablename__ = "qadm_report_format_type"

    name = Column(String(128), nullable=False)
    standard_time_frame_days = Column(Integer, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    # viewonly: templates are created/updated through their own service
    # functions (DocumentFormatTaskTemplate rows), not through this collection.
    # Required so DocumentFormatTypeResponse.tasks — populated via
    # from_attributes — has something to read; without it every response
    # serialized an empty list regardless of how many templates existed.
    tasks = relationship(
        "DocumentFormatTaskTemplate",
        order_by="DocumentFormatTaskTemplate.sequence",
        viewonly=True,
    )

    __table_args__ = (
        Index("ix_qadm_report_format_type_company", "company_id", "is_active"),
    )


class DocumentFormatTaskTemplate(BaseModel):
    """One ordered checklist item in a format type's task template.

    Instantiated into a ``DocumentFormatTask`` row per ``DocumentFormat`` at
    creation time — see that model for why the instantiated row copies the
    name rather than referencing this template.
    """

    __tablename__ = "qadm_report_format_task_template"

    format_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_report_format_type.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    is_required = Column(Boolean, nullable=False, default=True, server_default="true")
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index(
            "ix_qadm_report_format_task_template_type_seq",
            "format_type_id",
            "sequence",
        ),
    )


class DocumentFormat(Chattered, BaseModel):
    """Per-study toxicology document format tracking (was
    ``study.document.format``) — a DIFFERENT concept from sop_tracker's
    controlled-document versions: this tracks producing one study's report,
    not revising a reusable procedure.

    Routed draft -> dm_action -> qa_action -> sd_action -> completed. Every
    transition guard here is enforced from day one — the legacy's commented-
    out guards on this exact workflow are the bug this rebuild fixes first.
    """

    __tablename__ = "qadm_report_production"

    __chatter_model__ = "qadm_report_production"
    __chatter_track__ = {}
    TRACKED_FIELDS = {
        "study_id": "Study",
        "format_type_id": "Format type",
        "dm_owner_id": "DM owner",
        "qa_owner_id": "QA owner",
        "sd_owner_id": "SD owner",
        "due_date": "Due date",
        "file_location": "File location",
    }

    production_number = Column(String(32), nullable=False, index=True)
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    format_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_report_format_type.id", ondelete="RESTRICT"),
        nullable=False,
    )
    state = Column(
        Enum(
            DocumentFormatState, name="qadm_report_production_state", native_enum=True
        ),
        nullable=False,
        default=DocumentFormatState.draft,
        server_default=DocumentFormatState.draft.value,
    )
    state_before_hold = Column(String(32), nullable=True)
    dm_owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    qa_owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sd_owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date = Column(Date, nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    on_hold_reason = Column(Text, nullable=True)
    cancelled_reason = Column(Text, nullable=True)
    #: Where the actual report document lives — a network-share path the
    #: author pastes in (e.g. ``O:\Studies\...\Report.docx``), mirroring the
    #: legacy "File Location" field. Deliberately not a managed upload: the
    #: file stays on the lab's own file server, same as the legacy system.
    file_location = Column(String(1024), nullable=True)
    #: Who created this record. Every other QADM entity leaves authorship to
    #: Chatter's history rather than a dedicated column; this one is the
    #: deliberate exception the legacy "Created by" field asked for.
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("ix_qadm_report_production_company_state", "company_id", "state"),
        Index("ix_qadm_report_production_study", "study_id"),
    )


register_chatter_model(
    DocumentFormat,
    app_name="qadm",
    title_field="production_number",
    label="Report Production",
)


class DocumentFormatTask(BaseModel):
    """One instantiated checklist row on a ``DocumentFormat``.

    ``name`` is copied from the template at creation time (not referenced)
    so that editing a template later does not rewrite history on productions
    already in flight. ``template_task_id`` is kept, SET NULL, purely so a
    report can still be traced back to the template task it came from while
    that template task still exists.
    """

    __tablename__ = "qadm_report_format_task"

    production_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_report_production.id", ondelete="RESTRICT"),
        nullable=False,
    )
    template_task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_report_format_task_template.id", ondelete="SET NULL"),
        nullable=True,
    )
    name = Column(String(255), nullable=False)
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    is_required = Column(Boolean, nullable=False, default=True, server_default="true")
    state = Column(
        Enum(FormatTaskState, name="qadm_format_task_state", native_enum=True),
        nullable=False,
        default=FormatTaskState.pending,
        server_default=FormatTaskState.pending.value,
    )
    assignee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)
    waived_reason = Column(Text, nullable=True)

    __table_args__ = (
        Index(
            "ix_qadm_report_format_task_production_seq",
            "production_id",
            "sequence",
        ),
    )


class DocumentFormatAction(BaseModel):
    """An ad-hoc follow-up item raised against a document format — mirrors
    the legacy's ``study.format.action`` (same lineage as the audit's
    ``study.audit.action``, which this rebuild upgraded into the structured
    ``Finding``). Kept as plain CRUD with a simple state field, same
    reasoning as ``CapaAction``: no severity/classification taxonomy, no
    signature, no lifecycle-history entry — just a to-do's natural states.
    """

    __tablename__ = "qadm_report_production_action"

    production_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_report_production.id", ondelete="RESTRICT"),
        nullable=False,
    )
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    assignee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date = Column(Date, nullable=True)
    state = Column(
        Enum(
            DocumentFormatActionState,
            name="qadm_report_production_action_state",
            native_enum=True,
        ),
        nullable=False,
        default=DocumentFormatActionState.draft,
        server_default=DocumentFormatActionState.draft.value,
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_qadm_report_production_action_production", "production_id"),
    )


# ── CAPA (Phase 4) ──────────────────────────────────────────────────────────


class Capa(Chattered, BaseModel):
    """A Corrective and Preventive Action — net-new, the legacy module had
    nothing like this.

    ``source_type``/``source_id`` are a polymorphic, non-FK pointer back to
    whatever raised this CAPA (an audit finding, a deviation, or something
    with no row at all, like a management review) — the same idiom Chatter's
    ``res_model``/``res_id`` and ``QadmSignature.entity_id`` already use, and
    for the same reason: it has to support sources this schema cannot
    enumerate in advance. Where referential integrity actually matters is the
    *reverse* pointer on the spawning record (``Finding.capa_id``), which is
    a real FK — see ``services/capa.py::spawn_capa_from_finding``.

    The effectiveness check is a single inline field set for v1, not a
    repeatable child table: a ``not_effective`` outcome reopens the CAPA to
    ``action_planning`` for another round rather than creating a new dated
    row (see the approved plan for why).
    """

    __tablename__ = "qadm_capa"

    __chatter_model__ = "qadm_capa"
    __chatter_track__ = {}
    TRACKED_FIELDS = {
        "problem_description": "Problem description",
        "root_cause_method": "Root cause method",
        "root_cause_summary": "Root cause summary",
        "corrective_action_plan": "Corrective action plan",
        "preventive_action_plan": "Preventive action plan",
        "owner_id": "Owner",
        "due_date": "Due date",
        "implementation_notes": "Implementation notes",
        "implemented_at": "Implemented at",
        "effectiveness_check_due_date": "Effectiveness check due",
        "effectiveness_check_notes": "Effectiveness check notes",
        "effectiveness_check_outcome": "Effectiveness outcome",
    }

    capa_number = Column(String(32), nullable=False, index=True)
    source_type = Column(
        Enum(CapaSourceType, name="qadm_capa_source_type", native_enum=True),
        nullable=False,
    )
    source_id = Column(UUID(as_uuid=True), nullable=True)

    problem_description = Column(Text, nullable=False)

    root_cause_method = Column(
        Enum(RootCauseMethod, name="qadm_root_cause_method", native_enum=True),
        nullable=True,
    )
    root_cause_summary = Column(Text, nullable=True)

    corrective_action_plan = Column(Text, nullable=True)
    preventive_action_plan = Column(Text, nullable=True)
    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date = Column(Date, nullable=True)

    implementation_notes = Column(Text, nullable=True)
    implemented_at = Column(DateTime(timezone=True), nullable=True)

    effectiveness_check_due_date = Column(Date, nullable=True)
    effectiveness_check_notes = Column(Text, nullable=True)
    effectiveness_check_outcome = Column(
        Enum(EffectivenessOutcome, name="qadm_effectiveness_outcome", native_enum=True),
        nullable=True,
    )

    state = Column(
        Enum(CapaState, name="qadm_capa_state", native_enum=True),
        nullable=False,
        default=CapaState.draft,
        server_default=CapaState.draft.value,
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_reason = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_qadm_capa_company_state", "company_id", "state"),
        Index("ix_qadm_capa_source", "source_type", "source_id"),
    )


register_chatter_model(Capa, app_name="qadm", title_field="capa_number", label="CAPA")


class CapaAction(BaseModel):
    """One multi-owner sub-task under a CAPA's corrective action plan.

    Looser than Document Format's checklist on purpose — see
    ``domain/state_machine.py::CapaActionState`` for why this is CRUD with a
    simple state field rather than a full transition table.
    """

    __tablename__ = "qadm_capa_action"

    capa_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_capa.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description = Column(Text, nullable=False)
    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_date = Column(Date, nullable=True)
    state = Column(
        Enum(CapaActionState, name="qadm_capa_action_state", native_enum=True),
        nullable=False,
        default=CapaActionState.pending,
        server_default=CapaActionState.pending.value,
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_qadm_capa_action_capa", "capa_id"),)


# ── Deviation / NCR (Phase 5) ────────────────────────────────────────────────


class Deviation(Chattered, BaseModel):
    """A deviation or non-conformance report — net-new, the legacy module had
    no concept of this at all.

    One table with a ``record_type`` discriminator (not two tables): a
    deviation and a non-conformance share an identical workflow shape, same
    reasoning as ``Audit.audit_type``. ``capa_id`` is the real, FK-enforced
    reverse pointer written atomically alongside a CAPA's own polymorphic
    ``source_type``/``source_id`` by ``services/capa.py::spawn_capa_from_deviation``
    — see ``Finding.capa_id`` for why both directions exist. A record
    dispositioned ``capa_required`` cannot close until this is set.

    ``recurrence_of_id`` is a self-FK (SET NULL, not RESTRICT — a deviation
    this one recurred from can still be deleted/archived independently
    without blocking this row) for recording that this is a repeat of an
    earlier deviation, which ``recurrence_flag`` surfaces without a join.
    """

    __tablename__ = "qadm_deviation"

    __chatter_model__ = "qadm_deviation"
    __chatter_track__ = {}
    TRACKED_FIELDS = {
        "description": "Description",
        "immediate_containment_action": "Immediate containment action",
        "investigation_summary": "Investigation summary",
        "root_cause_summary": "Root cause summary",
        "study_id": "Study",
        "room_id": "Room",
        "reported_by_id": "Reported by",
        "disposition_outcome": "Disposition",
        "disposition_reason": "Disposition reason",
        "recurrence_flag": "Recurrence",
        "recurrence_of_id": "Recurrence of",
        "capa_id": "CAPA",
    }

    deviation_number = Column(String(32), nullable=False, index=True)
    record_type = Column(
        Enum(DeviationRecordType, name="qadm_deviation_record_type", native_enum=True),
        nullable=False,
    )
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    reported_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    description = Column(Text, nullable=False)
    immediate_containment_action = Column(Text, nullable=True)
    investigation_summary = Column(Text, nullable=True)
    root_cause_summary = Column(Text, nullable=True)
    disposition_outcome = Column(
        Enum(
            DeviationDispositionOutcome,
            name="qadm_deviation_disposition_outcome",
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
        ForeignKey("qadm_deviation.id", ondelete="SET NULL"),
        nullable=True,
    )
    capa_id = Column(
        UUID(as_uuid=True),
        ForeignKey("qadm_capa.id", ondelete="SET NULL"),
        nullable=True,
    )
    state = Column(
        Enum(DeviationState, name="qadm_deviation_state", native_enum=True),
        nullable=False,
        default=DeviationState.draft,
        server_default=DeviationState.draft.value,
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_reason = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_qadm_deviation_company_state", "company_id", "state"),
        Index("ix_qadm_deviation_study", "study_id"),
        Index("ix_qadm_deviation_room", "room_id"),
    )


register_chatter_model(
    Deviation, app_name="qadm", title_field="deviation_number", label="Deviation"
)


# Registers the record types above as Document Library link targets. At the
# end of the file, like the Chatter registrations: it needs these classes.
from . import document_links  # noqa: E402,F401
