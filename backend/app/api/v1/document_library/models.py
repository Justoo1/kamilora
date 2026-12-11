"""Document Library tables (``dl_``).

A folder tree holds documents; a document is a name plus an append-only list
of versions (the bytes live in ``core.storage``); a document can be linked to
any number of records. Nothing here is ever hard-deleted by the API:

* a version row is written once and never updated, apart from ``purged_at``
  when its bytes are removed at the end of retention;
* a document moves ``active`` → ``trashed`` → ``purged`` and the row (with its
  Chatter history) stays, so "what was here, who removed it and why" survives
  the file itself;
* an access-log row is written once per download or preview and never
  changed.

Deliberately not here yet (a later phase of the design): the study
"released for destruction" record.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from core.model import Base, BaseModel

#: Folder access levels, weakest first. ``services/access.py`` compares them
#: by position.
ACCESS_LEVELS = ("read", "write", "manage")

DOCUMENT_STATES = ("active", "trashed", "purged")
DOCUMENT_SOURCES = ("upload", "attachment_migration", "bulk_import")
# ``ai_read``: the AI Assistant quoted the document's text to this user in an
# answer (ai_assistant/doc_index.py) — a read on their behalf, so it is logged
# like a preview.
ACCESS_ACTIONS = ("download", "preview", "ai_read")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class DlFolder(Chattered, BaseModel):
    """One folder. A top-level folder (``parent_id`` NULL) always sets its own
    access; a sub-folder inherits its parent's unless ``inherit_access`` is
    off, in which case its own ``dl_folder_access`` rows apply to it and to
    everything below it that inherits."""

    __tablename__ = "dl_folder"
    __chatter_model__ = "dl_folder"
    __table_args__ = (
        # Sibling names are unique ignoring case. Names are stored normalised
        # (trimmed, inner spaces collapsed), so lower() is the whole key; the
        # service checks first and names the clash, this is the backstop.
        Index(
            "uq_dl_folder_sibling_name",
            "company_id",
            text("coalesce(parent_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("lower(name)"),
            unique=True,
        ),
        CheckConstraint(
            "parent_id IS NOT NULL OR inherit_access = false",
            name="ck_dl_folder_top_level_sets_access",
        ),
        # One folder per record ("AUD-2026-0001"), wherever it sits.
        Index(
            "uq_dl_folder_record",
            "company_id",
            "res_model",
            "res_id",
            unique=True,
            postgresql_where=text("res_model IS NOT NULL"),
        ),
    )

    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_folder.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    inherit_access = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    #: Created by an integration (e.g. "Quality Assurance"); cannot be
    #: renamed, moved or deleted from the API.
    is_system = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: Set on a study's folder: everything under it is study-related, which
    #: decides its retention (see ``services/documents.py::purgeable_at``).
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Set on a record's own folder (``services/integration.py``), so the
    #: folder is found again — and moved with the record — whatever its name.
    res_model = Column(String(64), nullable=True)
    res_id = Column(UUID(as_uuid=True), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    access_entries = relationship(
        "DlFolderAccess", cascade="all, delete-orphan", lazy="selectin"
    )


class DlFolderAccess(BaseModel):
    """One security group's level on a folder that sets its own access."""

    __tablename__ = "dl_folder_access"
    __table_args__ = (
        UniqueConstraint("folder_id", "group_id", name="uq_dl_folder_access_group"),
        CheckConstraint(_in("level", ACCESS_LEVELS), name="ck_dl_folder_access_level"),
    )

    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_folder.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("security_groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    level = Column(String(10), nullable=False)


dl_document_tag = Table(
    "dl_document_tag",
    Base.metadata,
    Column(
        "document_id",
        UUID(as_uuid=True),
        ForeignKey("dl_document.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        UUID(as_uuid=True),
        ForeignKey("dl_tag.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    ),
)


class DlDocument(Chattered, BaseModel):
    __tablename__ = "dl_document"
    __chatter_model__ = "dl_document"
    __table_args__ = (
        # Two live documents in one folder may not share a name (ignoring
        # case); a trashed or purged one no longer holds its name.
        Index(
            "uq_dl_document_active_name",
            "folder_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
        Index("ix_dl_document_folder_state", "company_id", "folder_id", "state"),
        CheckConstraint(_in("state", DOCUMENT_STATES), name="ck_dl_document_state"),
        CheckConstraint(_in("source", DOCUMENT_SOURCES), name="ck_dl_document_source"),
    )

    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_folder.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    owner_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    current_version_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "dl_document_version.id",
            ondelete="RESTRICT",
            name="fk_dl_document_current_version_id",
            use_alter=True,
        ),
        nullable=True,
    )
    locked_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    locked_at = Column(DateTime(timezone=True), nullable=True)
    state = Column(
        String(10), nullable=False, default="active", server_default="active"
    )
    trashed_at = Column(DateTime(timezone=True), nullable=True)
    trashed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    trash_reason = Column(Text, nullable=True)
    purged_at = Column(DateTime(timezone=True), nullable=True)
    #: Set while a signed record pins one of this document's versions; a
    #: document on hold cannot be trashed.
    legal_hold = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    source = Column(
        String(24), nullable=False, default="upload", server_default="upload"
    )

    folder = relationship("DlFolder", lazy="joined")
    current_version = relationship(
        "DlDocumentVersion", foreign_keys=[current_version_id], post_update=True
    )
    versions = relationship(
        "DlDocumentVersion",
        foreign_keys="DlDocumentVersion.document_id",
        order_by="DlDocumentVersion.version_no.desc()",
        back_populates="document",
    )
    tags = relationship("DlTag", secondary=dl_document_tag, lazy="selectin")
    links = relationship("DlDocumentLink", back_populates="document")


class DlDocumentVersion(BaseModel):
    """One uploaded file. Written once; only ``purged_at`` ever changes."""

    __tablename__ = "dl_document_version"
    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_dl_document_version_no"),
    )

    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_no = Column(Integer, nullable=False)
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(255), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    storage_backend = Column(String(10), nullable=False)
    storage_key = Column(String(512), nullable=False)
    checksum_sha256 = Column(String(64), nullable=False)
    #: Why this version exists. Required from version 2 on.
    change_note = Column(Text, nullable=True)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    purged_at = Column(DateTime(timezone=True), nullable=True)

    document = relationship(
        "DlDocument", foreign_keys=[document_id], back_populates="versions"
    )


class DlVersionPreview(BaseModel):
    """The PDF a Word or Excel version is shown as in the browser, made once
    from that version's verified bytes and kept, so the next preview is
    instant. Derived data, kept apart so a version row stays write-once; it is
    removed with the version's files when the document is purged."""

    __tablename__ = "dl_version_preview"
    __table_args__ = (
        UniqueConstraint("version_id", name="uq_dl_version_preview_version"),
    )

    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document_version.id", ondelete="CASCADE"),
        nullable=False,
    )
    storage_backend = Column(String(10), nullable=False)
    storage_key = Column(String(512), nullable=False)
    checksum_sha256 = Column(String(64), nullable=False)


class DlAccessLog(BaseModel):
    """One download, preview, or AI Assistant read. Written once, never
    changed or deleted."""

    __tablename__ = "dl_access_log"
    __table_args__ = (
        Index("ix_dl_access_log_document", "document_id", "occurred_at"),
        CheckConstraint(_in("action", ACCESS_ACTIONS), name="ck_dl_access_log_action"),
    )

    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document_version.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action = Column(String(10), nullable=False)
    occurred_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(255), nullable=True)
    #: The record whose "Linked documents" panel it was opened from, if any.
    via_res_model = Column(String(64), nullable=True)
    via_res_id = Column(UUID(as_uuid=True), nullable=True)


