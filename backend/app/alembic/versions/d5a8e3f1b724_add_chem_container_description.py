"""add chem_container.description

Revision ID: d5a8e3f1b724
Revises: b4e1c9a7d203
Create Date: 2026-10-13 12:00:00.000000

Hand-written. A container type's description is maintained once on the
container configuration and copied onto a chemical's `container_description`
when that container is picked, instead of being retyped per chemical.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd5a8e3f1b724'
down_revision: Union[str, Sequence[str], None] = 'b4e1c9a7d203'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'chem_container',
        sa.Column('description', sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('chem_container', 'description')
