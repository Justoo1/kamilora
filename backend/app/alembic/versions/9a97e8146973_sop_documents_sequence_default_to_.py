"""sop_documents sequence default to 1000000

Revision ID: 9a97e8146973
Revises: f8a9b0c1d2e3
Create Date: 2026-08-05 14:35:52.726218

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '9a97e8146973'
down_revision: str | Sequence[str] | None = 'f8a9b0c1d2e3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('sop_documents', 'sequence', server_default='1000000')


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column('sop_documents', 'sequence', server_default='0')
