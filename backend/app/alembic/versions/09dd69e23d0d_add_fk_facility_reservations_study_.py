"""add_fk_facility_reservations_study_reference

Revision ID: 09dd69e23d0d
Revises: cc299691b3c0
Create Date: 2026-09-28 16:11:12.531448

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '09dd69e23d0d'
down_revision: Union[str, Sequence[str], None] = 'cc299691b3c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # study_reference_id has existed unconstrained since ERP-500. Nothing in
    # the codebase has ever set it, but a long-lived dev/staging DB could hold
    # stale values that would violate the new FK -- null those out first.
    op.execute(
        """
        UPDATE facility_reservations
        SET study_reference_id = NULL
        WHERE study_reference_id IS NOT NULL
          AND study_reference_id NOT IN (SELECT id FROM sr_study)
        """
    )
    op.create_foreign_key(
        'facility_reservations_study_reference_id_fkey',
        'facility_reservations', 'sr_study', ['study_reference_id'], ['id'], ondelete='SET NULL',
    )
    op.create_index(
        'ix_facility_reservations_study_reference',
        'facility_reservations', ['study_reference_id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_reservations_study_reference', table_name='facility_reservations')
    op.drop_constraint(
        'facility_reservations_study_reference_id_fkey',
        'facility_reservations', type_='foreignkey',
    )
