"""facility_sprint5_schedule_alerts

Revision ID: 52f83aa32de6
Revises: e76d8768bcc9
Create Date: 2026-09-02 16:35:55.633963

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '52f83aa32de6'
down_revision: Union[str, Sequence[str], None] = 'e76d8768bcc9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('facility_employee_schedule_alerts',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('employee_user_id', sa.UUID(), nullable=False),
    sa.Column('manager_user_id', sa.UUID(), nullable=True),
    sa.Column('calendar_event_id', sa.UUID(), nullable=True),
    sa.Column('alert_type', sa.Enum('daily_exceeded', 'weekly_exceeded', name='facility_alert_type'), nullable=False),
    sa.Column('scheduled_hours', sa.Numeric(precision=6, scale=2), nullable=False),
    sa.Column('max_hours', sa.Numeric(precision=6, scale=2), nullable=False),
    sa.Column('week_start_date', sa.Date(), nullable=False),
    sa.Column('state', sa.Enum('new', 'notified', 'acknowledged', 'resolved', name='facility_alert_state'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['calendar_event_id'], ['calendar_events.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['employee_user_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['manager_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_alerts_company_employee_state', 'facility_employee_schedule_alerts', ['company_id', 'employee_user_id', 'state'], unique=False)
    op.create_index('ix_facility_alerts_company_manager_state', 'facility_employee_schedule_alerts', ['company_id', 'manager_user_id', 'state'], unique=False)
    op.create_index(op.f('ix_facility_employee_schedule_alerts_company_id'), 'facility_employee_schedule_alerts', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_employee_schedule_alerts_id'), 'facility_employee_schedule_alerts', ['id'], unique=False)

    op.add_column('facility_reservations', sa.Column('reminder_sent_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('facility_reservations', 'reminder_sent_at')

    op.drop_index(op.f('ix_facility_employee_schedule_alerts_id'), table_name='facility_employee_schedule_alerts')
    op.drop_index(op.f('ix_facility_employee_schedule_alerts_company_id'), table_name='facility_employee_schedule_alerts')
    op.drop_index('ix_facility_alerts_company_manager_state', table_name='facility_employee_schedule_alerts')
    op.drop_index('ix_facility_alerts_company_employee_state', table_name='facility_employee_schedule_alerts')
    op.drop_table('facility_employee_schedule_alerts')

    sa.Enum(name='facility_alert_state').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='facility_alert_type').drop(op.get_bind(), checkfirst=True)
