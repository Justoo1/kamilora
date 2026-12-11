"""document_library: a record's own folder (res_model, res_id on dl_folder)

Revision ID: c8e3f5a7b9d2
Revises: b7d2e4f6a8c1
Create Date: 2026-11-16 12:00:00.000000

Phase 3 files a record's documents into its own folder ("AUD-2026-0001")
and moves that folder when the record moves (its study changes). The folder
is found by the record, not by its name, so it carries the record's address;
one folder per record. New nullable columns only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8e3f5a7b9d2"
down_revision: str | Sequence[str] | None = "b7d2e4f6a8c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("dl_folder", sa.Column("res_model", sa.String(length=64), nullable=True))
    op.add_column("dl_folder", sa.Column("res_id", sa.UUID(), nullable=True))
    op.create_index(
        "uq_dl_folder_record",
        "dl_folder",
        ["company_id", "res_model", "res_id"],
        unique=True,
        postgresql_where=sa.text("res_model IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_dl_folder_record", table_name="dl_folder")
    op.drop_column("dl_folder", "res_id")
    op.drop_column("dl_folder", "res_model")
