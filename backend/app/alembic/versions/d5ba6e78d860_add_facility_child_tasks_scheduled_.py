"""add facility_child_tasks scheduled start end

Revision ID: d5ba6e78d860
Revises: 5d0ecf13bb86
Create Date: 2026-09-10 18:44:07.941000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd5ba6e78d860'
down_revision: Union[str, Sequence[str], None] = '5d0ecf13bb86'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Nullable first, then backfilled from the linked calendar event, then
    # locked to NOT NULL — create_child_task has always unconditionally
    # created a calendar event, so every existing row has one to backfill
    # from.
    op.add_column('facility_child_tasks', sa.Column('scheduled_start', sa.DateTime(timezone=True), nullable=True))
    op.add_column('facility_child_tasks', sa.Column('scheduled_end', sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE facility_child_tasks ct
        SET scheduled_start = ce.start_at,
            scheduled_end = ce.end_at
        FROM calendar_events ce
        WHERE ct.calendar_event_id = ce.id
        """
    )
    op.alter_column('facility_child_tasks', 'scheduled_start', nullable=False)
    op.alter_column('facility_child_tasks', 'scheduled_end', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('facility_child_tasks', 'scheduled_end')
    op.drop_column('facility_child_tasks', 'scheduled_start')
