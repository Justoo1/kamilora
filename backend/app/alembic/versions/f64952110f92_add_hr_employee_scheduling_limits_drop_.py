"""add hr employee scheduling limits, drop facility config

Per-employee max_daily_hours/max_weekly_hours (default 8/40) supersede the
company-wide FacilityConfig singleton that ERP-515's hour-cap check used —
Facility now resolves each assignee's own cap from their HR Employee record,
matching legacy's hr.employee.base fields instead of one shared value. No
frontend ever surfaced FacilityConfig (GET/PATCH /facility/config had no UI),
so this drops it outright rather than keeping an unused, now-redundant table.

Revision ID: f64952110f92
Revises: 2f2cfb953f46
Create Date: 2026-09-14 17:44:57.783757

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f64952110f92'
down_revision: Union[str, Sequence[str], None] = '2f2cfb953f46'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # server_default backfills every existing employee row to the same 8/40
    # default the ORM column carries for new rows.
    op.add_column(
        'employees',
        sa.Column('max_daily_hours', sa.Numeric(precision=5, scale=2), nullable=False, server_default='8'),
    )
    op.add_column(
        'employees',
        sa.Column('max_weekly_hours', sa.Numeric(precision=5, scale=2), nullable=False, server_default='40'),
    )

    op.drop_index(op.f('ix_facility_configs_id'), table_name='facility_configs')
    op.drop_table('facility_configs')


def downgrade() -> None:
    op.create_table(
        'facility_configs',
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('max_daily_hours', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('max_weekly_hours', sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', name='uq_facility_configs_company'),
    )
    op.create_index(op.f('ix_facility_configs_id'), 'facility_configs', ['id'], unique=False)

    op.drop_column('employees', 'max_weekly_hours')
    op.drop_column('employees', 'max_daily_hours')
