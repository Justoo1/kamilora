"""drop facility_schedule_groups calendar_event_id

Revision ID: 5d0ecf13bb86
Revises: 9b8468f59ffa
Create Date: 2026-09-10 15:35:20.343956

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5d0ecf13bb86'
down_revision: Union[str, Sequence[str], None] = '9b8468f59ffa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f('facility_schedule_groups_calendar_event_id_fkey'), 'facility_schedule_groups', type_='foreignkey')
    op.drop_column('facility_schedule_groups', 'calendar_event_id')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('facility_schedule_groups', sa.Column('calendar_event_id', sa.UUID(), autoincrement=False, nullable=True))
    op.create_foreign_key(op.f('facility_schedule_groups_calendar_event_id_fkey'), 'facility_schedule_groups', 'calendar_events', ['calendar_event_id'], ['id'], ondelete='SET NULL')
