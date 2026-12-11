"""add study revenue account override

Revision ID: 841a63c4d965
Revises: e6f474826a14
Create Date: 2026-10-11 02:31:44.682994

Autogenerate bundled in a large amount of pre-existing drift unrelated to
this change (index renames/additions and NULL-default detections across
several unrelated tables) -- the same situation every other migration in
this history that touches a table autogenerate also wants to "fix" has hit.
Hand-trimmed to just this change: one nullable column on
`sr_study_financials`, a study's own override for which revenue account its
WIP/deferred-revenue rebalance credits or debits, falling back to
`sr_wip_settings.default_revenue_account_id` when unset
(`services/wip_posting.py::_resolve_revenue_account`).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '841a63c4d965'
down_revision: Union[str, Sequence[str], None] = 'e6f474826a14'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'sr_study_financials', sa.Column('revenue_account_id', sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        'fk_sr_study_financials_revenue_account_id',
        'sr_study_financials',
        'accounts',
        ['revenue_account_id'],
        ['id'],
        ondelete='RESTRICT',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'fk_sr_study_financials_revenue_account_id',
        'sr_study_financials',
        type_='foreignkey',
    )
    op.drop_column('sr_study_financials', 'revenue_account_id')
