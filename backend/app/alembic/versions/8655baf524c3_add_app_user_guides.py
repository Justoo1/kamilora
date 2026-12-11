"""add app user guides

Revision ID: 8655baf524c3
Revises: c52e1b56f28b
Create Date: 2026-09-08 15:23:49.336968

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8655baf524c3'
down_revision: Union[str, Sequence[str], None] = 'c52e1b56f28b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'app_user_guides',
        sa.Column('app_name', sa.String(length=64), nullable=False),
        sa.Column('storage_backend', sa.String(length=32), nullable=True),
        sa.Column('storage_key', sa.String(length=512), nullable=True),
        sa.Column('file_name', sa.String(length=255), nullable=True),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('uploaded_by_id', sa.UUID(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['uploaded_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'app_name', name='uq_app_user_guides_company_app'),
    )
    op.create_index(op.f('ix_app_user_guides_app_name'), 'app_user_guides', ['app_name'], unique=False)
    op.create_index(op.f('ix_app_user_guides_company_id'), 'app_user_guides', ['company_id'], unique=False)
    op.create_index(op.f('ix_app_user_guides_id'), 'app_user_guides', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_app_user_guides_id'), table_name='app_user_guides')
    op.drop_index(op.f('ix_app_user_guides_company_id'), table_name='app_user_guides')
    op.drop_index(op.f('ix_app_user_guides_app_name'), table_name='app_user_guides')
    op.drop_table('app_user_guides')
