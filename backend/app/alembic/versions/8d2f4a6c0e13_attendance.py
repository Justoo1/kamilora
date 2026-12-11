"""attendance: class registers and their lines

Kamilora Phase 3: every ``att_*`` table of ``api/v1/attendance/models.py``.
New tables and one enum; nothing existing changes.

Revision ID: 8d2f4a6c0e13
Revises: 3b7e5c9d1a20
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8d2f4a6c0e13"
down_revision: str | Sequence[str] | None = "3b7e5c9d1a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)

STATUSES = ("present", "absent", "late", "excused")


def _base() -> list[sa.Column]:
    """``BaseModel``'s columns: id, timestamps, company_id."""
    return [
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
    ]


def _base_indexes(table: str) -> None:
    op.create_index(f"ix_{table}_id", table, ["id"])
    op.create_index(f"ix_{table}_company_id", table, ["company_id"])


def upgrade() -> None:
    postgresql.ENUM(*STATUSES, name="att_status").create(op.get_bind(), checkfirst=True)

    op.create_table(
        "att_registers",
        *_base(),
        sa.Column(
            "class_id",
            UUID,
            sa.ForeignKey("sch_classes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column(
            "term_id",
            UUID,
            sa.ForeignKey("sch_terms.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "taken_by_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.UniqueConstraint("class_id", "date", name="uq_att_registers_class_date"),
    )
    _base_indexes("att_registers")
    op.create_index("ix_att_registers_class_id", "att_registers", ["class_id"])
    op.create_index("ix_att_registers_term_id", "att_registers", ["term_id"])
    op.create_index("ix_att_registers_taken_by_id", "att_registers", ["taken_by_id"])

    op.create_table(
        "att_lines",
        *_base(),
        sa.Column(
            "register_id",
            UUID,
            sa.ForeignKey("att_registers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            UUID,
            sa.ForeignKey("sch_students.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(*STATUSES, name="att_status", create_type=False),
            nullable=False,
        ),
        sa.Column("minutes_late", sa.SmallInteger(), nullable=True),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.UniqueConstraint(
            "register_id", "student_id", name="uq_att_lines_register_student"
        ),
        sa.CheckConstraint(
            "minutes_late IS NULL OR (minutes_late >= 0 AND minutes_late <= 600)",
            name="ck_att_lines_minutes_late",
        ),
        sa.CheckConstraint(
            "minutes_late IS NULL OR status = 'late'",
            name="ck_att_lines_minutes_late_status",
        ),
    )
    _base_indexes("att_lines")
    op.create_index("ix_att_lines_register_id", "att_lines", ["register_id"])
    op.create_index("ix_att_lines_student_id", "att_lines", ["student_id"])


def downgrade() -> None:
    op.drop_table("att_lines")
    op.drop_table("att_registers")
    postgresql.ENUM(name="att_status").drop(op.get_bind(), checkfirst=True)
