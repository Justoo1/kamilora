"""facility_sprint9_floor_layout

ERP-529 — structured floor-plan layout:
  * facility_rooms gains layout_top/left/width/height (Numeric, nullable)
  * new facility_room_connections join table, unique on the (normalized)
    unordered room pair

Appended as a new revision rather than edited into the already-applied
facility Sprint 1-8 migrations: the dev database is stamped at a1c7d9e42f60,
so an in-place edit would leave every existing environment silently missing
these columns.

Revision ID: c4d8e1f60a92
Revises: a1c7d9e42f60
Create Date: 2026-09-04

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4d8e1f60a92"
down_revision: Union[str, Sequence[str], None] = "a1c7d9e42f60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_LAYOUT_COLUMNS = ("layout_top", "layout_left", "layout_width", "layout_height")


def upgrade() -> None:
    """Upgrade schema."""
    for column_name in _LAYOUT_COLUMNS:
        op.add_column(
            "facility_rooms", sa.Column(column_name, sa.Numeric(10, 2), nullable=True)
        )

    # Per CLAUDE.md: create the PostgreSQL ENUM type explicitly (checkfirst so a
    # re-run is safe), then reference it with create_type=False so create_table
    # does not try to emit CREATE TYPE a second time.
    sa.Enum("door", "hallway", "adjacent", name="facility_connection_type").create(
        op.get_bind(), checkfirst=True
    )
    connection_type = postgresql.ENUM(
        "door",
        "hallway",
        "adjacent",
        name="facility_connection_type",
        create_type=False,
    )

    op.create_table(
        "facility_room_connections",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("room_a_id", sa.UUID(), nullable=False),
        sa.Column("room_b_id", sa.UUID(), nullable=False),
        sa.Column("connection_type", connection_type, nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["room_a_id"], ["facility_rooms.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["room_b_id"], ["facility_rooms.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "room_a_id <> room_b_id",
            name="ck_facility_room_connections_distinct_rooms",
        ),
        sa.PrimaryKeyConstraint("id"),
        # Unordered-pair uniqueness relies on the service layer always storing
        # the lexicographically smaller UUID as room_a_id — see
        # facility/models.py::RoomConnection and services.create_room_connection.
        sa.UniqueConstraint(
            "room_a_id", "room_b_id", name="uq_facility_room_connection_pair"
        ),
    )
    op.create_index(
        op.f("ix_facility_room_connections_company_id"),
        "facility_room_connections",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_facility_room_connections_id"),
        "facility_room_connections",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_facility_room_connections_company_room_a",
        "facility_room_connections",
        ["company_id", "room_a_id"],
        unique=False,
    )
    op.create_index(
        "ix_facility_room_connections_company_room_b",
        "facility_room_connections",
        ["company_id", "room_b_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_facility_room_connections_company_room_b",
        table_name="facility_room_connections",
    )
    op.drop_index(
        "ix_facility_room_connections_company_room_a",
        table_name="facility_room_connections",
    )
    op.drop_index(
        op.f("ix_facility_room_connections_id"),
        table_name="facility_room_connections",
    )
    op.drop_index(
        op.f("ix_facility_room_connections_company_id"),
        table_name="facility_room_connections",
    )
    op.drop_table("facility_room_connections")
    sa.Enum(name="facility_connection_type").drop(op.get_bind(), checkfirst=True)

    for column_name in reversed(_LAYOUT_COLUMNS):
        op.drop_column("facility_rooms", column_name)
