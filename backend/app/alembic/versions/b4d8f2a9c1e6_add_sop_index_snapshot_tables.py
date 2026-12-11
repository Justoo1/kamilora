"""add sop index snapshot tables

Revision ID: b4d8f2a9c1e6
Revises: 9f4b2a7c1e05
Create Date: 2026-08-25 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b4d8f2a9c1e6'
down_revision: Union[str, Sequence[str], None] = '9f4b2a7c1e05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'sop_index_snapshots',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('include_internal', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('generated_by_id', sa.UUID(), nullable=True),
        sa.Column('last_printed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['generated_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_sop_index_snapshots_company_id', 'sop_index_snapshots', ['company_id'], unique=False)

    op.create_table(
        'sop_index_snapshot_categories',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('snapshot_id', sa.UUID(), nullable=False),
        sa.Column('type_id', sa.UUID(), nullable=True),
        sa.Column('type_name', sa.String(length=255), nullable=False),
        sa.Column('code_prefix', sa.String(length=32), nullable=False),
        sa.Column('is_internal', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['snapshot_id'], ['sop_index_snapshots.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['type_id'], ['sop_document_types.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_sop_index_snapshot_categories_company_id',
        'sop_index_snapshot_categories', ['company_id'], unique=False,
    )
    op.create_index(
        'ix_sop_index_snapshot_categories_snapshot_id',
        'sop_index_snapshot_categories', ['snapshot_id'], unique=False,
    )

    op.create_table(
        'sop_index_snapshot_documents',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('snapshot_category_id', sa.UUID(), nullable=False),
        sa.Column('document_id', sa.UUID(), nullable=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['snapshot_category_id'], ['sop_index_snapshot_categories.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['document_id'], ['sop_documents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_sop_index_snapshot_documents_company_id',
        'sop_index_snapshot_documents', ['company_id'], unique=False,
    )
    op.create_index(
        'ix_sop_index_snapshot_documents_snapshot_category_id',
        'sop_index_snapshot_documents', ['snapshot_category_id'], unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sop_index_snapshot_documents_snapshot_category_id', table_name='sop_index_snapshot_documents')
    op.drop_index('ix_sop_index_snapshot_documents_company_id', table_name='sop_index_snapshot_documents')
    op.drop_table('sop_index_snapshot_documents')
    op.drop_index('ix_sop_index_snapshot_categories_snapshot_id', table_name='sop_index_snapshot_categories')
    op.drop_index('ix_sop_index_snapshot_categories_company_id', table_name='sop_index_snapshot_categories')
    op.drop_table('sop_index_snapshot_categories')
    op.drop_index('ix_sop_index_snapshots_company_id', table_name='sop_index_snapshots')
    op.drop_table('sop_index_snapshots')
