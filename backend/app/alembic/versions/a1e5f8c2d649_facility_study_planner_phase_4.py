"""facility study planner phase 4: task progress, check-ins, responses

Revision ID: a1e5f8c2d649
Revises: 9c4d2e7f3b18
Create Date: 2026-11-28 21:00:00.000000

docs/FACILITY_STUDY_PLANNER_DESIGN.md, phase 4. Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1e5f8c2d649"
down_revision: str | Sequence[str] | None = "9c4d2e7f3b18"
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
    op.add_column("facility_tasks", sa.Column("plan_kind", sa.String(length=16), nullable=True))
    op.add_column("facility_tasks", sa.Column("progress", sa.String(length=16), nullable=True))
    op.add_column(
        "facility_tasks", sa.Column("progress_reason", sa.String(length=40), nullable=True)
    )
    op.add_column(
        "facility_tasks", sa.Column("progress_note", sa.String(length=1000), nullable=True)
    )
    op.add_column(
        "facility_tasks",
        sa.Column("progress_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("facility_tasks", sa.Column("progress_by_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "facility_tasks_progress_by_id_fkey",
        "facility_tasks",
        "users",
        ["progress_by_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "facility_task_checkins",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("assigned", sa.Boolean(), nullable=False),
        sa.Column("recorded_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["facility_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("company_id", "id", "task_id"):
        op.create_index(
            op.f(f"ix_facility_task_checkins_{col}"), "facility_task_checkins", [col]
        )

    op.create_table(
        "facility_task_responses",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["facility_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("company_id", "id", "task_id"):
        op.create_index(
            op.f(f"ix_facility_task_responses_{col}"), "facility_task_responses", [col]
        )


def downgrade() -> None:
    op.drop_table("facility_task_responses")
    op.drop_table("facility_task_checkins")
    op.drop_constraint(
        "facility_tasks_progress_by_id_fkey", "facility_tasks", type_="foreignkey"
    )
    for col in (
        "progress_by_id",
        "progress_at",
        "progress_note",
        "progress_reason",
        "progress",
        "plan_kind",
    ):
        op.drop_column("facility_tasks", col)
