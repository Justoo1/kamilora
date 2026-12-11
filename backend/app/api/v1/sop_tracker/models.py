import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class DocumentType(BaseModel):
    __tablename__ = "sop_document_types"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    code_prefix = Column(String(32), nullable=False)
    # Opt-in: a type appears in the SOP index unless an admin deliberately
    # excludes it. Defaulting this True would hide every new type from the
    # controlled document list without anyone asking for that.
    excluded_index = Column(Boolean, nullable=False, default=False)
    is_internal = Column(Boolean, nullable=False, default=False)
    last_type_count = Column(Integer, nullable=False, default=0)

    # The Sequence documents of this type are numbered from (migration
    # 4c5d6e7f8a9b). Supersedes the ``last_type_count`` counter above, which
    # that migration backfilled from — ``services/documents.py`` draws here.
    sequence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sequences.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # `services/documents.py` both draws from this and rewinds it on recompute,
    # so the relationship is read as well as the id.
    sequence = relationship("Sequence", foreign_keys=[sequence_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_sop_document_type_name_per_company"
        ),
        UniqueConstraint(
            "company_id",
            "code_prefix",
            name="uq_sop_document_type_code_prefix_per_company",
        ),
    )


class Document(Chattered, BaseModel):
    __tablename__ = "sop_documents"
    __chatter_model__ = "sop_documents"
    # Deviates from Odoo (which had no SOP tracking): only fields with no
    # existing explicit sop_record() at their mutation site are tracked here
    # (owner transfer already posts its own message in update_document, so
    # it's deliberately left out to avoid a duplicate entry per change).
    __chatter_track__ = {
        "name": "Name",
        "type_id": "Document Type",
        "active": "Active",
        "sequence": "Order",
    }

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_document_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    type_count = Column(Integer, nullable=False)
    can_modify = Column(Boolean, nullable=False, default=True)
    active = Column(Boolean, nullable=False, default=True, index=True)
    # Manual display order within a document type's card column (admin-only to set).
    # Lower values show first; ties fall back to whatever the active sort is. New
    # documents default far out so they sort after any manually-ordered ones
    # instead of colliding at the front of the column.
    sequence = Column(
        Integer, nullable=False, default=1_000_000, server_default="1000000"
    )

    # Unarchiving is a request, not an instant flip: it sits here pending the
    # document owner's (or an admin's) explicit approval before `active` ever
    # becomes True again. Not in __chatter_track__ — it gets its own explicit
    # sop_record() with the reason (generic field-tracking has no reason slot).
    pending_unarchive = Column(
        Boolean, nullable=False, default=False, server_default="false", index=True
    )
    pending_unarchive_reason = Column(Text, nullable=True)
    pending_unarchive_requested_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    pending_unarchive_requested_at = Column(DateTime(timezone=True), nullable=True)
    # Display-only: the reason from the most recently REJECTED unarchive
    # request, so the header can show it. Cleared on the next request or approval.
    last_unarchive_rejection_reason = Column(Text, nullable=True)

    type = relationship("DocumentType")
    external_users = relationship(
        "User",
        secondary="sop_document_external_users",
        lazy="selectin",
    )
    versions = relationship(
        "SopVersion",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SopVersion.created_at.desc()",
    )

    __table_args__ = (
        Index(
            "ix_sop_documents_company_active_type", "company_id", "active", "type_id"
        ),
    )


class DocumentArchiveAction(str, enum.Enum):
    archived = "archived"
    unarchive_requested = "unarchive_requested"
    unarchive_approved = "unarchive_approved"
    unarchive_rejected = "unarchive_rejected"


class DocumentArchiveHistory(BaseModel):
    """Immutable, append-only audit trail of every archive/unarchive state
    change on a Document — one row per event, never updated or deleted.
    Modeled on HrDocumentHistory: the actor FK uses SET NULL so the audit
    trail survives a user's deletion. document_id stays RESTRICT (not SET
    NULL) because documents are never hard-deleted in this module.
    """

    __tablename__ = "sop_document_archive_history"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    action = Column(
        Enum(
            DocumentArchiveAction, name="sop_document_archive_action", native_enum=True
        ),
        nullable=False,
    )
    reason = Column(Text, nullable=True)  # null only for unarchive_approved
    actor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index(
            "ix_sop_document_archive_history_doc_created",
            "document_id",
            "created_at",
        ),
    )


