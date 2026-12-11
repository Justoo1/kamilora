"""facility study planner phase 6: general facility work

Revision ID: d8e3f5a1b692
Revises: c7d2e4f9a581
Create Date: 2026-11-29 15:00:00.000000

docs/FACILITY_STUDY_PLANNER_DESIGN.md, phase 6. Hand-written. The audit log is
append-only: a trigger refuses UPDATE, DELETE and TRUNCATE.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d8e3f5a1b692"
down_revision: str | Sequence[str] | None = "c7d2e4f9a581"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The same SQL as planner/models.py (which builds it for create_all).
WORK_AUDIT_FUNCTION = """
CREATE OR REPLACE FUNCTION facility_work_audit_log_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING
        MESSAGE = 'facility_work_audit_log is append-only: ' || TG_OP || ' was refused',
        ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
"""
WORK_AUDIT_ROW_TRIGGER = """
CREATE TRIGGER facility_work_audit_log_no_update_delete
BEFORE UPDATE OR DELETE ON facility_work_audit_log
FOR EACH ROW EXECUTE FUNCTION facility_work_audit_log_immutable();
"""
WORK_AUDIT_TRUNCATE_TRIGGER = """
CREATE TRIGGER facility_work_audit_log_no_truncate
BEFORE TRUNCATE ON facility_work_audit_log
FOR EACH STATEMENT EXECUTE FUNCTION facility_work_audit_log_immutable();
"""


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


def _indexes(table: str, cols: tuple[str, ...]) -> None:
    for col in cols:
        op.create_index(op.f(f"ix_{table}_{col}"), table, [col])


def upgrade() -> None:
    op.create_table(
        "facility_work_tasks",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("room_id", sa.UUID(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("weekdays", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("people_needed", sa.Integer(), nullable=False),
        sa.Column("blocks_room", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["room_id"], ["facility_rooms.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    _indexes("facility_work_tasks", ("company_id", "id", "room_id"))

    op.create_table(
        "facility_work_assignments",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("assigned_by_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["task_id"], ["facility_work_tasks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "day", "user_id", name="uq_facility_work_assignment"
        ),
    )
    _indexes(
        "facility_work_assignments", ("company_id", "day", "id", "task_id", "user_id")
    )

    op.create_table(
        "facility_work_calendar_links",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("event_id", sa.UUID(), nullable=True),
        sa.Column(
            "attendee_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("cancelled", sa.Boolean(), server_default="false", nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["task_id"], ["facility_work_tasks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["calendar_events.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "day", name="uq_facility_work_calendar_link"),
    )
    _indexes("facility_work_calendar_links", ("company_id", "id", "task_id"))

    op.create_table(
        "facility_work_audit_log",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("user_name", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    _indexes("facility_work_audit_log", ("company_id", "id", "occurred_at", "task_id"))
    for ddl in (
        WORK_AUDIT_FUNCTION,
        WORK_AUDIT_ROW_TRIGGER,
        WORK_AUDIT_TRUNCATE_TRIGGER,
    ):
        op.execute(ddl)


def downgrade() -> None:
    op.execute("DROP TABLE facility_work_audit_log")
    op.execute("DROP FUNCTION IF EXISTS facility_work_audit_log_immutable()")
    op.drop_table("facility_work_calendar_links")
    op.drop_table("facility_work_assignments")
    op.drop_table("facility_work_tasks")
