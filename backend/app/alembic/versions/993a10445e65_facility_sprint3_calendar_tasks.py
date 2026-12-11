"""facility_sprint3_calendar_tasks

Revision ID: 993a10445e65
Revises: 8dcadb717fc1
Create Date: 2026-09-02 13:38:42.720865

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '993a10445e65'
down_revision: Union[str, Sequence[str], None] = '8dcadb717fc1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('facility_reservations', sa.Column('calendar_event_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'facility_reservations_calendar_event_id_fkey',
        'facility_reservations', 'calendar_events', ['calendar_event_id'], ['id'], ondelete='SET NULL',
    )

    op.create_table('facility_task_types',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('default_duration_minutes', sa.Integer(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_task_types_company_active', 'facility_task_types', ['company_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_facility_task_types_company_id'), 'facility_task_types', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_task_types_id'), 'facility_task_types', ['id'], unique=False)

    op.create_table('facility_tasks',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('reservation_id', sa.UUID(), nullable=False),
    sa.Column('task_type_id', sa.UUID(), nullable=False),
    sa.Column('room_id', sa.UUID(), nullable=False),
    sa.Column('scheduled_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('scheduled_end', sa.DateTime(timezone=True), nullable=False),
    sa.Column('calendar_event_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('scheduled_end >= scheduled_start', name='ck_facility_tasks_end_after_start'),
    sa.ForeignKeyConstraint(['calendar_event_id'], ['calendar_events.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['reservation_id'], ['facility_reservations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['room_id'], ['facility_rooms.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['task_type_id'], ['facility_task_types.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_facility_tasks_company_id'), 'facility_tasks', ['company_id'], unique=False)
    op.create_index('ix_facility_tasks_company_reservation', 'facility_tasks', ['company_id', 'reservation_id'], unique=False)
    op.create_index('ix_facility_tasks_company_room', 'facility_tasks', ['company_id', 'room_id'], unique=False)
    op.create_index(op.f('ix_facility_tasks_id'), 'facility_tasks', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_facility_tasks_id'), table_name='facility_tasks')
    op.drop_index('ix_facility_tasks_company_room', table_name='facility_tasks')
    op.drop_index('ix_facility_tasks_company_reservation', table_name='facility_tasks')
    op.drop_index(op.f('ix_facility_tasks_company_id'), table_name='facility_tasks')
    op.drop_table('facility_tasks')

    op.drop_index(op.f('ix_facility_task_types_id'), table_name='facility_task_types')
    op.drop_index(op.f('ix_facility_task_types_company_id'), table_name='facility_task_types')
    op.drop_index('ix_facility_task_types_company_active', table_name='facility_task_types')
    op.drop_table('facility_task_types')

    op.drop_constraint('facility_reservations_calendar_event_id_fkey', 'facility_reservations', type_='foreignkey')
    op.drop_column('facility_reservations', 'calendar_event_id')
