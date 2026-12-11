"""add qadm audit completed_at, file_location, priority

Revision ID: c3d8e9a2f561
Revises: a71e58d2c6f9
Create Date: 2026-10-05 00:00:00.000003

Closes the same class of legacy-comparison gap found on Report Production,
now found on Audit too: ``study.audit`` tracked ``date_completed``,
``folder_location`` (File Location) and ``priority`` — none of which existed
on ``qadm_audit``.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c3d8e9a2f561'
down_revision: Union[str, Sequence[str], None] = 'a71e58d2c6f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    audit_priority = sa.Enum(
        'normal', 'low', 'high', 'very_high', name='qadm_audit_priority'
    )
    audit_priority.create(op.get_bind(), checkfirst=True)

    op.add_column(
        'qadm_audit',
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'qadm_audit',
        sa.Column('file_location', sa.String(length=1024), nullable=True),
    )
    op.add_column(
        'qadm_audit',
        sa.Column(
            'priority',
            audit_priority,
            nullable=False,
            server_default='normal',
        ),
    )


def downgrade() -> None:
    op.drop_column('qadm_audit', 'priority')
    op.drop_column('qadm_audit', 'file_location')
    op.drop_column('qadm_audit', 'completed_at')
    sa.Enum(name='qadm_audit_priority').drop(op.get_bind(), checkfirst=True)
