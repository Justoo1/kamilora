"""facility_sprint2_schema

Revision ID: 8dcadb717fc1
Revises: 38e10a9864a2
Create Date: 2026-09-02 13:08:12.669836

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8dcadb717fc1'
down_revision: Union[str, Sequence[str], None] = '38e10a9864a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('facility_room_types', sa.Column('default_rate', sa.Numeric(precision=12, scale=2), nullable=True))

    op.add_column('facility_reservations', sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_index('ix_facility_reservations_company_active', 'facility_reservations', ['company_id', 'is_active'], unique=False)
    op.drop_constraint(op.f('facility_reservations_invoice_id_fkey'), 'facility_reservations', type_='foreignkey')
    op.create_foreign_key('facility_reservations_invoice_id_fkey', 'facility_reservations', 'invoices', ['invoice_id'], ['id'], ondelete='SET NULL')

    op.create_table('facility_reservation_service_links',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('reservation_id', sa.UUID(), nullable=False),
    sa.Column('service_id', sa.UUID(), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False, server_default='1'),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['reservation_id'], ['facility_reservations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['service_id'], ['facility_services.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_facility_reservation_service_links_company_id'), 'facility_reservation_service_links', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_reservation_service_links_id'), 'facility_reservation_service_links', ['id'], unique=False)
    op.create_index('ix_facility_reservation_service_links_reservation', 'facility_reservation_service_links', ['company_id', 'reservation_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_reservation_service_links_reservation', table_name='facility_reservation_service_links')
    op.drop_index(op.f('ix_facility_reservation_service_links_id'), table_name='facility_reservation_service_links')
    op.drop_index(op.f('ix_facility_reservation_service_links_company_id'), table_name='facility_reservation_service_links')
    op.drop_table('facility_reservation_service_links')

    op.drop_constraint('facility_reservations_invoice_id_fkey', 'facility_reservations', type_='foreignkey')
    op.create_foreign_key('facility_reservations_invoice_id_fkey', 'facility_reservations', 'account_moves', ['invoice_id'], ['id'], ondelete='SET NULL')
    op.drop_index('ix_facility_reservations_company_active', table_name='facility_reservations')
    op.drop_column('facility_reservations', 'is_active')

    op.drop_column('facility_room_types', 'default_rate')
