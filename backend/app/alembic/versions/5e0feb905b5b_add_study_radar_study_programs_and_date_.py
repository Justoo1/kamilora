"""add study radar study programs and date months

Revision ID: 5e0feb905b5b
Revises: 8d41e07b93a2
Create Date: 2026-09-22 18:21:16.617259

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5e0feb905b5b'
down_revision: Union[str, Sequence[str], None] = '8d41e07b93a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'sr_date_month',
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('business_days', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.CheckConstraint('business_days >= 0', name='ck_sr_date_month_business_days_non_negative'),
        sa.CheckConstraint('end_date >= start_date', name='ck_sr_date_month_range'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'start_date', name='uq_sr_date_month_start'),
    )
    op.create_index(op.f('ix_sr_date_month_company_id'), 'sr_date_month', ['company_id'], unique=False)
    op.create_index(op.f('ix_sr_date_month_id'), 'sr_date_month', ['id'], unique=False)
    op.create_index('ix_sr_date_month_range', 'sr_date_month', ['company_id', 'start_date', 'end_date'], unique=False)

    op.create_table(
        'sr_study_program',
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('client_partner_id', sa.UUID(), nullable=False),
        sa.Column('studies_included', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.CheckConstraint('studies_included >= 0', name='ck_sr_study_program_count_non_negative'),
        sa.ForeignKeyConstraint(['client_partner_id'], ['partners.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'code', name='uq_sr_study_program_code'),
    )
    op.create_index('ix_sr_study_program_client', 'sr_study_program', ['company_id', 'client_partner_id'], unique=False)
    op.create_index(op.f('ix_sr_study_program_company_id'), 'sr_study_program', ['company_id'], unique=False)
    op.create_index(op.f('ix_sr_study_program_id'), 'sr_study_program', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_sr_study_program_id'), table_name='sr_study_program')
    op.drop_index(op.f('ix_sr_study_program_company_id'), table_name='sr_study_program')
    op.drop_index('ix_sr_study_program_client', table_name='sr_study_program')
    op.drop_table('sr_study_program')

    op.drop_index('ix_sr_date_month_range', table_name='sr_date_month')
    op.drop_index(op.f('ix_sr_date_month_id'), table_name='sr_date_month')
    op.drop_index(op.f('ix_sr_date_month_company_id'), table_name='sr_date_month')
    op.drop_table('sr_date_month')
