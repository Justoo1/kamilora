"""add inventory foundations tables

Revision ID: c4f81a3b9d02
Revises: 9a97e8146973
Create Date: 2026-08-07 16:20:00.000000

Locations, warehouse, picking types and the per-tenant inventory settings
singleton (NAP-130 / S1).

Table order matters here: stock_warehouses and stock_picking_types reference
each other (a type belongs to a warehouse; a warehouse points at its default
in/out types). The two warehouse -> picking-type FKs are therefore added by a
separate ALTER after both tables exist, matching the `use_alter=True` on the
model side.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4f81a3b9d02'
down_revision: str | Sequence[str] | None = '9a97e8146973'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'stock_locations',
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('complete_name', sa.String(length=512), nullable=True),
        sa.Column(
            'usage',
            sa.Enum(
                'internal', 'view', 'supplier', 'customer', 'inventory', 'transit',
                name='stock_location_usage',
            ),
            nullable=False,
            server_default='internal',
        ),
        sa.Column('location_id', sa.UUID(), nullable=True),
        sa.Column('is_seed', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'location_id', 'name', name='uq_stock_location_name_per_parent'),
    )
    op.create_index('ix_stock_locations_company_usage', 'stock_locations', ['company_id', 'usage'], unique=False)
    op.create_index(op.f('ix_stock_locations_company_id'), 'stock_locations', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_locations_id'), 'stock_locations', ['id'], unique=False)
    op.create_index(op.f('ix_stock_locations_location_id'), 'stock_locations', ['location_id'], unique=False)
    op.create_index(op.f('ix_stock_locations_name'), 'stock_locations', ['name'], unique=False)

    # in_type_id / out_type_id columns exist here but their FKs land after
    # stock_picking_types is created (see module docstring).
    op.create_table(
        'stock_warehouses',
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('code', sa.String(length=8), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('view_location_id', sa.UUID(), nullable=True),
        sa.Column('lot_stock_id', sa.UUID(), nullable=True),
        sa.Column('wh_input_stock_loc_id', sa.UUID(), nullable=True),
        sa.Column('in_type_id', sa.UUID(), nullable=True),
        sa.Column('out_type_id', sa.UUID(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['view_location_id'], ['stock_locations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['lot_stock_id'], ['stock_locations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['wh_input_stock_loc_id'], ['stock_locations.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'code', name='uq_stock_warehouse_code_per_company'),
    )
    op.create_index(op.f('ix_stock_warehouses_company_id'), 'stock_warehouses', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_warehouses_id'), 'stock_warehouses', ['id'], unique=False)

    op.create_table(
        'stock_picking_types',
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column(
            'code',
            sa.Enum('incoming', 'outgoing', 'internal', name='stock_picking_type_code'),
            nullable=False,
        ),
        sa.Column('sequence', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('warehouse_id', sa.UUID(), nullable=True),
        sa.Column('default_location_src_id', sa.UUID(), nullable=True),
        sa.Column('default_location_dest_id', sa.UUID(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['warehouse_id'], ['stock_warehouses.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['default_location_src_id'], ['stock_locations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['default_location_dest_id'], ['stock_locations.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'warehouse_id', 'code', name='uq_stock_picking_type_per_wh'),
    )
    op.create_index(op.f('ix_stock_picking_types_company_id'), 'stock_picking_types', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_picking_types_id'), 'stock_picking_types', ['id'], unique=False)
    op.create_index(op.f('ix_stock_picking_types_warehouse_id'), 'stock_picking_types', ['warehouse_id'], unique=False)

    # Close the cycle now that both tables exist.
    op.create_foreign_key(
        'fk_stock_warehouses_in_type_id', 'stock_warehouses', 'stock_picking_types',
        ['in_type_id'], ['id'], ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_stock_warehouses_out_type_id', 'stock_warehouses', 'stock_picking_types',
        ['out_type_id'], ['id'], ondelete='SET NULL',
    )

    op.create_table(
        'inventory_settings',
        sa.Column('storage_locations', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', name='uq_inventory_settings_per_company'),
    )
    op.create_index(op.f('ix_inventory_settings_company_id'), 'inventory_settings', ['company_id'], unique=False)
    op.create_index(op.f('ix_inventory_settings_id'), 'inventory_settings', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_inventory_settings_id'), table_name='inventory_settings')
    op.drop_index(op.f('ix_inventory_settings_company_id'), table_name='inventory_settings')
    op.drop_table('inventory_settings')

    # Break the cycle before dropping either side.
    op.drop_constraint('fk_stock_warehouses_out_type_id', 'stock_warehouses', type_='foreignkey')
    op.drop_constraint('fk_stock_warehouses_in_type_id', 'stock_warehouses', type_='foreignkey')

    op.drop_index(op.f('ix_stock_picking_types_warehouse_id'), table_name='stock_picking_types')
    op.drop_index(op.f('ix_stock_picking_types_id'), table_name='stock_picking_types')
    op.drop_index(op.f('ix_stock_picking_types_company_id'), table_name='stock_picking_types')
    op.drop_table('stock_picking_types')

    op.drop_index(op.f('ix_stock_warehouses_id'), table_name='stock_warehouses')
    op.drop_index(op.f('ix_stock_warehouses_company_id'), table_name='stock_warehouses')
    op.drop_table('stock_warehouses')

    op.drop_index(op.f('ix_stock_locations_name'), table_name='stock_locations')
    op.drop_index(op.f('ix_stock_locations_location_id'), table_name='stock_locations')
    op.drop_index(op.f('ix_stock_locations_id'), table_name='stock_locations')
    op.drop_index(op.f('ix_stock_locations_company_id'), table_name='stock_locations')
    op.drop_index('ix_stock_locations_company_usage', table_name='stock_locations')
    op.drop_table('stock_locations')

    sa.Enum(name='stock_picking_type_code').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='stock_location_usage').drop(op.get_bind(), checkfirst=True)
