"""add attachments (generic file-attached-to-any-record)

Revision ID: a1c3f9d8e204
Revises: 79edb48232c9
Create Date: 2026-11-11

Odoo's ``ir_attachment`` links a file to any record through a
``(res_model, res_id)`` pair with no database foreign key, delegating every
access check to the target record's own permissions instead of keeping one
of its own. This is that same shape here, reusing Chatter's existing
``res_model`` registry for the permission delegation (see
``api/v1/attachments/__init__.py``) rather than a new one.

No FK on (res_model, res_id) is deliberate, mirroring every Chatter table
(``chatter_messages``, ``chatter_followers``, ``chatter_activities``): the
polymorphic target can't be expressed as a single FK since `res_model`
varies per row, and even if it could, an attachment belongs in a record's
audit history, which must survive the record's own deletion.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1c3f9d8e204"
down_revision: str | Sequence[str] | None = "79edb48232c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("res_model", sa.String(length=64), nullable=False),
        sa.Column("res_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_backend", sa.String(length=10), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_attachments_company_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_id"],
            ["users.id"],
            name="fk_attachments_uploaded_by_id",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_attachments_company_id", "attachments", ["company_id"])
    op.create_index(
        "ix_attachments_record", "attachments", ["res_model", "res_id", "created_at"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("attachments")
