"""facility — the Odoo import's ID map

Revision ID: a7c3e9f1b2d4
Revises: f2b6c8d0e1a3
Create Date: 2026-11-17 15:00:00.000000

One row per imported Odoo record saying which Kamilora row it became, so the
import of the three Odoo facility addons can be rerun until cutover and
update rather than duplicate. Same shape as `tms_odoo_import_map`, with a
wider odoo_id: an Odoo schedule detail that becomes several Kamilora schedule
details is keyed "<detail id>:<child task id>". Written only by
Facility's Odoo importer (since removed).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c3e9f1b2d4"
down_revision: str | Sequence[str] | None = "f2b6c8d0e1a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "facility_odoo_import_map",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.String(64), nullable=False),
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
            "company_id",
            "odoo_model",
            "odoo_id",
            name="uq_facility_odoo_import_map_source",
        ),
    )
    op.create_index(
        "ix_facility_odoo_import_map_id", "facility_odoo_import_map", ["id"]
    )
    op.create_index(
        "ix_facility_odoo_import_map_company_id",
        "facility_odoo_import_map",
        ["company_id"],
    )
    op.create_index(
        "ix_facility_odoo_import_map_local_id", "facility_odoo_import_map", ["local_id"]
    )
    op.create_index(
        "ix_facility_odoo_import_map_target",
        "facility_odoo_import_map",
        ["local_table", "local_id"],
    )


def downgrade() -> None:
    for name in (
        "ix_facility_odoo_import_map_target",
        "ix_facility_odoo_import_map_local_id",
        "ix_facility_odoo_import_map_company_id",
        "ix_facility_odoo_import_map_id",
    ):
        op.drop_index(name, table_name="facility_odoo_import_map")
    op.drop_table("facility_odoo_import_map")