class WordException(BaseModel):
    __tablename__ = "sop_word_exceptions"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    word = Column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "word", name="uq_sop_word_exception_per_company"
        ),
    )


class SopVersionState(str, enum.Enum):
    draft = "draft"
    # Submitted by someone who does not own the document: waiting for the
    # document's owner to sign as its author ("Prepared by"). A version its
    # document owner submits never stops here, their signature at submit is
    # the author signature. See services/versions.py::submit_version /
    # owner_sign_version.
    awaiting_owner = "awaiting_owner"
    # Reviewer sign-off, gated behind FEATURE_SOP_REVIEWER. Only reachable
    # when that flag is on for this region — otherwise submit goes straight
    # draft -> inqueue and this state is never used. See
    # services/versions.py::submit_version / review_version.
    in_review = "in_review"
    inqueue = "inqueue"
    approved = "approved"
    rejected = "rejected"
    edit = "edit"


# What audit entries print (CB-17): the same labels as the frontend's
# VERSION_STATE_LABELS (lib/sop-tracker.ts).
SOP_VERSION_STATE_LABELS = {
    SopVersionState.draft: "Draft",
    SopVersionState.awaiting_owner: "Awaiting Owner Signature",
    SopVersionState.in_review: "In Review",
    SopVersionState.inqueue: "In Queue",
    SopVersionState.approved: "Approved",
    SopVersionState.rejected: "Rejected",
    SopVersionState.edit: "Editing",
}


class SopVersionDuration(str, enum.Enum):
    new = "new"
    old = "old"


class SopVersion(Chattered, BaseModel):
    __tablename__ = "sop_versions"
    __chatter_model__ = "sop_versions"
    # Deliberately narrow: state/owner/approver/reason_for_reject/date_effective
    # all change atomically with their own sop_record() call (submit/approve/
    # reject/reassign), so tracking them here would double-post the same event.
    # reason_for_change is the one field a draft owner can edit repeatedly
    # (via update_version) with no notification at all today.
    __chatter_track__ = {
        "reason_for_change": "Reason for Change",
    }

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    state = Column(
        Enum(SopVersionState, name="sop_version_state", native_enum=True),
        nullable=False,
        default=SopVersionState.draft,
    )
    prior_state = Column(
        Enum(SopVersionState, name="sop_version_state", native_enum=True),
        nullable=True,
    )
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approver_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Who owned the document when this version was prepared: the name printed
    # beside "Prepared by". owner_id above is the submitter, whoever raised
    # the revision, and need not be the same person. Set when the version is
    # created and again each time it is submitted, so a change of document
    # owner while it is a draft is picked up and a signed version keeps the
    # owner it was signed under. NULL only on rows nothing has stamped yet;
    # readers fall back to owner_id.
    document_owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    revision_count = Column(Integer, nullable=False, default=0)
    rev_number = Column(Integer, nullable=False, default=0)
    datetime_approved = Column(DateTime(timezone=True), nullable=True)
    date_effective = Column(DateTime(timezone=True), nullable=True)
    is_effective = Column(Boolean, nullable=False, default=False)
    is_rejected = Column(Boolean, nullable=False, default=False)
    is_master_reject = Column(Boolean, nullable=False, default=True)
    reason_for_change = Column(Text, nullable=True)
    reason_for_reject = Column(Text, nullable=True)

    # Six content sections (HTML allowed; trust the frontend WYSIWYG)
    content = Column(Text, nullable=True)
    definitions = Column(Text, nullable=True)
    safety = Column(Text, nullable=True)
    equipment_and_materials = Column(Text, nullable=True)
    references = Column(Text, nullable=True)
    attachments_appendices = Column(Text, nullable=True)

    duration = Column(
        Enum(SopVersionDuration, name="sop_version_duration", native_enum=True),
        nullable=False,
        default=SopVersionDuration.new,
    )
    can_edit = Column(Boolean, nullable=False, default=True)
    # A revision starts life as a draft under construction, so it starts
    # unlocked. approve_version() is what freezes it; unlock_version() reopens it.
    locked = Column(Boolean, nullable=False, default=False)
    # Old history kept for the record but out of the way: set by the Odoo
    # migration on versions older than the current and previous one (the
    # version history shows them behind "Show archived versions"). Kamilora's own
    # approve flow never sets it — whether to archive going forward is still
    # an open decision (2026-10-20).
    is_archived = Column(Boolean, nullable=False, default=False, server_default="false")

    document = relationship("Document", back_populates="versions")

    __table_args__ = (
        Index(
            "ix_sop_versions_document_state",
            "document_id",
            "state",
            "datetime_approved",
        ),
        Index("ix_sop_versions_state_effective", "state", "is_effective"),
    )


