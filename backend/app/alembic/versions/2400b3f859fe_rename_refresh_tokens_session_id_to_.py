"""rename refresh_tokens session_id to device_id, add rotation race columns

Revision ID: 2400b3f859fe
Revises: 55cc6ce2bb61
Create Date: 2026-08-27 17:06:04.105709

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2400b3f859fe'
down_revision: Union[str, Sequence[str], None] = '55cc6ce2bb61'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # session_id was added but never used (dead column) — repurpose it as
    # device_id rather than drop+add, so the existing index carries over.
    op.alter_column(
        'refresh_tokens', 'session_id', new_column_name='device_id'
    )
    op.add_column(
        'refresh_tokens',
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'refresh_tokens', sa.Column('rotated_to_id', sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        'fk_refresh_tokens_rotated_to_id',
        'refresh_tokens',
        'refresh_tokens',
        ['rotated_to_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'fk_refresh_tokens_rotated_to_id', 'refresh_tokens', type_='foreignkey'
    )
    op.drop_column('refresh_tokens', 'rotated_to_id')
    op.drop_column('refresh_tokens', 'revoked_at')
    op.alter_column(
        'refresh_tokens', 'device_id', new_column_name='session_id'
    )
