"""add sop version is_archived

Revision ID: n4q6s8m0o2k3
Revises: eaf6f2627fbf
Create Date: 2026-10-20 00:00:00.000000

Marks old SOP versions as archived — kept for the record but out of the way.
The Odoo migration (scripts/migrate_sop_from_odoo.py) now brings every
version: the current and previous one stay as they are, older ones are
archived. Kamilora's own approve flow does not set this.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'n4q6s8m0o2k3'
down_revision: Union[str, Sequence[str], None] = 'eaf6f2627fbf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'sop_versions',
        sa.Column(
            'is_archived', sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column('sop_versions', 'is_archived')
