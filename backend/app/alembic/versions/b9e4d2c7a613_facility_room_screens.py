"""facility: room screens (enrolled tablets), room PINs and PIN attempts

Revision ID: b9e4d2c7a613
Revises: a7c3e9f1d248
Create Date: 2026-12-02 12:00:00.000000

Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9e4d2c7a613"
down_revision: str | Sequence[str] | None = "a7c3e9f1d248"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list[sa.Column]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "facility_room_screens",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("room_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("code_hash", sa.String(length=64), nullable=True),
        sa.Column("code_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["room_id"], ["facility_rooms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    for col in ("code_hash", "company_id", "id", "room_id"):
        op.create_index(
            op.f(f"ix_facility_room_screens_{col}"), "facility_room_screens", [col]
        )

    op.create_table(
        "facility_room_pins",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("pin_hash", sa.String(length=255), nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    for col in ("company_id", "id"):
        op.create_index(
            op.f(f"ix_facility_room_pins_{col}"), "facility_room_pins", [col]
        )

    op.create_table(
        "facility_room_pin_attempts",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("room_screen_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["room_screen_id"], ["facility_room_screens.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("company_id", "id", "room_screen_id", "user_id"):
        op.create_index(
            op.f(f"ix_facility_room_pin_attempts_{col}"),
            "facility_room_pin_attempts",
            [col],
        )

    op.add_column(
        "facility_task_checkins", sa.Column("room_screen_id", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        "fk_facility_task_checkins_room_screen",
        "facility_task_checkins",
        "facility_room_screens",
        ["room_screen_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_facility_task_checkins_room_screen",
        "facility_task_checkins",
        type_="foreignkey",
    )
    op.drop_column("facility_task_checkins", "room_screen_id")
    op.drop_table("facility_room_pin_attempts")
    op.drop_table("facility_room_pins")
    op.drop_table("facility_room_screens")
