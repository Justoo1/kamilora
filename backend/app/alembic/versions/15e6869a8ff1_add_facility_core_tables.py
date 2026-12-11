"""add_facility_core_tables

Revision ID: 15e6869a8ff1
Revises: c6af46b85d7e
Create Date: 2026-09-02 12:26:26.259000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '15e6869a8ff1'
down_revision: Union[str, Sequence[str], None] = 'c6af46b85d7e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('facility_floors',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('sequence', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_floors_company_active', 'facility_floors', ['company_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_facility_floors_company_id'), 'facility_floors', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_floors_id'), 'facility_floors', ['id'], unique=False)

    op.create_table('facility_room_types',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_room_types_company_active', 'facility_room_types', ['company_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_facility_room_types_company_id'), 'facility_room_types', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_room_types_id'), 'facility_room_types', ['id'], unique=False)

    op.create_table('facility_amenities',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_amenities_company_active', 'facility_amenities', ['company_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_facility_amenities_company_id'), 'facility_amenities', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_amenities_id'), 'facility_amenities', ['id'], unique=False)

    op.create_table('facility_services',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('unit', sa.String(length=32), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_services_company_active', 'facility_services', ['company_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_facility_services_company_id'), 'facility_services', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_services_id'), 'facility_services', ['id'], unique=False)

    op.create_table('facility_rooms',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('floor_id', sa.UUID(), nullable=False),
    sa.Column('room_type_id', sa.UUID(), nullable=True),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('status', sa.Enum('available', 'occupied', 'maintenance', name='room_status'), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('capacity > 0', name='ck_facility_rooms_capacity_positive'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['floor_id'], ['facility_floors.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['room_type_id'], ['facility_room_types.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_facility_rooms_company_floor', 'facility_rooms', ['company_id', 'floor_id'], unique=False)
    op.create_index(op.f('ix_facility_rooms_company_id'), 'facility_rooms', ['company_id'], unique=False)
    op.create_index('ix_facility_rooms_company_status', 'facility_rooms', ['company_id', 'status'], unique=False)
    op.create_index(op.f('ix_facility_rooms_id'), 'facility_rooms', ['id'], unique=False)

    op.create_table('facility_room_amenity_links',
    sa.Column('company_id', sa.UUID(), nullable=False),
    sa.Column('room_id', sa.UUID(), nullable=False),
    sa.Column('amenity_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['amenity_id'], ['facility_amenities.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['room_id'], ['facility_rooms.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('room_id', 'amenity_id', name='uq_facility_room_amenity')
    )
    op.create_index(op.f('ix_facility_room_amenity_links_company_id'), 'facility_room_amenity_links', ['company_id'], unique=False)
    op.create_index(op.f('ix_facility_room_amenity_links_id'), 'facility_room_amenity_links', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_facility_room_amenity_links_id'), table_name='facility_room_amenity_links')
    op.drop_index(op.f('ix_facility_room_amenity_links_company_id'), table_name='facility_room_amenity_links')
    op.drop_table('facility_room_amenity_links')

    op.drop_index(op.f('ix_facility_rooms_id'), table_name='facility_rooms')
    op.drop_index('ix_facility_rooms_company_status', table_name='facility_rooms')
    op.drop_index(op.f('ix_facility_rooms_company_id'), table_name='facility_rooms')
    op.drop_index('ix_facility_rooms_company_floor', table_name='facility_rooms')
    op.drop_table('facility_rooms')

    op.drop_index(op.f('ix_facility_services_id'), table_name='facility_services')
    op.drop_index(op.f('ix_facility_services_company_id'), table_name='facility_services')
    op.drop_index('ix_facility_services_company_active', table_name='facility_services')
    op.drop_table('facility_services')

    op.drop_index(op.f('ix_facility_amenities_id'), table_name='facility_amenities')
    op.drop_index(op.f('ix_facility_amenities_company_id'), table_name='facility_amenities')
    op.drop_index('ix_facility_amenities_company_active', table_name='facility_amenities')
    op.drop_table('facility_amenities')

    op.drop_index(op.f('ix_facility_room_types_id'), table_name='facility_room_types')
    op.drop_index(op.f('ix_facility_room_types_company_id'), table_name='facility_room_types')
    op.drop_index('ix_facility_room_types_company_active', table_name='facility_room_types')
    op.drop_table('facility_room_types')

    op.drop_index(op.f('ix_facility_floors_id'), table_name='facility_floors')
    op.drop_index(op.f('ix_facility_floors_company_id'), table_name='facility_floors')
    op.drop_index('ix_facility_floors_company_active', table_name='facility_floors')
    op.drop_table('facility_floors')

    sa.Enum(name='room_status').drop(op.get_bind(), checkfirst=True)
