"""facility study planner: Room Rules per room, no rule = any work

Revision ID: f4a8c2e6b913
Revises: e3b7c9d1f5a2
Create Date: 2026-12-01 12:00:00.000000

A rule now names a room, not a room type, and a room with no rules may be used
for any work. Each room-type rule is copied onto every room of that type, so
rooms keep what they allowed. Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f4a8c2e6b913"
down_revision: str | Sequence[str] | None = "e3b7c9d1f5a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "facility_room_task_types",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("room_id", sa.UUID(), nullable=False),
        sa.Column("task_type_id", sa.UUID(), nullable=False),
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
        sa.ForeignKeyConstraint(["room_id"], ["facility_rooms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["task_type_id"], ["facility_task_types.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "room_id", "task_type_id", name="uq_facility_room_task_type"
        ),
    )
    for col in ("company_id", "id", "room_id"):
        op.create_index(
            op.f(f"ix_facility_room_task_types_{col}"),
            "facility_room_task_types",
            [col],
        )
    op.execute(
        """
        INSERT INTO facility_room_task_types (id, company_id, room_id, task_type_id)
        SELECT gen_random_uuid(), r.company_id, r.id, t.task_type_id
        FROM facility_room_type_task_types t
        JOIN facility_rooms r ON r.room_type_id = t.room_type_id AND r.company_id = t.company_id
        ON CONFLICT DO NOTHING
        """
    )
    op.drop_table("facility_room_type_task_types")


def downgrade() -> None:
    op.create_table(
        "facility_room_type_task_types",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("room_type_id", sa.UUID(), nullable=False),
        sa.Column("task_type_id", sa.UUID(), nullable=False),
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
            ["room_type_id"], ["facility_room_types.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_type_id"], ["facility_task_types.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "room_type_id", "task_type_id", name="uq_facility_room_type_task_type"
        ),
    )
    for col in ("company_id", "id"):
        op.create_index(
            op.f(f"ix_facility_room_type_task_types_{col}"),
            "facility_room_type_task_types",
            [col],
        )
    # Back to the room's type: a type allows what any of its rooms allowed.
    op.execute(
        """
        INSERT INTO facility_room_type_task_types (id, company_id, room_type_id, task_type_id)
        SELECT gen_random_uuid(), x.company_id, x.room_type_id, x.task_type_id
        FROM (SELECT DISTINCT t.company_id, r.room_type_id, t.task_type_id
              FROM facility_room_task_types t JOIN facility_rooms r ON r.id = t.room_id
              WHERE r.room_type_id IS NOT NULL) x
        """
    )
    op.drop_table("facility_room_task_types")
