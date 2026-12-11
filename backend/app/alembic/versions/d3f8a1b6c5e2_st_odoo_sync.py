"""substance tracker: temporary Odoo 14 sync bookkeeping

Adds st_odoo_sync, one row per substance pushed back to the Odoo Pharmacy module
with "Sync to v1.0". Temporary: drop the table when Odoo is retired.

Revision ID: d3f8a1b6c5e2
Revises: b9e4d2c7a613
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d3f8a1b6c5e2"
down_revision: str | Sequence[str] | None = "b9e4d2c7a613"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "st_odoo_sync",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "substance_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.Integer(), nullable=False),
        sa.Column(
            "usage_map",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "synced_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("substance_id", name="uq_st_odoo_sync_substance"),
    )
    op.create_index("ix_st_odoo_sync_id", "st_odoo_sync", ["id"])
    op.create_index("ix_st_odoo_sync_company_id", "st_odoo_sync", ["company_id"])


def downgrade() -> None:
    op.drop_table("st_odoo_sync")
