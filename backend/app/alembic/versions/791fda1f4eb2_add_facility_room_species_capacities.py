"""add_facility_room_species_capacities

Revision ID: 791fda1f4eb2
Revises: dbc50b1e5be8
Create Date: 2026-09-28 17:53:30.030451

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '791fda1f4eb2'
down_revision: Union[str, Sequence[str], None] = 'dbc50b1e5be8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'facility_room_species_capacities',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('company_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('room_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('species_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('capacity', sa.Integer(), nullable=False),
        sa.CheckConstraint('capacity > 0', name='ck_facility_room_species_capacities_positive'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['room_id'], ['facility_rooms.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['species_id'], ['hr_species.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('room_id', 'species_id', name='uq_facility_room_species_capacity'),
    )
    op.create_index(
        'ix_facility_room_species_capacities_company_id',
        'facility_room_species_capacities', ['company_id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_facility_room_species_capacities_company_id', table_name='facility_room_species_capacities')
    op.drop_table('facility_room_species_capacities')
