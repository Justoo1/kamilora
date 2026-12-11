"""facility study planner phase 3: room rules, planner settings, pins, staffing

Revision ID: 9c4d2e7f3b18
Revises: 7b2e9c4d1a35
Create Date: 2026-11-28 18:00:00.000000

docs/FACILITY_STUDY_PLANNER_DESIGN.md, phase 3. Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c4d2e7f3b18"
down_revision: str | Sequence[str] | None = "7b2e9c4d1a35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base_columns() -> list[sa.Column]:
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
        "facility_room_type_task_types",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("room_type_id", sa.UUID(), nullable=False),
        sa.Column("task_type_id", sa.UUID(), nullable=False),
        *_base_columns(),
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
    op.create_index(
        op.f("ix_facility_room_type_task_types_company_id"),
        "facility_room_type_task_types",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_facility_room_type_task_types_id"),
        "facility_room_type_task_types",
        ["id"],
    )

    op.create_table(
        "facility_planner_settings",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id"),
    )
    op.create_index(
        op.f("ix_facility_planner_settings_id"), "facility_planner_settings", ["id"]
    )

    op.create_table(
        "facility_plan_pins",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("reservation_id", sa.UUID(), nullable=False),
        sa.Column("pins", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["facility_reservations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reservation_id"),
    )
    op.create_index(
        op.f("ix_facility_plan_pins_company_id"), "facility_plan_pins", ["company_id"]
    )
    op.create_index(op.f("ix_facility_plan_pins_id"), "facility_plan_pins", ["id"])

    op.add_column(
        "facility_work_kinds",
        sa.Column("no_training", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "facility_work_kinds",
        sa.Column("any_species", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "facility_study_plans",
        sa.Column("staffing", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("facility_study_plans", "staffing")
    op.drop_column("facility_work_kinds", "any_species")
    op.drop_column("facility_work_kinds", "no_training")
    op.drop_table("facility_plan_pins")
    op.drop_table("facility_planner_settings")
    op.drop_table("facility_room_type_task_types")