class SopVersionAttachment(BaseModel):
    """A file attached to one SOP revision (Odoo: ``attachment_ids``, a
    Many2many to ``ir.attachment`` on the modification request).

    Not the same thing as ``SopVersion.attachments_appendices``: that is the
    printed "6.0 Attachments" section, which only *lists* the attachments. These
    are the files themselves -- the checklist, the form, the template.

    Files belong to a revision, as they did in Odoo, so "which checklist went
    with Rev 3" keeps an answer after Rev 4 replaces it. A new revision starts
    with the previous one's files (Odoo's ``copy_procedures`` did the same); the
    copied rows point at the SAME stored object rather than duplicating the
    bytes, which is why deleting a row only deletes the object once no row
    references it any more (services/attachments.py::delete_attachment).

    Bytes go through ``core/storage.py`` (R2 in production); the row keeps
    ``(backend, storage_key)`` and downloads stream through the API behind the
    document's row rule -- never a public R2 URL, since these are controlled
    documents.
    """

    __tablename__ = "sop_version_attachments"

    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    backend = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    mime_type = Column(String(255), nullable=True)
    size_bytes = Column(BigInteger, nullable=False, default=0, server_default="0")
    #: SHA-256 of the bytes, recorded at upload. Lets anyone check a downloaded
    #: copy is the one that was attached, and lets the Odoo migration recognise
    #: a file it already brought over.
    checksum_sha256 = Column(String(64), nullable=True)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Set when the row was copied forward from the previous revision's file
    #: rather than uploaded to this one.
    carried_from_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_version_attachments.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_sop_version_attachments_storage", "backend", "storage_key"),
    )


class SignatureKind(str, enum.Enum):
    # The author signature, printed beside "Prepared by". Made by the
    # document's owner: at submit when they submit the version themselves,
    # otherwise in the owner-signature step that follows. The name is from
    # when the submitter always signed it.
    submitter = "submitter"
    # Reviewer sign-off — only ever created when FEATURE_SOP_REVIEWER is on
    # for this region. See SopVersionState.in_review.
    reviewer = "reviewer"
    approver = "approver"


class Signature(BaseModel):
    __tablename__ = "sop_signatures"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(
        Enum(SignatureKind, name="sop_signature_kind", native_enum=True),
        nullable=False,
    )
    image_base64 = Column(Text, nullable=False)
    signed_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    signed_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "version_id", "kind", name="uq_sop_signature_per_version_kind"
        ),
        Index("ix_sop_signatures_version_kind", "version_id", "kind"),
    )


class Procedure(BaseModel):
    __tablename__ = "sop_procedures"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_procedures.id", ondelete="CASCADE"),
        nullable=True,
    )
    sequence = Column(Integer, nullable=False, default=0)
    name = Column(String(255), nullable=False)
    content = Column(Text, nullable=True)
    depth = Column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "depth >= 0 AND depth <= 5",
            name="ck_sop_procedures_depth_range",
        ),
        Index("ix_sop_procedures_version_sequence", "version_id", "sequence"),
        Index("ix_sop_procedures_parent_id", "parent_id"),
    )


