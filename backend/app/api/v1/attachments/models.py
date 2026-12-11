from sqlalchemy import Column, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from core.model import BaseModel


class Attachment(BaseModel):
    """A file attached to an arbitrary record, addressed the same way a
    Chatter message is: ``(res_model, res_id)``, intentionally NOT a foreign
    key (see the module docstring). Deleting the parent record therefore
    never deletes its attachments by cascade — the same "no cascade deletes
    on domain records" rule Chatter follows, and the same reason: an
    attachment can be part of an audited record's history."""

    __tablename__ = "attachments"
    __table_args__ = (
        Index("ix_attachments_record", "res_model", "res_id", "created_at"),
    )

    res_model = Column(String(64), nullable=False)
    res_id = Column(UUID(as_uuid=True), nullable=False)
    #: The target record's display title (Chatter registry's `title_field`),
    #: captured once at upload time -- not kept in sync with the record, the
    #: same way a Chatter message's attribution survives the record being
    #: renamed or the row this points at going away. Optional: a record with
    #: no readable title at upload time (or one added before this column
    #: existed) simply has none.
    res_name = Column(String(255), nullable=True)

    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(255), nullable=False)
    size_bytes = Column(Integer, nullable=False)

    # Where core.storage actually put the bytes.
    storage_backend = Column(String(10), nullable=False)
    storage_key = Column(String(512), nullable=False)
    checksum_sha256 = Column(String(64), nullable=False)

    # SET NULL: an attachment survives its uploader being removed, same as a
    # Chatter message surviving its author.
    uploaded_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
