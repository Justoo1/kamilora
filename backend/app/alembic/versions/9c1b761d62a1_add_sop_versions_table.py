"""add sop_versions table

Revision ID: 9c1b761d62a1
Revises: b2e8f3c4d5a6
Create Date: 2026-05-25 12:40:11.931859

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9c1b761d62a1'
down_revision: Union[str, Sequence[str], None] = 'b2e8f3c4d5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sop_versions',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('state', sa.Enum('draft', 'inqueue', 'approved', 'rejected', 'edit', name='sop_version_state'), nullable=False),
    sa.Column('owner_id', sa.UUID(), nullable=False),
    sa.Column('approver_id', sa.UUID(), nullable=True),
    sa.Column('revision_count', sa.Integer(), nullable=False),
    sa.Column('rev_number', sa.Integer(), nullable=False),
    sa.Column('datetime_approved', sa.DateTime(timezone=True), nullable=True),
    sa.Column('date_effective', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_effective', sa.Boolean(), nullable=False),
    sa.Column('is_rejected', sa.Boolean(), nullable=False),
    sa.Column('is_master_reject', sa.Boolean(), nullable=False),
    sa.Column('reason_for_change', sa.Text(), nullable=True),
    sa.Column('reason_for_reject', sa.Text(), nullable=True),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('definitions', sa.Text(), nullable=True),
    sa.Column('safety', sa.Text(), nullable=True),
    sa.Column('equipment_and_materials', sa.Text(), nullable=True),
    sa.Column('references', sa.Text(), nullable=True),
    sa.Column('attachments_appendices', sa.Text(), nullable=True),
    sa.Column('duration', sa.Enum('new', 'old', name='sop_version_duration'), nullable=False),
    sa.Column('can_edit', sa.Boolean(), nullable=False),
    sa.Column('locked', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['approver_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['document_id'], ['sop_documents.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_sop_versions_company_id'), 'sop_versions', ['company_id'], unique=False)
    op.create_index(op.f('ix_sop_versions_document_id'), 'sop_versions', ['document_id'], unique=False)
    op.create_index('ix_sop_versions_document_state', 'sop_versions', ['document_id', 'state', 'datetime_approved'], unique=False)
    op.create_index(op.f('ix_sop_versions_id'), 'sop_versions', ['id'], unique=False)
    op.create_index('ix_sop_versions_state_effective', 'sop_versions', ['state', 'is_effective'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sop_versions_state_effective', table_name='sop_versions')
    op.drop_index(op.f('ix_sop_versions_id'), table_name='sop_versions')
    op.drop_index('ix_sop_versions_document_state', table_name='sop_versions')
    op.drop_index(op.f('ix_sop_versions_document_id'), table_name='sop_versions')
    op.drop_index(op.f('ix_sop_versions_company_id'), table_name='sop_versions')
    op.drop_table('sop_versions')
    sa.Enum(name='sop_version_duration').drop(op.get_bind(), checkfirst=False)
    sa.Enum(name='sop_version_state').drop(op.get_bind(), checkfirst=False)
