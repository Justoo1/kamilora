"""add_facility_reservations

Revision ID: 38e10a9864a2
Revises: 15e6869a8ff1
Create Date: 2026-09-02 12:35:19.526091

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '38e10a9864a2'
down_revision: Union[str, Sequence[str], None] = '15e6869a8ff1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('facility_sequences',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('sequence_code', sa.String(length=8), nullable=False),
    sa.Column('sequence_number', sa.Integer(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_sequences_company_id', 'facility_sequences', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_sequences_id'), 'facility_sequences', ['id'], unique=False)

    op.create_table('facility_reservations',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('reservation_no', sa.String(length=32), nullable=False),
    sa.Column('partner_id', sa.UUID(), nullable=False),
    sa.Column('checkin_date', sa.Date(), nullable=False),
    sa.Column('checkout_date', sa.Date(), nullable=False),
    sa.Column('no_of_test_systems', sa.Integer(), nullable=False),
    sa.Column('species', sa.String(length=128), nullable=True),
    sa.Column('state', sa.Enum('draft', 'tentative', 'confirm', 'done', 'cancel', name='facility_reservation_state'), nullable=False),
    sa.Column('study_reference_id', sa.UUID(), nullable=True),
    sa.Column('study_number', sa.String(length=64), nullable=True),
    sa.Column('study_type', sa.Enum('in_life', 'histo', name='facility_study_type'), nullable=True),
    sa.Column('route_sc_count', sa.Integer(), nullable=False),
    sa.Column('route_iv_count', sa.Integer(), nullable=False),
    sa.Column('route_po_count', sa.Integer(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('invoice_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('checkout_date >= checkin_date', name='ck_facility_reservations_checkout_after_checkin'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['invoice_id'], ['account_moves.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['partner_id'], ['partners.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'reservation_no', name='uq_facility_reservations_no_per_company')
    )
    op.create_index('ix_facility_reservations_company_dates', 'facility_reservations', ['company_id', 'checkin_date', 'checkout_date'], unique=False)
    op.create_index(op.f('ix_facility_reservations_company_id'), 'facility_reservations', ['company_id'], unique=False)
    op.create_index('ix_facility_reservations_company_state', 'facility_reservations', ['company_id', 'state'], unique=False)
    op.create_index(op.f('ix_facility_reservations_id'), 'facility_reservations', ['id'], unique=False)

    op.create_table('facility_reservation_lines',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('reservation_id', sa.UUID(), nullable=False),
    sa.Column('room_id', sa.UUID(), nullable=False),
    sa.Column('check_in', sa.Date(), nullable=False),
    sa.Column('check_out', sa.Date(), nullable=False),
    sa.Column('line_state', sa.Enum('unassigned', 'tentative', 'assigned', name='facility_line_state'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('check_out >= check_in', name='ck_facility_reservation_lines_checkout_after_checkin'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['reservation_id'], ['facility_reservations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['room_id'], ['facility_rooms.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_facility_reservation_lines_company_id'), 'facility_reservation_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_reservation_lines_id'), 'facility_reservation_lines', ['id'], unique=False)
    op.create_index('ix_facility_reservation_lines_overlap', 'facility_reservation_lines', ['company_id', 'room_id', 'check_in', 'check_out'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_reservation_lines_overlap', table_name='facility_reservation_lines')
    op.drop_index(op.f('ix_facility_reservation_lines_id'), table_name='facility_reservation_lines')
    op.drop_index(op.f('ix_facility_reservation_lines_company_id'), table_name='facility_reservation_lines')
    op.drop_table('facility_reservation_lines')

    op.drop_index(op.f('ix_facility_reservations_id'), table_name='facility_reservations')
    op.drop_index('ix_facility_reservations_company_state', table_name='facility_reservations')
    op.drop_index(op.f('ix_facility_reservations_company_id'), table_name='facility_reservations')
    op.drop_index('ix_facility_reservations_company_dates', table_name='facility_reservations')
    op.drop_table('facility_reservations')

    op.drop_index(op.f('ix_facility_sequences_id'), table_name='facility_sequences')
    op.drop_index('ix_facility_sequences_company_id', table_name='facility_sequences')
    op.drop_table('facility_sequences')

    sa.Enum(name='facility_line_state').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='facility_study_type').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='facility_reservation_state').drop(op.get_bind(), checkfirst=True)