# Declared as plain Tables — not ORM models — because they have no extra columns
# beyond the composite PK and CASCADE FKs.
sop_reading_group_employees = Table(
    "sop_reading_group_employees",
    BaseModel.metadata,
    Column(
        "reading_group_id",
        UUID(as_uuid=True),
        ForeignKey("sop_reading_groups.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "employee_id",
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

sop_reading_group_documents = Table(
    "sop_reading_group_documents",
    BaseModel.metadata,
    Column(
        "reading_group_id",
        UUID(as_uuid=True),
        ForeignKey("sop_reading_groups.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "document_id",
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

sop_document_external_users = Table(
    "sop_document_external_users",
    BaseModel.metadata,
    Column(
        "document_id",
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id",
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ReadingGroup(Chattered, BaseModel):
    __tablename__ = "sop_reading_groups"
    __chatter_model__ = "sop_reading_groups"
    __chatter_track__: dict[str, str] = {}

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)

    employees = relationship(
        "Employee",
        secondary=sop_reading_group_employees,
        lazy="selectin",
    )
    documents = relationship(
        "Document",
        secondary=sop_reading_group_documents,
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_sop_reading_group_name_per_company"
        ),
    )


class SopReadingStatus(str, enum.Enum):
    unread = "unread"
    updated = "updated"
    read = "read"


class SopReadingStatusLabel(str, enum.Enum):
    new = "new"
    update = "update"
    old = "old"


class Reading(BaseModel):
    __tablename__ = "sop_readings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    date_read = Column(DateTime(timezone=True), nullable=True)
    last_reminder_sent_at = Column(DateTime(timezone=True), nullable=True)
    is_printed = Column(Boolean, nullable=False, default=False)
    has_viewed = Column(Boolean, nullable=False, default=False)
    viewed_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(
        Enum(SopReadingStatusLabel, name="sop_reading_status_label", native_enum=True),
        nullable=False,
        default=SopReadingStatusLabel.new,
    )
    read_status = Column(
        Enum(SopReadingStatus, name="sop_reading_status", native_enum=True),
        nullable=False,
        default=SopReadingStatus.unread,
    )
    version_code = Column(
        String(64), nullable=True
    )  # denormalised: Document.code snapshot
    active = Column(Boolean, nullable=False, default=True, index=True)

    __table_args__ = (
        UniqueConstraint("user_id", "version_id", name="uq_sop_reading_user_version"),
        Index("ix_sop_readings_user_status_active", "user_id", "read_status", "active"),
        Index("ix_sop_readings_document_active", "document_id", "active"),
        Index("ix_sop_readings_company_active", "company_id", "active"),
    )


class LatestDocumentReadStatus(BaseModel):
    __tablename__ = "sop_latest_read_status"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    reading_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_readings.id", ondelete="SET NULL"),
        nullable=True,
    )
    date_read = Column(DateTime(timezone=True), nullable=True)
    read_status = Column(
        Enum(
            SopReadingStatus,
            name="sop_reading_status",
            native_enum=True,
            create_type=False,
        ),
        nullable=False,
        default=SopReadingStatus.unread,
    )

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "user_id",
            name="uq_sop_latest_read_status_per_doc_user",
        ),
        Index(
            "ix_sop_latest_read_status_doc_user",
            "document_id",
            "user_id",
        ),
    )


class SopIndexSnapshot(BaseModel):
    """A frozen, named copy of the SOP index at generation time (admin-only,
    manual — see Reports > SOP index > Snapshots). Reopening an old snapshot
    later must keep showing what existed back then, so its categories/
    documents are real rows here, not a live query."""

    __tablename__ = "sop_index_snapshots"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    include_internal = Column(Boolean, nullable=False, default=False)
    generated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_printed_at = Column(DateTime(timezone=True), nullable=True)

    categories = relationship(
        "SopIndexSnapshotCategory",
        cascade="all, delete-orphan",
        order_by="SopIndexSnapshotCategory.type_name",
    )


class SopIndexSnapshotCategory(BaseModel):
    __tablename__ = "sop_index_snapshot_categories"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    snapshot_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_index_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # SET NULL (not CASCADE): a category deleted later shouldn't delete the
    # frozen snapshot row that references it — the frozen name/prefix below
    # is what's actually displayed.
    type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_document_types.id", ondelete="SET NULL"),
        nullable=True,
    )
    type_name = Column(String(255), nullable=False)
    code_prefix = Column(String(32), nullable=False)
    is_internal = Column(Boolean, nullable=False, default=False)

    documents = relationship(
        "SopIndexSnapshotDocument",
        cascade="all, delete-orphan",
        order_by="SopIndexSnapshotDocument.name",
    )


class SopIndexSnapshotDocument(BaseModel):
    __tablename__ = "sop_index_snapshot_documents"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    snapshot_category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_index_snapshot_categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sop_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    name = Column(String(255), nullable=False)
    code = Column(String(64), nullable=True)


# ── Chatter registration (after class definitions) ──────────────────────────
# Each SOP record type gets its own discussion thread + followers, with chatter
# RBAC inheriting the matching permission sub-app (a user who can read the
# record can read its thread). Mirrors Odoo, where document.document, the
# modification-request (SopVersion) and DocumentReadingGroup were all mail.thread.
# `app_name` is the RBAC app the thread inherits, and all three now resolve to
# the single collapsed app. `res_model` (each model's __chatter_model__) is a
# different thing — the thread key stored on every existing Message row — and
# deliberately keeps its historical value.
# Which verbs count as "may read a SOP thread". The two scoped readers hold
# read_external / read_internal_only and never `read`, so demanding `read` — as
# chatter did by default — shut an invited reviewer out of the activity log on
# the very document they were asked to review.
_SOP_THREAD_READ_ACTIONS = ("read", "read_external", "read_internal_only")


def _document_thread_visible(db, res_id, user_id) -> bool:
    """A document's thread is visible exactly when the document is."""
    from .services.documents import document_visible_to_user

    return document_visible_to_user(db, document_id=res_id, user_id=user_id)


def _version_thread_visible(db, res_id, user_id) -> bool:
    """A version's thread follows its parent document — same rule the version
    content itself uses."""
    from .services.documents import document_visible_to_user

    doc_id = db.query(SopVersion.document_id).filter(SopVersion.id == res_id).scalar()
    if doc_id is None:
        return False
    return document_visible_to_user(db, document_id=doc_id, user_id=user_id)


def _document_revision_threads(db, res_id) -> dict:
    """A document's Audit Trail also shows each of its revisions' threads,
    where submit, signing, approval, rejection and effective-date changes are
    recorded. Labelled with the revision number it has now."""
    return {
        ("sop_versions", vid): f"Rev {rev}"
        for vid, rev in db.query(SopVersion.id, SopVersion.rev_number).filter(
            SopVersion.document_id == res_id
        )
    }


def _reading_group_thread_visible(db, res_id, user_id) -> bool:
    """Reading groups are an administration surface, so their threads follow the
    verb that opens the screen rather than a row rule."""
    from .services.rights import has_sop_right

    return has_sop_right(db, user_id, "manage_readings")


# Each SOP record type gets its own discussion thread + followers. `app_name` is
# the RBAC app the thread inherits and all three resolve to the single collapsed
# app; `read_actions` widens the read gate to the scoped readers; `visible_to`
# then narrows it back to the rows that caller may actually see, because holding
# a verb says you may use the module, not which documents you may open.
register_chatter_model(
    Document,
    app_name="sop_tracker",
    title_field="name",
    read_actions=_SOP_THREAD_READ_ACTIONS,
    visible_to=_document_thread_visible,
    related_threads=_document_revision_threads,
)
register_chatter_model(
    SopVersion,
    app_name="sop_tracker",
    title_field="id",
    read_actions=_SOP_THREAD_READ_ACTIONS,
    visible_to=_version_thread_visible,
)
register_chatter_model(
    ReadingGroup,
    app_name="sop_tracker",
    title_field="name",
    read_actions=_SOP_THREAD_READ_ACTIONS,
    visible_to=_reading_group_thread_visible,
)
