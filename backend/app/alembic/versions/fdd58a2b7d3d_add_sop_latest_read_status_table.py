"""add sop_latest_read_status table

Revision ID: fdd58a2b7d3d
Revises: 981a5d6071e5
Create Date: 2026-05-28 18:20:33.498613

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'fdd58a2b7d3d'
down_revision: Union[str, Sequence[str], None] = '981a5d6071e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sop_latest_read_status',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('version_id', sa.UUID(), nullable=False),
    sa.Column('reading_id', sa.UUID(), nullable=True),
    sa.Column('date_read', sa.DateTime(timezone=True), nullable=True),
    sa.Column(
        'read_status',
        postgresql.ENUM(
            'unread', 'updated', 'read',
            name='sop_reading_status',
            create_type=False,
        ),
        nullable=False,
    ),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['document_id'], ['sop_documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reading_id'], ['sop_readings.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['version_id'], ['sop_versions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('document_id', 'user_id', name='uq_sop_latest_read_status_per_doc_user')
    )
    op.create_index(op.f('ix_sop_latest_read_status_company_id'), 'sop_latest_read_status', ['company_id'], unique=False)
    op.create_index('ix_sop_latest_read_status_doc_user', 'sop_latest_read_status', ['document_id', 'user_id'], unique=False)
    op.create_index(op.f('ix_sop_latest_read_status_document_id'), 'sop_latest_read_status', ['document_id'], unique=False)
    op.create_index(op.f('ix_sop_latest_read_status_id'), 'sop_latest_read_status', ['id'], unique=False)
    op.create_index(op.f('ix_sop_latest_read_status_user_id'), 'sop_latest_read_status', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_sop_latest_read_status_user_id'), table_name='sop_latest_read_status')
    op.drop_index(op.f('ix_sop_latest_read_status_id'), table_name='sop_latest_read_status')
    op.drop_index(op.f('ix_sop_latest_read_status_document_id'), table_name='sop_latest_read_status')
    op.drop_index('ix_sop_latest_read_status_doc_user', table_name='sop_latest_read_status')
    op.drop_index(op.f('ix_sop_latest_read_status_company_id'), table_name='sop_latest_read_status')
    op.drop_table('sop_latest_read_status')
    # NOTE: do NOT drop the sop_reading_status enum — still owned by sop_readings.
