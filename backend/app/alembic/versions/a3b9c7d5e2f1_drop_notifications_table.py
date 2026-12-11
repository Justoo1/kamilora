"""drop the bespoke notifications table

The SOP module's standalone ``notifications`` module (Notification model +
notify() + /notifications routes) was removed: SOP notifications now ride on
the shared chatter/synapse stack (record-attached messages + MessageNotification
inbox), which is how Odoo 14 did it (mail.thread + message_post). This drops the
now-unused ``notifications`` table.

Revision ID: a3b9c7d5e2f1
Revises: 51c1cdf2a8d2
Create Date: 2026-06-05 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3b9c7d5e2f1'
down_revision: Union[str, Sequence[str], None] = '51c1cdf2a8d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop the unused notifications table."""
    op.drop_index('ix_notifications_recipient_unread', table_name='notifications')
    op.drop_index(op.f('ix_notifications_id'), table_name='notifications')
    op.drop_index('ix_notifications_company_kind', table_name='notifications')
    op.drop_index(op.f('ix_notifications_company_id'), table_name='notifications')
    op.drop_table('notifications')


def downgrade() -> None:
    """Recreate the notifications table (faithful reverse of d3e97f86f8bc)."""
    op.create_table(
        'notifications',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('recipient_user_id', sa.UUID(), nullable=False),
        sa.Column('kind', sa.String(length=64), nullable=False),
        sa.Column('subject', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=True),
        sa.Column('related_model', sa.String(length=64), nullable=True),
        sa.Column('related_id', sa.UUID(), nullable=True),
        sa.Column('is_read', sa.Boolean(), nullable=False),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=True,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(
            ['recipient_user_id'], ['users.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_notifications_company_id'), 'notifications', ['company_id'], unique=False
    )
    op.create_index(
        'ix_notifications_company_kind',
        'notifications',
        ['company_id', 'kind'],
        unique=False,
    )
    op.create_index(op.f('ix_notifications_id'), 'notifications', ['id'], unique=False)
    op.create_index(
        'ix_notifications_recipient_unread',
        'notifications',
        ['recipient_user_id', 'is_read'],
        unique=False,
    )
