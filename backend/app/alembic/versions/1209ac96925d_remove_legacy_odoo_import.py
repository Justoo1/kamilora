"""remove the legacy Odoo import and the Substance Tracker "Sync to v1.0"

The one-way importers from the legacy Odoo 14 system are gone, and so is the
temporary push back to its Pharmacy module. This drops what only they wrote:

* ``tms_odoo_import_map``, ``dvt_odoo_import_map``,
  ``facility_odoo_import_map`` and ``dm_odoo_import_map``: which local row
  each imported Odoo record became;
* ``st_odoo_sync``: which Odoo record a substance was pushed to;
* ``so_item_requests.odoo_po_name``: the Odoo purchase order an imported
  request sat on.

Data goes with them: none of it is read by anything left. The downgrade
recreates each in the shape the migrations that created it left it in,
empty, column and index names included (the earlier migrations' own
downgrades drop those indexes by name).

Revision ID: 1209ac96925d
Revises: f10434a28400
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "1209ac96925d"
down_revision: str | Sequence[str] | None = "f10434a28400"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)

#: The three import maps that share one shape, with the width of ``odoo_id``
#: and whether the timestamps are nullable, as their migrations made them.
_ID_MAPS = (
    ("tms_odoo_import_map", sa.String(32), False),
    ("facility_odoo_import_map", sa.String(64), True),
    ("dvt_odoo_import_map", sa.String(64), True),
)


def upgrade() -> None:
    op.drop_column("so_item_requests", "odoo_po_name")
    op.drop_table("st_odoo_sync")
    op.drop_table("dm_odoo_import_map")
    for table, _odoo_id_type, _nullable in _ID_MAPS:
        op.drop_table(table)


def downgrade() -> None:
    for table, odoo_id_type, timestamps_nullable in reversed(_ID_MAPS):
        op.create_table(
            table,
            sa.Column("id", UUID, primary_key=True),
            sa.Column(
                "company_id",
                UUID,
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("odoo_model", sa.String(64), nullable=False),
            sa.Column("odoo_id", odoo_id_type, nullable=False),
            sa.Column("local_table", sa.String(64), nullable=False),
            sa.Column("local_id", UUID, nullable=False),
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
                nullable=timestamps_nullable,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=timestamps_nullable,
            ),
            sa.UniqueConstraint(
                "company_id",
                "odoo_model",
                "odoo_id",
                name=f"uq_{table}_source",
            ),
        )
        # Test Management's map was the first and had no index on ``id``.
        if table != "tms_odoo_import_map":
            op.create_index(f"ix_{table}_id", table, ["id"])
        op.create_index(f"ix_{table}_company_id", table, ["company_id"])
        op.create_index(f"ix_{table}_local_id", table, ["local_id"])
        op.create_index(f"ix_{table}_target", table, ["local_table", "local_id"])

    op.create_table(
        "dm_odoo_import_map",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "company_id",
            UUID,
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.Integer(), nullable=False),
        sa.Column(
            "template_id",
            UUID,
            sa.ForeignKey("dm_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "company_id", "odoo_model", "odoo_id", name="uq_dm_odoo_import_map"
        ),
    )
    op.create_index("ix_dm_odoo_import_map_id", "dm_odoo_import_map", ["id"])

    op.create_table(
        "st_odoo_sync",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "company_id",
            UUID,
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "substance_id",
            UUID,
            sa.ForeignKey("st_substance.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.Integer(), nullable=False),
        sa.Column("usage_map", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "synced_by_user_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("substance_id", name="uq_st_odoo_sync_substance"),
    )
    op.create_index("ix_st_odoo_sync_id", "st_odoo_sync", ["id"])
    op.create_index("ix_st_odoo_sync_company_id", "st_odoo_sync", ["company_id"])

    op.add_column(
        "so_item_requests",
        sa.Column("odoo_po_name", sa.String(length=64), nullable=True),
    )