class DlTagCategory(BaseModel):
    __tablename__ = "dl_tag_category"
    __table_args__ = (
        Index(
            "uq_dl_tag_category_name",
            "company_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    name = Column(String(64), nullable=False)
    sequence = Column(Integer, nullable=False, default=10, server_default="10")

    tags = relationship(
        "DlTag",
        back_populates="category",
        order_by="DlTag.name",
        lazy="selectin",
    )


class DlTag(BaseModel):
    __tablename__ = "dl_tag"
    __table_args__ = (
        Index("uq_dl_tag_name", "category_id", text("lower(name)"), unique=True),
        # Named by hand: the default (ix_dl_tag_category_id) is already the
        # name of dl_tag_category's own id index.
        Index("ix_dl_tag_category", "category_id"),
        CheckConstraint(
            "color IS NULL OR (color >= 0 AND color <= 11)", name="ck_dl_tag_color"
        ),
    )

    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_tag_category.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name = Column(String(64), nullable=False)
    #: A palette index (0-11), the way Odoo colours tags; the frontend owns
    #: the palette.
    color = Column(Integer, nullable=True)

    category = relationship("DlTagCategory", back_populates="tags")


class DlDocumentLink(BaseModel):
    """ "This document is used by that record." Polymorphic, no FK to the
    record — the same ``(res_model, res_id)`` address Chatter uses — so any
    registered link target (``registry.py``) can hold documents with no
    schema change here."""

    __tablename__ = "dl_document_link"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "res_model", "res_id", name="uq_dl_document_link_record"
        ),
        Index("ix_dl_document_link_record", "res_model", "res_id"),
    )

    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)
    #: The record's title when linked (Chatter registry's ``title_field``).
    res_name = Column(String(255), nullable=True)
    #: NULL follows the latest version; set once the record is signed, so the
    #: record keeps showing the version it was signed with.
    pinned_version_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document_version.id", ondelete="RESTRICT"),
        nullable=True,
    )
    linked_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    linked_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    document = relationship("DlDocument", back_populates="links")


