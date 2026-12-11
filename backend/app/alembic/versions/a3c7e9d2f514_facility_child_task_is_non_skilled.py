"""facility_child_tasks.is_non_skilled — per-child-task "No certification required"

A child task (general or blood collection) used to inherit the waiver from its
parent schedule detail only. Coordinators need to waive the certification
check on the child task itself, as legacy Odoo allowed per event.

Revision ID: a3c7e9d2f514
Revises: d8e3f1a6c2b9
Create Date: 2026-10-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a3c7e9d2f514'
down_revision: Union[str, Sequence[str], None] = 'd8e3f1a6c2b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'facility_child_tasks',
        sa.Column('is_non_skilled', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('facility_child_tasks', 'is_non_skilled')
