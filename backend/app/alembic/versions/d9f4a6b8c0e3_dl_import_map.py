"""document_library: dl_import_map (where a brought-in document came from)

Revision ID: d9f4a6b8c0e3
Revises: c8e3f5a7b9d2
Create Date: 2026-11-17 00:00:00.000000

Phase 4 moves the files attached to QADM records into the library; the
bulk import (Phase 5) brings in the network share. Each records its source
here, so a second run skips what the first already did. New table only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9f4a6b8c0e3"
down_revision: str | Sequence[str] | None = "c8e3f5a7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dl_import_map",
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("source_key", sa.String(length=512), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.CheckConstraint(
            "source IN ('attachment', 'bulk_import')", name="ck_dl_import_map_source"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["document_id"], ["dl_document.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "source", "source_key", name="uq_dl_import_map_source"),
    )
    op.create_index(op.f("ix_dl_import_map_company_id"), "dl_import_map", ["company_id"])
    op.create_index(op.f("ix_dl_import_map_document_id"), "dl_import_map", ["document_id"])
    op.create_index(op.f("ix_dl_import_map_id"), "dl_import_map", ["id"])


def downgrade() -> None:
    op.drop_table("dl_import_map")