class DlSettings(Chattered, BaseModel):
    """A company's retention rules, set by a Document Admin on Configuration →
    Retention (team decision 2026-11-17: the period is the company's to set,
    not fixed in code). No row means the defaults below. Every change is a
    note on this row's own thread."""

    __tablename__ = "dl_settings"
    __chatter_model__ = "dl_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_dl_settings_company"),
        CheckConstraint(
            "trash_retention_days BETWEEN 1 AND 3650", name="ck_dl_settings_trash_days"
        ),
        CheckConstraint(
            "study_retention_years IS NULL OR study_retention_years BETWEEN 1 AND 100",
            name="ck_dl_settings_study_years",
        ),
    )

    #: Days a trashed document that is not study-related waits before it may
    #: be purged.
    trash_retention_days = Column(
        Integer, nullable=False, default=7, server_default="7"
    )
    #: Years a study-related document is kept after its study is completed.
    #: NULL: kept until the study is released for destruction — no timer.
    study_retention_years = Column(Integer, nullable=True)
    updated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    @property
    def title(self) -> str:
        return "Retention settings"


IMPORT_SOURCES = ("attachment", "bulk_import")


class DlImportMap(BaseModel):
    """Where a document came from when it was brought in rather than
    uploaded — an ``attachments`` row, a file of the bulk import — so running
    the move again finds what is already done instead of copying it twice."""

    __tablename__ = "dl_import_map"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "source", "source_key", name="uq_dl_import_map_source"
        ),
        CheckConstraint(_in("source", IMPORT_SOURCES), name="ck_dl_import_map_source"),
    )

    source = Column(String(24), nullable=False)
    #: The source's own key: an attachment id, a relative path + checksum.
    source_key = Column(String(512), nullable=False)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("dl_document.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


def _register_chatter() -> None:
    # Imported here, not at the top: the access check imports these models.
    from api.v1.chatter.registry import register_chatter_model

    from .services.access import document_visible_to, folder_visible_to

    register_chatter_model(
        DlFolder,
        app_name="document_library",
        title_field="name",
        label="Folder",
        visible_to=folder_visible_to,
    )
    register_chatter_model(
        DlSettings,
        app_name="document_library",
        title_field="title",
        label="Retention settings",
    )
    register_chatter_model(
        DlDocument,
        app_name="document_library",
        title_field="name",
        label="Document",
        visible_to=document_visible_to,
    )


_register_chatter()
