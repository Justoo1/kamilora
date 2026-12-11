"""facility_sprint8_task_completion

Adds the mark-complete columns ERP-527's "today's tasks" dashboard writes, to
both occurrence shapes: facility_tasks and facility_child_tasks.

Written as its own revision rather than edited into the (still uncommitted)
Sprint 4/6 migrations the way the ERP-534 prerequisite fix was: the dev
database is already stamped at 5358f85a63b8, so an in-place edit would leave
every existing environment silently missing these columns.

Revision ID: 7b2f9c4d1a83
Revises: 5358f85a63b8
Create Date: 2026-09-03

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7b2f9c4d1a83"
down_revision: Union[str, Sequence[str], None] = "5358f85a63b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLES = ("facility_tasks", "facility_child_tasks")


def upgrade() -> None:
    """Upgrade schema."""
    for table in _TABLES:
        # server_default is required (not just the model-side default): these
        # are NOT NULL columns added to tables that already hold rows.
        op.add_column(
            table,
            sa.Column(
                "is_completed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )
        op.add_column(
            table,
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(table, sa.Column("completed_by_id", sa.UUID(), nullable=True))
        op.create_foreign_key(
            f"{table}_completed_by_id_fkey",
            table,
            "users",
            ["completed_by_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in _TABLES:
        op.drop_constraint(f"{table}_completed_by_id_fkey", table, type_="foreignkey")
        op.drop_column(table, "completed_by_id")
        op.drop_column(table, "completed_at")
        op.drop_column(table, "is_completed")
