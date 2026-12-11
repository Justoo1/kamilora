"""supply ordering — the Odoo import's ID map

Revision ID: 9c5d1e2f3a67
Revises: 8b4c0d1e2f56
Create Date: 2026-10-07

Step 6 of the supply_ordering rebuild. One row per imported Odoo record
saying which Kamilora row it became, so the import from the live database can be
rerun until cutover and update rather than duplicate. Same shape as
`tms_odoo_import_map`. Written only by Supply Ordering's Odoo importer (since removed).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "9c5d1e2f3a67"
down_revision: str | Sequence[str] | None = "8b4c0d1e2f56"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "so_odoo_import_map",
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
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.UniqueConstraint(
            "company_id", "odoo_model", "odoo_id", name="uq_so_odoo_import_map_source"
        ),
    )
    op.create_index("ix_so_odoo_import_map_id", "so_odoo_import_map", ["id"])
    op.create_index(
        "ix_so_odoo_import_map_company_id", "so_odoo_import_map", ["company_id"]
    )
    op.create_index("ix_so_odoo_import_map_local_id", "so_odoo_import_map", ["local_id"])
    op.create_index(
        "ix_so_odoo_import_map_target", "so_odoo_import_map", ["local_table", "local_id"]
    )


def downgrade() -> None:
    for name in (
        "ix_so_odoo_import_map_target",
        "ix_so_odoo_import_map_local_id",
        "ix_so_odoo_import_map_company_id",
        "ix_so_odoo_import_map_id",
    ):
        op.drop_index(name, table_name="so_odoo_import_map")
    op.drop_table("so_odoo_import_map")
