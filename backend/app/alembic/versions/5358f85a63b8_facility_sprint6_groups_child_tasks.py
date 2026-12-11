"""facility_sprint6_groups_child_tasks

Revision ID: 5358f85a63b8
Revises: 52f83aa32de6
Create Date: 2026-09-02 18:42:39.159074

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5358f85a63b8'
down_revision: Union[str, Sequence[str], None] = '52f83aa32de6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('facility_child_tasks',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('schedule_detail_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Enum('general', 'blood_collection', name='facility_child_task_kind'), nullable=False),
    sa.Column('task_type_id', sa.UUID(), nullable=False),
    sa.Column('time_point_value', sa.Integer(), nullable=True),
    sa.Column('time_point_unit', sa.Enum('minutes', 'hours', name='facility_time_unit'), nullable=True),
    sa.Column('relative_to', sa.Enum('before_dose', 'after_dose', name='facility_relative_to'), nullable=True),
    sa.Column('calendar_event_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['calendar_event_id'], ['calendar_events.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['schedule_detail_id'], ['facility_schedule_details.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['task_type_id'], ['facility_task_types.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_child_tasks_company_detail', 'facility_child_tasks', ['company_id', 'schedule_detail_id'], unique=False)
    op.create_index(op.f('ix_facility_child_tasks_company_id'), 'facility_child_tasks', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_child_tasks_id'), 'facility_child_tasks', ['id'], unique=False)

    op.create_table('facility_schedule_groups',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('schedule_detail_id', sa.UUID(), nullable=False),
    sa.Column('group_label', sa.String(length=64), nullable=False),
    sa.Column('group_size', sa.Integer(), nullable=False),
    sa.Column('computed_start_offset_minutes', sa.Integer(), nullable=False),
    sa.Column('calendar_event_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['calendar_event_id'], ['calendar_events.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['schedule_detail_id'], ['facility_schedule_details.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_schedule_groups_company_detail', 'facility_schedule_groups', ['company_id', 'schedule_detail_id'], unique=False)
    op.create_index(op.f('ix_facility_schedule_groups_company_id'), 'facility_schedule_groups', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_schedule_groups_id'), 'facility_schedule_groups', ['id'], unique=False)

    op.create_table('facility_child_task_personnel_links',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('child_task_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['child_task_id'], ['facility_child_tasks.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('child_task_id', 'user_id', name='uq_facility_child_task_personnel')
    )
    op.create_index(op.f('ix_facility_child_task_personnel_links_company_id'), 'facility_child_task_personnel_links', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_child_task_personnel_links_id'), 'facility_child_task_personnel_links', ['id'], unique=False)

    op.add_column('facility_schedule_details', sa.Column('calendar_event_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'facility_schedule_details_calendar_event_id_fkey',
        'facility_schedule_details', 'calendar_events', ['calendar_event_id'], ['id'], ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('facility_schedule_details_calendar_event_id_fkey', 'facility_schedule_details', type_='foreignkey')
    op.drop_column('facility_schedule_details', 'calendar_event_id')

    op.drop_index(op.f('ix_facility_child_task_personnel_links_id'), table_name='facility_child_task_personnel_links')
    op.drop_index(op.f('ix_facility_child_task_personnel_links_company_id'), table_name='facility_child_task_personnel_links')
    op.drop_table('facility_child_task_personnel_links')

    op.drop_index(op.f('ix_facility_schedule_groups_id'), table_name='facility_schedule_groups')
    op.drop_index(op.f('ix_facility_schedule_groups_company_id'), table_name='facility_schedule_groups')
    op.drop_index('ix_facility_schedule_groups_company_detail', table_name='facility_schedule_groups')
    op.drop_table('facility_schedule_groups')

    op.drop_index(op.f('ix_facility_child_tasks_id'), table_name='facility_child_tasks')
    op.drop_index(op.f('ix_facility_child_tasks_company_id'), table_name='facility_child_tasks')
    op.drop_index('ix_facility_child_tasks_company_detail', table_name='facility_child_tasks')
    op.drop_table('facility_child_tasks')

    sa.Enum(name='facility_relative_to').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='facility_time_unit').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='facility_child_task_kind').drop(op.get_bind(), checkfirst=True)
