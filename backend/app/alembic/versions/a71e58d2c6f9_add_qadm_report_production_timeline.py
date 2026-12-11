"""add qadm report production completed_at and created_by

Revision ID: a71e58d2c6f9
Revises: f3a1c9d7b204
Create Date: 2026-10-05 00:00:00.000002

Second pass closing the legacy comparison gap: ``study.document.format``
tracked ``date_completed`` and a creator (Odoo's standard ``create_uid``) —
neither existed on ``qadm_report_production``. ``created_by_id`` is a
deliberate, QADM-wide exception: every other entity in this module leaves
authorship to Chatter's history rather than a dedicated column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a71e58d2c6f9'
down_revision: Union[str, Sequence[str], None] = 'f3a1c9d7b204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'qadm_report_production',
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'qadm_report_production',
        sa.Column('created_by_id', sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        'qadm_report_production_created_by_id_fkey',
        'qadm_report_production',
        'users',
        ['created_by_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    op.drop_constraint(
        'qadm_report_production_created_by_id_fkey',
        'qadm_report_production',
        type_='foreignkey',
    )
    op.drop_column('qadm_report_production', 'created_by_id')
    op.drop_column('qadm_report_production', 'completed_at')
