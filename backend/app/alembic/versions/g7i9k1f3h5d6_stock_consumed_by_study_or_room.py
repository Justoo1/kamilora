"""what stock was consumed for — a study or a facility room (NAP-213)

Revision ID: g7i9k1f3h5d6
Revises: f6h8j0e2g4c5
Create Date: 2026-09-25

Two nullable attributions on the movement, and the virtual location the goods
physically land on when they are issued.

The location ROW is not created here. PostgreSQL refuses to let a newly added
enum value be used in the transaction that added it, and alembic runs a
revision as a single transaction — so adding 'consumption' and then inserting a
stock_locations row with usage='consumption' fails on the insert. The row is
seeded by inventory/seed.py, which runs at startup after migrations, in its own
transaction, and is fetch-or-create. That also means existing tenants get it on
the next boot with no backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "g7i9k1f3h5d6"
down_revision: str | Sequence[str] | None = "f6h8j0e2g4c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE, not a new type. IF NOT EXISTS keeps the
    # revision re-runnable against a database that already has it.
    op.execute("ALTER TYPE stock_location_usage ADD VALUE IF NOT EXISTS 'consumption'")

    op.add_column(
        "stock_moves",
        sa.Column("study_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "stock_moves",
        sa.Column("room_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
    )

    # SET NULL: a movement is history and has to outlive the study or room it
    # was for. Matches st_substance_usage.study_id, the existing precedent for
    # pointing at a study from another module.
    op.create_foreign_key(
        "fk_stock_moves_study_id",
        "stock_moves",
        "sr_study",
        ["study_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_stock_moves_room_id",
        "stock_moves",
        "facility_rooms",
        ["room_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # The consumption report groups by one of these and filters on company;
    # settlement filters on both being NULL on every read.
    op.create_index("ix_stock_moves_study_id", "stock_moves", ["study_id"])
    op.create_index("ix_stock_moves_room_id", "stock_moves", ["room_id"])


def downgrade() -> None:
    op.drop_index("ix_stock_moves_room_id", table_name="stock_moves")
    op.drop_index("ix_stock_moves_study_id", table_name="stock_moves")
    op.drop_constraint("fk_stock_moves_room_id", "stock_moves", type_="foreignkey")
    op.drop_constraint("fk_stock_moves_study_id", "stock_moves", type_="foreignkey")
    op.drop_column("stock_moves", "room_id")
    op.drop_column("stock_moves", "study_id")
    # The enum value is deliberately left in place. PostgreSQL cannot drop a
    # value from an enum type, and any row still carrying it would be orphaned
    # by a type rebuild. It is inert without the columns above.
