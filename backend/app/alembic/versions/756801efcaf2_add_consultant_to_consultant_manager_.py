"""add consultant to consultant manager relationship

Revision ID: 756801efcaf2
Revises: d3cf4b24a84d
Create Date: 2026-08-20 15:10:18.632072

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '756801efcaf2'
down_revision: Union[str, Sequence[str], None] = 'd3cf4b24a84d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('consultants', sa.Column('consultant_manager_id', sa.UUID(), nullable=True))
    op.create_index('ix_consultants_company_consultant_manager', 'consultants', ['company_id', 'consultant_manager_id'], unique=False)
    op.create_index(op.f('ix_consultants_consultant_manager_id'), 'consultants', ['consultant_manager_id'], unique=False)
    op.create_foreign_key(
        'consultants_consultant_manager_id_fkey',
        'consultants', 'consultants', ['consultant_manager_id'], ['id'], ondelete='SET NULL',
    )
    # A consultant reports to exactly one of manager_id (employee) or
    # consultant_manager_id (another consultant) — never both. Not picked up
    # by autogenerate (it doesn't diff CheckConstraints), so added by hand.
    op.create_check_constraint(
        'ck_consultant_single_manager_type',
        'consultants',
        'manager_id IS NULL OR consultant_manager_id IS NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_consultant_single_manager_type', 'consultants', type_='check')
    op.drop_constraint('consultants_consultant_manager_id_fkey', 'consultants', type_='foreignkey')
    op.drop_index(op.f('ix_consultants_consultant_manager_id'), table_name='consultants')
    op.drop_index('ix_consultants_company_consultant_manager', table_name='consultants')
    op.drop_column('consultants', 'consultant_manager_id')
