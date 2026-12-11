"""add study_radar wip deferred revenue posting

Revision ID: e6f474826a14
Revises: 58f650683a42
Create Date: 2026-10-10 08:44:00.266133

Autogenerate bundled in a large amount of pre-existing drift unrelated to
this change (index renames, type changes, an unrelated table drop, and a
few unrelated column alterations) — the same situation every other
migration in this history that touches a table autogenerate also wants to
"fix" has hit. Hand-trimmed to just this change: two new tables,
`sr_wip_settings` (one row per company, the WIP/deferred/revenue accounts
and journal a rebalance posts to) and `sr_study_wip_entries` (one row per
posting, so "what is already booked" is a sum over this table rather than a
re-read of `account_move_lines`).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e6f474826a14'
down_revision: Union[str, Sequence[str], None] = '58f650683a42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sr_wip_settings',
    sa.Column('wip_account_id', sa.UUID(), nullable=True),
    sa.Column('deferred_revenue_account_id', sa.UUID(), nullable=True),
    sa.Column('default_revenue_account_id', sa.UUID(), nullable=True),
    sa.Column('journal_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['default_revenue_account_id'], ['accounts.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['deferred_revenue_account_id'], ['accounts.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['journal_id'], ['journals.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['wip_account_id'], ['accounts.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', name='uq_sr_wip_settings_company')
    )
    op.create_index(op.f('ix_sr_wip_settings_company_id'), 'sr_wip_settings', ['company_id'], unique=False)
    op.create_index(op.f('ix_sr_wip_settings_id'), 'sr_wip_settings', ['id'], unique=False)
    op.create_table('sr_study_wip_entries',
    sa.Column('study_id', sa.UUID(), nullable=False),
    sa.Column('move_id', sa.UUID(), nullable=True),
    sa.Column('as_of_date', sa.Date(), nullable=False),
    sa.Column('wip_delta', sa.Numeric(precision=16, scale=2), nullable=False),
    sa.Column('deferred_delta', sa.Numeric(precision=16, scale=2), nullable=False),
    sa.Column('revenue_delta', sa.Numeric(precision=16, scale=2), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['move_id'], ['account_moves.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['study_id'], ['sr_study.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_sr_study_wip_entries_company_id'), 'sr_study_wip_entries', ['company_id'], unique=False)
    op.create_index(op.f('ix_sr_study_wip_entries_id'), 'sr_study_wip_entries', ['id'], unique=False)
    op.create_index('ix_sr_study_wip_entries_study', 'sr_study_wip_entries', ['company_id', 'study_id', 'as_of_date'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sr_study_wip_entries_study', table_name='sr_study_wip_entries')
    op.drop_index(op.f('ix_sr_study_wip_entries_id'), table_name='sr_study_wip_entries')
    op.drop_index(op.f('ix_sr_study_wip_entries_company_id'), table_name='sr_study_wip_entries')
    op.drop_table('sr_study_wip_entries')
    op.drop_index(op.f('ix_sr_wip_settings_id'), table_name='sr_wip_settings')
    op.drop_index(op.f('ix_sr_wip_settings_company_id'), table_name='sr_wip_settings')
    op.drop_table('sr_wip_settings')
