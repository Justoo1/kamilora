"""facility study planner phase 2: kinds of work, holidays, plans, plan links

Revision ID: 7b2e9c4d1a35
Revises: 4d77fd817d0b
Create Date: 2026-11-28 10:00:00.000000

docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 4. Hand-written. The columns on
facility_schedule_details and facility_tasks are nullable: hand-made and
imported records are untouched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7b2e9c4d1a35"
down_revision: str | Sequence[str] | None = "4d77fd817d0b"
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
        "facility_work_kinds",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("skill", sa.String(length=64), nullable=False),
        sa.Column("task_type_id", sa.UUID(), nullable=True),
        sa.Column("default_room_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["task_type_id"], ["facility_task_types.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["default_room_id"], ["facility_rooms.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "skill", name="uq_facility_work_kind_skill"),
    )
    op.create_index(
        op.f("ix_facility_work_kinds_company_id"), "facility_work_kinds", ["company_id"]
    )
    op.create_index(op.f("ix_facility_work_kinds_id"), "facility_work_kinds", ["id"])

    op.create_table(
        "facility_holidays",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "day", name="uq_facility_holiday_day"),
    )
    op.create_index(
        op.f("ix_facility_holidays_company_id"), "facility_holidays", ["company_id"]
    )
    op.create_index(op.f("ix_facility_holidays_id"), "facility_holidays", ["id"])

    op.create_table(
        "facility_study_plans",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("reservation_id", sa.UUID(), nullable=False),
        sa.Column("analysis_id", sa.UUID(), nullable=False),
        sa.Column("analysis_version", sa.Integer(), nullable=False),
        sa.Column(
            "first_dose", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tasks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "necropsy_exception", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["facility_reservations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["analysis_id"], ["facility_design_analyses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_facility_study_plans_company_id"),
        "facility_study_plans",
        ["company_id"],
    )
    op.create_index(op.f("ix_facility_study_plans_id"), "facility_study_plans", ["id"])
    op.create_index(
        op.f("ix_facility_study_plans_reservation_id"),
        "facility_study_plans",
        ["reservation_id"],
    )

    for table in ("facility_schedule_details", "facility_tasks"):
        op.add_column(table, sa.Column("plan_id", sa.UUID(), nullable=True))
        op.add_column(
            table, sa.Column("plan_key", sa.String(length=200), nullable=True)
        )
        op.create_foreign_key(
            f"{table}_plan_id_fkey",
            table,
            "facility_study_plans",
            ["plan_id"],
            ["id"],
            ondelete="SET NULL",
        )
        # Re-applying a plan looks its records up by reservation and key.
        op.create_index(
            f"ix_{table}_reservation_plan_key",
            table,
            ["reservation_id", "plan_key"],
            postgresql_where=sa.text("plan_key IS NOT NULL"),
        )
    op.add_column(
        "facility_schedule_details", sa.Column("room_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "facility_schedule_details",
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "facility_schedule_details_room_id_fkey",
        "facility_schedule_details",
        "facility_rooms",
        ["room_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "facility_schedule_details_room_id_fkey",
        "facility_schedule_details",
        type_="foreignkey",
    )
    op.drop_column("facility_schedule_details", "duration_minutes")
    op.drop_column("facility_schedule_details", "room_id")
    for table in ("facility_tasks", "facility_schedule_details"):
        op.drop_index(f"ix_{table}_reservation_plan_key", table_name=table)
        op.drop_constraint(f"{table}_plan_id_fkey", table, type_="foreignkey")
        op.drop_column(table, "plan_key")
        op.drop_column(table, "plan_id")
    op.drop_table("facility_study_plans")
    op.drop_table("facility_holidays")
    op.drop_table("facility_work_kinds")
