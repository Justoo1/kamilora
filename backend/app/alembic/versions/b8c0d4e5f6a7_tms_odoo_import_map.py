"""test management — the Odoo import's ID map

Revision ID: b8c0d4e5f6a7
Revises: a7b9c3d4e5f6
Create Date: 2026-10-05

One row per imported Odoo record saying which Kamilora row it became, so the
import from the live database can be rerun until cutover and update rather
than duplicate. Written only by Test Management's Odoo importer (since removed).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8c0d4e5f6a7"
down_revision: str | Sequence[str] | None = "a7b9c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tms_odoo_import_map",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.String(32), nullable=False),
        sa.Column("local_table", sa.String(64), nullable=False),
        sa.Column("local_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "company_id", "odoo_model", "odoo_id", name="uq_tms_odoo_import_map_source"
        ),
    )
    op.create_index(
        "ix_tms_odoo_import_map_company_id", "tms_odoo_import_map", ["company_id"]
    )
    op.create_index("ix_tms_odoo_import_map_local_id", "tms_odoo_import_map", ["local_id"])
    op.create_index(
        "ix_tms_odoo_import_map_target", "tms_odoo_import_map", ["local_table", "local_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_tms_odoo_import_map_target", table_name="tms_odoo_import_map")
    op.drop_index("ix_tms_odoo_import_map_local_id", table_name="tms_odoo_import_map")
    op.drop_index("ix_tms_odoo_import_map_company_id", table_name="tms_odoo_import_map")
    op.drop_table("tms_odoo_import_map")
