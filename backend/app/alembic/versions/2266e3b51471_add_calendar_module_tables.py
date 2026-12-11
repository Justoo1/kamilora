"""add calendar module tables

Revision ID: 2266e3b51471
Revises: e9f0a1b2c3d4
Create Date: 2026-07-13 15:14:28.356730

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2266e3b51471'
down_revision: Union[str, Sequence[str], None] = 'e9f0a1b2c3d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # calendar_events <-> calendar_recurrences have mutually-dependent FKs
    # (event.recurrence_id -> recurrence.id, recurrence.base_event_id ->
    # event.id). Create calendar_recurrences first with base_event_id as a
    # plain column, then calendar_events, then add the base_event_id FK
    # afterwards so both tables exist when each constraint is created.
    op.create_table('calendar_recurrences',
    sa.Column('base_event_id', sa.UUID(), nullable=True),
    sa.Column('freq', sa.Enum('daily', 'weekly', 'monthly', 'yearly', name='calendar_recurrence_freq'), nullable=False),
    sa.Column('interval', sa.Integer(), nullable=False),
    sa.Column('weekdays', sa.String(length=20), nullable=True),
    sa.Column('count', sa.Integer(), nullable=True),
    sa.Column('until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_calendar_recurrences_company_id'), 'calendar_recurrences', ['company_id'], unique=False)
    op.create_index(op.f('ix_calendar_recurrences_id'), 'calendar_recurrences', ['id'], unique=False)

    op.create_table('calendar_events',
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('location', sa.String(length=255), nullable=True),
    sa.Column('start_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('end_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('all_day', sa.Boolean(), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('privacy', sa.Enum('public', 'private', 'confidential', name='calendar_privacy'), nullable=False),
    sa.Column('show_as', sa.Enum('busy', 'free', name='calendar_show_as'), nullable=False),
    sa.Column('color', sa.String(length=20), nullable=True),
    sa.Column('allow_overtime', sa.Boolean(), nullable=False),
    sa.Column('owner_id', sa.UUID(), nullable=True),
    sa.Column('is_cancelled', sa.Boolean(), nullable=False),
    sa.Column('recurrence_id', sa.UUID(), nullable=True),
    sa.Column('recurrence_seq', sa.Integer(), nullable=True),
    sa.Column('is_recurrence_base', sa.Boolean(), nullable=False),
    sa.Column('is_exception', sa.Boolean(), nullable=False),
    sa.Column('res_model', sa.String(length=64), nullable=True),
    sa.Column('res_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['recurrence_id'], ['calendar_recurrences.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_calendar_events_company_id'), 'calendar_events', ['company_id'], unique=False)
    op.create_index('ix_calendar_events_company_range', 'calendar_events', ['company_id', 'start_at', 'end_at'], unique=False)
    op.create_index(op.f('ix_calendar_events_id'), 'calendar_events', ['id'], unique=False)
    op.create_index('ix_calendar_events_record', 'calendar_events', ['res_model', 'res_id'], unique=False)
    op.create_index('ix_calendar_events_recurrence', 'calendar_events', ['recurrence_id'], unique=False)

    op.create_foreign_key(
        'fk_calendar_recurrences_base_event_id_calendar_events',
        'calendar_recurrences', 'calendar_events',
        ['base_event_id'], ['id'], ondelete='SET NULL',
    )

    op.create_table('calendar_alarms',
    sa.Column('event_id', sa.UUID(), nullable=False),
    sa.Column('alarm_type', sa.Enum('notification', 'email', name='calendar_alarm_type'), nullable=False),
    sa.Column('minutes_before', sa.Integer(), nullable=False),
    sa.Column('last_fired_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['event_id'], ['calendar_events.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_calendar_alarms_company_id'), 'calendar_alarms', ['company_id'], unique=False)
    op.create_index(op.f('ix_calendar_alarms_event_id'), 'calendar_alarms', ['event_id'], unique=False)
    op.create_index(op.f('ix_calendar_alarms_id'), 'calendar_alarms', ['id'], unique=False)
    op.create_index('ix_calendar_alarms_trigger', 'calendar_alarms', ['event_id', 'last_fired_at'], unique=False)

    op.create_table('calendar_attendees',
    sa.Column('event_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.Enum('needs_action', 'accepted', 'declined', 'tentative', name='calendar_attendee_status'), nullable=False),
    sa.Column('is_organizer', sa.Boolean(), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['event_id'], ['calendar_events.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_id', 'user_id', name='uq_calendar_attendee_per_event')
    )
    op.create_index(op.f('ix_calendar_attendees_company_id'), 'calendar_attendees', ['company_id'], unique=False)
    op.create_index(op.f('ix_calendar_attendees_event_id'), 'calendar_attendees', ['event_id'], unique=False)
    op.create_index(op.f('ix_calendar_attendees_id'), 'calendar_attendees', ['id'], unique=False)
    op.create_index(op.f('ix_calendar_attendees_user_id'), 'calendar_attendees', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_calendar_attendees_user_id'), table_name='calendar_attendees')
    op.drop_index(op.f('ix_calendar_attendees_id'), table_name='calendar_attendees')
    op.drop_index(op.f('ix_calendar_attendees_event_id'), table_name='calendar_attendees')
    op.drop_index(op.f('ix_calendar_attendees_company_id'), table_name='calendar_attendees')
    op.drop_table('calendar_attendees')

    op.drop_index('ix_calendar_alarms_trigger', table_name='calendar_alarms')
    op.drop_index(op.f('ix_calendar_alarms_id'), table_name='calendar_alarms')
    op.drop_index(op.f('ix_calendar_alarms_event_id'), table_name='calendar_alarms')
    op.drop_index(op.f('ix_calendar_alarms_company_id'), table_name='calendar_alarms')
    op.drop_table('calendar_alarms')

    op.drop_constraint(
        'fk_calendar_recurrences_base_event_id_calendar_events',
        'calendar_recurrences', type_='foreignkey',
    )

    op.drop_index('ix_calendar_events_recurrence', table_name='calendar_events')
    op.drop_index('ix_calendar_events_record', table_name='calendar_events')
    op.drop_index(op.f('ix_calendar_events_id'), table_name='calendar_events')
    op.drop_index('ix_calendar_events_company_range', table_name='calendar_events')
    op.drop_index(op.f('ix_calendar_events_company_id'), table_name='calendar_events')
    op.drop_table('calendar_events')

    op.drop_index(op.f('ix_calendar_recurrences_id'), table_name='calendar_recurrences')
    op.drop_index(op.f('ix_calendar_recurrences_company_id'), table_name='calendar_recurrences')
    op.drop_table('calendar_recurrences')

    # autogenerate does not emit DROP TYPE for native enums — drop them
    # explicitly so upgrade/downgrade/upgrade round-trips cleanly.
    sa.Enum(name='calendar_attendee_status').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='calendar_alarm_type').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='calendar_recurrence_freq').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='calendar_show_as').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='calendar_privacy').drop(op.get_bind(), checkfirst=True)
