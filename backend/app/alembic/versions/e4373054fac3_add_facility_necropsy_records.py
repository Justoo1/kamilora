"""add_facility_necropsy_records

Revision ID: e4373054fac3
Revises: f8ef7127b9d5
Create Date: 2026-10-01 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e4373054fac3'
down_revision: str | Sequence[str] | None = 'f8ef7127b9d5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'facility_necropsy_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('company_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reservation_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('group', sa.Enum('main', 'recovery', name='necropsy_group'), nullable=False),
        sa.Column('sex', sa.Enum('male', 'female', 'both', name='necropsy_sex'), nullable=False),
        sa.Column('count_removed', sa.Integer(), nullable=False),
        sa.Column('recorded_by_user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint('count_removed > 0', name='ck_facility_necropsy_records_positive_count'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reservation_id'], ['facility_reservations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['recorded_by_user_id'], ['users.id'], ondelete='SET NULL'),
    )
    op.create_index(
        'ix_facility_necropsy_records_company_id',
        'facility_necropsy_records', ['company_id'],
    )
    op.create_index(
        'ix_facility_necropsy_records_reservation_id',
        'facility_necropsy_records', ['reservation_id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_necropsy_records_reservation_id', table_name='facility_necropsy_records')
    op.drop_index('ix_facility_necropsy_records_company_id', table_name='facility_necropsy_records')
    op.drop_table('facility_necropsy_records')

    sa.Enum(name='necropsy_sex').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='necropsy_group').drop(op.get_bind(), checkfirst=True)
