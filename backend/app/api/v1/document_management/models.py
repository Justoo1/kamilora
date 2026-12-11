"""Document Management — Word (.docx) templates and the exports made from them.

Ported from the Odoo addon `document_management` (model `export.to.word`).
Despite its name the addon was never a document management system: it was a
registry of uploaded `.docx` files with Jinja tags, each bound to one Odoo
model plus one discriminator, and three routes that rendered a record into
the matching template with docxtpl. Versions, approvals, numbering and
read-and-sign live in Kamilora's SOP Tracker, not here (decisions 6 and 7).

What was deliberately NOT carried over from the addon, and why:

1. **The binding is (entity, discriminator), and it is unique.** Odoo bound a
   template to an `ir.model` plus three overlapping flags (`is_co`,
   `pharmacy_temp`, `deviation_report_type`) with no uniqueness, so a second
   upload made the export crash on a singleton read. Here a second upload
   for the same binding replaces the first.
2. **The entity is a small enum, not any model.** Odoo offered every model in
   the database; only `study` and `deviation.tracker` ever had a template.
3. **Tags are read at upload time** and checked against the key contract
   (`domain/contract.py`), so a template that asks for a key no export
   provides, or one that cannot parse, is flagged when it is uploaded rather
   than blank or crashing when it is exported.
4. **Dropped as dead:** `document_id`, `p_type`, `study_type_id` (a generic
   route that only worked when the study type was literally "Pharmacology"),
   `is_deviation` (implied by the discriminator), the `word.demo` tutorial
   model (built at the users' request on 2026-10-08, taken out again at
   theirs on 2026-10-16) and the broken selection wizard.

Files live in `core/storage.py` (R2 or local disk), keyed per company.
"""

import enum

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class TemplateEntity(str, enum.Enum):
    study = "study"
    deviation = "deviation"
    # The database type still carries "word_demo" (Postgres cannot drop an
    # enum value); migration 7ba9a21c19db deleted every row that used it.


class DocumentTemplate(BaseModel):
    """One uploaded `.docx`, bound to the kind of document it produces."""

    __tablename__ = "dm_templates"

    entity = Column(
        Enum(TemplateEntity, name="dm_template_entity_enum", native_enum=True),
        nullable=False,
    )
    #: One of `domain/contract.DISCRIMINATORS` — validated in the service, not
    #: by the database, so adding a document kind is a code change only.
    discriminator = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)

    storage_backend = Column(String(32), nullable=False)
    storage_key = Column(String(512), nullable=False)
    file_name = Column(String(255), nullable=False)
    size_bytes = Column(BigInteger, nullable=False, default=0, server_default="0")
    sha256 = Column(String(64), nullable=False)

    #: What the file asks for, as found at upload: every tag, the ones the
    #: contract does not know, and the ones that do not parse. Kept so the
    #: Templates page can show the check without re-reading the file.
    tags = Column(JSONB, nullable=False, default=list, server_default="[]")
    unknown_tags = Column(JSONB, nullable=False, default=list, server_default="[]")
    invalid_tags = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: The Variables panel's answers: {tag as the file has it: contract key},
    #: or "" to print nothing. Applied at export; the file stays as uploaded.
    tag_map = Column(JSONB, nullable=False, default=dict, server_default="{}")
    #: The record this template is for — a study for a study document, a
    #: deviation for a deviation report — and the one whose values the form
    #: shows. Empty: the document's default, used by every record without its
    #: own (Nii, 2026-10-17: "one template per document per record, plus an
    #: optional default for every other record"). No foreign key: it points
    #: at one of two tables.
    sample_record_id = Column(UUID(as_uuid=True), nullable=True)

    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id])

    __table_args__ = (
        # One template per document per record, and one default (no record)
        # per document. Migration 21f45af85df0 replaced the one-per-document
        # constraint.
        Index(
            "uq_dm_templates_record",
            "company_id",
            "discriminator",
            "sample_record_id",
            unique=True,
            postgresql_where=text("sample_record_id IS NOT NULL"),
        ),
        Index(
            "uq_dm_templates_default",
            "company_id",
            "discriminator",
            unique=True,
            postgresql_where=text("sample_record_id IS NULL"),
        ),
        Index("ix_dm_templates_company_entity", "company_id", "entity"),
    )

    def __repr__(self) -> str:
        return (
            f"<DocumentTemplate({self.entity.value}/{self.discriminator} {self.name})>"
        )
