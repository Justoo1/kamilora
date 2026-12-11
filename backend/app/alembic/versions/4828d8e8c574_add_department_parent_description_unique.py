"""add department parent_id, description, and unique constraint

Revision ID: 4828d8e8c574
Revises: 6564ab2ab066
Create Date: 2026-04-29 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '4828d8e8c574'
down_revision: Union[str, Sequence[str], None] = '6564ab2ab066'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add parent_id (self-referential FK), description, and unique constraint to departments."""
    op.add_column('departments', sa.Column('description', sa.Text(), nullable=True))
    op.add_column('departments', sa.Column('parent_id', sa.UUID(), nullable=True))
    op.create_foreign_key(
        'fk_departments_parent_id',
        'departments', 'departments',
        ['parent_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_unique_constraint(
        'uq_department_name_per_company',
        'departments',
        ['company_id', 'name'],
    )


def downgrade() -> None:
    """Reverse: drop unique constraint, FK, and columns."""
    op.drop_constraint('uq_department_name_per_company', 'departments', type_='unique')
    op.drop_constraint('fk_departments_parent_id', 'departments', type_='foreignkey')
    op.drop_column('departments', 'parent_id')
    op.drop_column('departments', 'description')
