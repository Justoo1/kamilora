"""add document archive history and pending-unarchive fields

Revision ID: 50ffae8c9aee
Revises: 756801efcaf2
Create Date: 2026-08-24 12:04:18.321112

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '50ffae8c9aee'
down_revision: Union[str, Sequence[str], None] = '756801efcaf2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sop_document_archive_history',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('action', sa.Enum('archived', 'unarchive_requested', 'unarchive_approved', 'unarchive_rejected', name='sop_document_archive_action'), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('actor_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['document_id'], ['sop_documents.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_sop_document_archive_history_company_id'), 'sop_document_archive_history', ['company_id'], unique=False)
    op.create_index('ix_sop_document_archive_history_doc_created', 'sop_document_archive_history', ['document_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_sop_document_archive_history_document_id'), 'sop_document_archive_history', ['document_id'], unique=False)
    op.create_index(op.f('ix_sop_document_archive_history_id'), 'sop_document_archive_history', ['id'], unique=False)
    op.add_column('sop_documents', sa.Column('pending_unarchive', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('sop_documents', sa.Column('pending_unarchive_reason', sa.Text(), nullable=True))
    op.add_column('sop_documents', sa.Column('pending_unarchive_requested_by_id', sa.UUID(), nullable=True))
    op.add_column('sop_documents', sa.Column('pending_unarchive_requested_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('sop_documents', sa.Column('last_unarchive_rejection_reason', sa.Text(), nullable=True))
    op.create_index(op.f('ix_sop_documents_pending_unarchive'), 'sop_documents', ['pending_unarchive'], unique=False)
    op.create_foreign_key(None, 'sop_documents', 'users', ['pending_unarchive_requested_by_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(None, 'sop_documents', type_='foreignkey')
    op.drop_index(op.f('ix_sop_documents_pending_unarchive'), table_name='sop_documents')
    op.drop_column('sop_documents', 'last_unarchive_rejection_reason')
    op.drop_column('sop_documents', 'pending_unarchive_requested_at')
    op.drop_column('sop_documents', 'pending_unarchive_requested_by_id')
    op.drop_column('sop_documents', 'pending_unarchive_reason')
    op.drop_column('sop_documents', 'pending_unarchive')
    op.drop_index(op.f('ix_sop_document_archive_history_id'), table_name='sop_document_archive_history')
    op.drop_index(op.f('ix_sop_document_archive_history_document_id'), table_name='sop_document_archive_history')
    op.drop_index('ix_sop_document_archive_history_doc_created', table_name='sop_document_archive_history')
    op.drop_index(op.f('ix_sop_document_archive_history_company_id'), table_name='sop_document_archive_history')
    op.drop_table('sop_document_archive_history')
