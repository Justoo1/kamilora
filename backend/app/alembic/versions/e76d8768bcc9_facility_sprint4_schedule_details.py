"""facility_sprint4_schedule_details

Revision ID: e76d8768bcc9
Revises: 9185756bd022
Create Date: 2026-09-02 15:23:04.568609

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e76d8768bcc9'
down_revision: Union[str, Sequence[str], None] = '9185756bd022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('facility_configs',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('max_daily_hours', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('max_weekly_hours', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', name='uq_facility_configs_company')
    )
    op.create_index(op.f('ix_facility_configs_id'), 'facility_configs', ['id'], unique=False)

    op.create_table('facility_schedule_details',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('reservation_id', sa.UUID(), nullable=False),
    sa.Column('task_type_id', sa.UUID(), nullable=False),
    sa.Column('no_of_test_systems', sa.Integer(), nullable=False),
    sa.Column('dosing_interval_minutes', sa.Integer(), nullable=True),
    sa.Column('schedule_pattern', sa.Enum('single', 'every_day', 'weekdays_only', 'custom', name='facility_schedule_pattern'), nullable=False),
    sa.Column('selected_dates', sa.JSON(), nullable=True),
    sa.Column('start_time', sa.Time(), nullable=False),
    sa.Column('allow_overtime', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['reservation_id'], ['facility_reservations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['task_type_id'], ['facility_task_types.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_facility_schedule_details_company_id'), 'facility_schedule_details', ['company_id'], unique=False)
    op.create_index('ix_facility_schedule_details_company_reservation', 'facility_schedule_details', ['company_id', 'reservation_id'], unique=False)
    op.create_index(op.f('ix_facility_schedule_details_id'), 'facility_schedule_details', ['id'], unique=False)

    # The occurrence link runs FacilityTask -> FacilityScheduleDetail, not the
    # reverse: a schedule detail's recurrence generates *many* FacilityTask
    # rows (one per occurrence), so the FK has to live on the many side.
    # Added here rather than in the Sprint 3 facility_tasks create-table
    # because facility_schedule_details does not exist until this revision.
    op.add_column('facility_tasks', sa.Column('schedule_detail_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'facility_tasks_schedule_detail_id_fkey',
        'facility_tasks', 'facility_schedule_details', ['schedule_detail_id'], ['id'], ondelete='SET NULL',
    )
    op.create_index('ix_facility_tasks_company_schedule_detail', 'facility_tasks', ['company_id', 'schedule_detail_id'], unique=False)

    op.create_table('facility_schedule_personnel_links',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('schedule_detail_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('is_primary', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['schedule_detail_id'], ['facility_schedule_details.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('schedule_detail_id', 'user_id', name='uq_facility_schedule_personnel')
    )
    op.create_index(op.f('ix_facility_schedule_personnel_links_company_id'), 'facility_schedule_personnel_links', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_schedule_personnel_links_id'), 'facility_schedule_personnel_links', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_facility_schedule_personnel_links_id'), table_name='facility_schedule_personnel_links')
    op.drop_index(op.f('ix_facility_schedule_personnel_links_company_id'), table_name='facility_schedule_personnel_links')
    op.drop_table('facility_schedule_personnel_links')

    op.drop_index('ix_facility_tasks_company_schedule_detail', table_name='facility_tasks')
    op.drop_constraint('facility_tasks_schedule_detail_id_fkey', 'facility_tasks', type_='foreignkey')
    op.drop_column('facility_tasks', 'schedule_detail_id')

    op.drop_index(op.f('ix_facility_schedule_details_id'), table_name='facility_schedule_details')
    op.drop_index('ix_facility_schedule_details_company_reservation', table_name='facility_schedule_details')
    op.drop_index(op.f('ix_facility_schedule_details_company_id'), table_name='facility_schedule_details')
    op.drop_table('facility_schedule_details')

    op.drop_index(op.f('ix_facility_configs_id'), table_name='facility_configs')
    op.drop_table('facility_configs')

    sa.Enum(name='facility_schedule_pattern').drop(op.get_bind(), checkfirst=True)
