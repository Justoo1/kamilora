"""add sop_signatures table

Revision ID: 2f739f488a53
Revises: 9c1b761d62a1
Create Date: 2026-05-25 13:05:42.441873

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2f739f488a53'
down_revision: Union[str, Sequence[str], None] = '9c1b761d62a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('sop_signatures',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('version_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Enum('submitter', 'approver', name='sop_signature_kind'), nullable=False),
    sa.Column('image_base64', sa.Text(), nullable=False),
    sa.Column('signed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('signed_by_user_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['signed_by_user_id'], ['users.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['version_id'], ['sop_versions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('version_id', 'kind', name='uq_sop_signature_per_version_kind')
    )
    op.create_index(op.f('ix_sop_signatures_company_id'), 'sop_signatures', ['company_id'], unique=False)
    op.create_index(op.f('ix_sop_signatures_id'), 'sop_signatures', ['id'], unique=False)
    op.create_index('ix_sop_signatures_version_kind', 'sop_signatures', ['version_id', 'kind'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sop_signatures_version_kind', table_name='sop_signatures')
    op.drop_index(op.f('ix_sop_signatures_id'), table_name='sop_signatures')
    op.drop_index(op.f('ix_sop_signatures_company_id'), table_name='sop_signatures')
    op.drop_table('sop_signatures')
    sa.Enum(name='sop_signature_kind').drop(op.get_bind(), checkfirst=False)
