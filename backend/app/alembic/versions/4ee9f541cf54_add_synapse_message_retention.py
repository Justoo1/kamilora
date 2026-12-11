"""add synapse message retention

Revision ID: 4ee9f541cf54
Revises: 2266e3b51471
Create Date: 2026-07-21 15:28:25.692501

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4ee9f541cf54'
down_revision: Union[str, Sequence[str], None] = '2266e3b51471'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Autogenerate also picked up unrelated pre-existing drift (invoices/
    # tax_groups/taxes indexes) from other in-progress work — intentionally
    # excluded here; this migration only covers synapse message retention.
    op.add_column('companies', sa.Column('synapse_message_retention_days', sa.Integer(), nullable=True))
    op.create_index('ix_synapse_messages_company_created', 'synapse_channel_messages', ['company_id', 'created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_synapse_messages_company_created', table_name='synapse_channel_messages')
    op.drop_column('companies', 'synapse_message_retention_days')
