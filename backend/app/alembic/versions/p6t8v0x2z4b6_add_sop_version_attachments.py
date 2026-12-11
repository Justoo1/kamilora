"""add sop version attachments

Revision ID: p6t8v0x2z4b6
Revises: 7dc37d95d94f
Create Date: 2026-11-03 00:00:00.000000

Files attached to an SOP revision — the Odoo SOP tracker's ``attachment_ids``
(Many2many to ir.attachment on the modification request), which the first
migration did not bring over. Distinct from ``sop_versions.attachments_appendices``,
the printed section that only lists them. Bytes live in R2 via core/storage.py;
the row keeps (backend, storage_key).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "p6t8v0x2z4b6"
down_revision: str | Sequence[str] | None = "7dc37d95d94f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sop_version_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("backend", sa.String(length=16), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("uploaded_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("carried_from_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["version_id"], ["sop_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["carried_from_id"], ["sop_version_attachments.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sop_version_attachments_id", "sop_version_attachments", ["id"])
    op.create_index(
        "ix_sop_version_attachments_company_id",
        "sop_version_attachments",
        ["company_id"],
    )
    op.create_index(
        "ix_sop_version_attachments_version_id",
        "sop_version_attachments",
        ["version_id"],
    )
    op.create_index(
        "ix_sop_version_attachments_storage",
        "sop_version_attachments",
        ["backend", "storage_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_sop_version_attachments_storage", "sop_version_attachments")
    op.drop_index("ix_sop_version_attachments_version_id", "sop_version_attachments")
    op.drop_index("ix_sop_version_attachments_company_id", "sop_version_attachments")
    op.drop_index("ix_sop_version_attachments_id", "sop_version_attachments")
    op.drop_table("sop_version_attachments")
