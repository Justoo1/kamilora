"""add sequence number configuration table

Revision ID: 5a49eb5a6129
Revises: 5444a786d9fa
Create Date: 2026-09-07 16:11:47.118170

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5a49eb5a6129'
down_revision: Union[str, Sequence[str], None] = '5444a786d9fa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'sequence_configs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('model_code', sa.String(50), nullable=False),
        sa.Column('prefix', sa.String(50), nullable=False, server_default=''),
        sa.Column('suffix', sa.String(50), nullable=False, server_default=''),
        sa.Column('padding', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('separator', sa.String(5), nullable=False, server_default='/'),
        sa.Column('reset_frequency', sa.String(20), nullable=False, server_default='yearly'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('company_id', 'model_code', name='uq_sequence_config_company_model')
    )
    op.create_index('ix_sequence_configs_company', 'sequence_configs', ['company_id'])
    op.create_index('ix_sequence_configs_model', 'sequence_configs', ['model_code'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sequence_configs_model', table_name='sequence_configs')
    op.drop_index('ix_sequence_configs_company', table_name='sequence_configs')
    op.drop_table('sequence_configs')
