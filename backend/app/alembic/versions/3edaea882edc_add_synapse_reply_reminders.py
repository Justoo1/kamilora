"""add synapse reply reminders

Revision ID: 3edaea882edc
Revises: 4ee9f541cf54
Create Date: 2026-07-22 15:40:04.821349

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3edaea882edc'
down_revision: Union[str, Sequence[str], None] = '4ee9f541cf54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Autogenerate also picked up unrelated pre-existing drift (invoices/
    # tax_groups/taxes indexes) from other in-progress work — intentionally
    # excluded here; this migration only covers synapse reply reminders.
    op.create_table('synapse_message_reminders',
    sa.Column('message_id', sa.UUID(), nullable=False),
    sa.Column('recipient_id', sa.UUID(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['message_id'], ['synapse_channel_messages.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('message_id', 'recipient_id', name='uq_synapse_message_reminder')
    )
    op.create_index(op.f('ix_synapse_message_reminders_company_id'), 'synapse_message_reminders', ['company_id'], unique=False)
    op.create_index(op.f('ix_synapse_message_reminders_id'), 'synapse_message_reminders', ['id'], unique=False)
    op.create_index('ix_synapse_reminders_message', 'synapse_message_reminders', ['message_id'], unique=False)
    op.add_column('companies', sa.Column('synapse_reply_reminder_minutes', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('companies', 'synapse_reply_reminder_minutes')
    op.drop_index('ix_synapse_reminders_message', table_name='synapse_message_reminders')
    op.drop_index(op.f('ix_synapse_message_reminders_id'), table_name='synapse_message_reminders')
    op.drop_index(op.f('ix_synapse_message_reminders_company_id'), table_name='synapse_message_reminders')
    op.drop_table('synapse_message_reminders')
