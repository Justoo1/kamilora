"""drop attachments table

The attachments module (added in 6318d3668a97 as SOP Sprint-1 foundations)
was never consumed by any module — SOP stores its appendices in a freeform
``sop_versions.attachments_appendices`` Text column, not via this table.
Removed as dead code. The generic ``core/storage.py`` R2+local primitive is
retained for future file-upload features.

Revision ID: b1d4e0a7c2f9
Revises: af7d6c0d6c4a
Create Date: 2026-06-02 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b1d4e0a7c2f9'
down_revision: Union[str, Sequence[str], None] = 'af7d6c0d6c4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop the unused attachments table."""
    op.drop_index(op.f('ix_attachments_uploaded_by_user_id'), table_name='attachments')
    op.drop_index(op.f('ix_attachments_id'), table_name='attachments')
    op.drop_index(op.f('ix_attachments_company_id'), table_name='attachments')
    op.drop_index('ix_attachments_company_created', table_name='attachments')
    op.drop_table('attachments')


def downgrade() -> None:
    """Recreate the attachments table (faithful reverse of 6318d3668a97)."""
    op.create_table(
        'attachments',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('filename', sa.String(length=512), nullable=False),
        sa.Column('mime_type', sa.String(length=128), nullable=False),
        sa.Column('size_bytes', sa.BigInteger(), nullable=False),
        sa.Column('storage_backend', sa.String(length=32), nullable=False),
        sa.Column('storage_key', sa.String(length=512), nullable=False),
        sa.Column('uploaded_by_user_id', sa.UUID(), nullable=True),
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
            ['uploaded_by_user_id'], ['users.id'], ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_attachments_company_created',
        'attachments',
        ['company_id', 'created_at'],
        unique=False,
    )
    op.create_index(
        op.f('ix_attachments_company_id'), 'attachments', ['company_id'], unique=False
    )
    op.create_index(op.f('ix_attachments_id'), 'attachments', ['id'], unique=False)
    op.create_index(
        op.f('ix_attachments_uploaded_by_user_id'),
        'attachments',
        ['uploaded_by_user_id'],
        unique=False,
    )
