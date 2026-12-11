"""add_facility_reservation_line_occupancies

Revision ID: dbc50b1e5be8
Revises: 09dd69e23d0d
Create Date: 2026-09-28 17:53:27.928976

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'dbc50b1e5be8'
down_revision: Union[str, Sequence[str], None] = '09dd69e23d0d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'facility_reservation_line_occupancies',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('company_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('reservation_line_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('test_system_count', sa.Integer(), nullable=False),
        sa.CheckConstraint('test_system_count >= 0', name='ck_facility_reservation_line_occupancies_nonneg'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reservation_line_id'], ['facility_reservation_lines.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('reservation_line_id', 'date', name='uq_facility_reservation_line_occupancy_date'),
    )
    op.create_index(
        'ix_facility_reservation_line_occupancies_company_id',
        'facility_reservation_line_occupancies', ['company_id'],
    )
    op.create_index(
        'ix_facility_reservation_line_occupancies_line_date',
        'facility_reservation_line_occupancies', ['reservation_line_id', 'date'],
    )

    # Backfill: one row per existing line per date in its booked range, using
    # the parent reservation's own no_of_test_systems as the initial count —
    # sensible values for existing data, not nulls/zeros.
    op.execute(
        """
        INSERT INTO facility_reservation_line_occupancies
            (id, created_at, updated_at, company_id, reservation_line_id, date, test_system_count)
        SELECT gen_random_uuid(), now(), now(), l.company_id, l.id, gs::date, r.no_of_test_systems
        FROM facility_reservation_lines l
        JOIN facility_reservations r ON r.id = l.reservation_id
        CROSS JOIN LATERAL generate_series(l.check_in, l.check_out - interval '1 day', interval '1 day') AS gs
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_reservation_line_occupancies_line_date', table_name='facility_reservation_line_occupancies')
    op.drop_index('ix_facility_reservation_line_occupancies_company_id', table_name='facility_reservation_line_occupancies')
    op.drop_table('facility_reservation_line_occupancies')
