"""add receipts: pickings, moves and move lines

Revision ID: f71a4b8c2e05
Revises: e6c93f1d40b7
Create Date: 2026-08-07 20:40:00.000000

NAP-133 / S4. The receive-and-store flow.

Two enum notes:
* ``stock_picking_state`` is shared by stock_pickings.state and
  stock_moves.state, so it's created once up front and both columns reference
  it with create_type=False. Letting each column declare it would try to CREATE
  TYPE twice.
* ``stock_picking_type_code`` already exists from NAP-130; stock_pickings
  reuses it, again with create_type=False.

Existing picking types are backfilled with a sequence_code so references read
"WH/IN/00001" rather than "WH//00001".
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f71a4b8c2e05'
down_revision: str | Sequence[str] | None = 'e6c93f1d40b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


PICKING_STATE = postgresql.ENUM(
    'draft', 'confirmed', 'done', 'cancel',
    name='stock_picking_state',
    create_type=False,
)
PICKING_TYPE_CODE = postgresql.ENUM(
    'incoming', 'outgoing', 'internal',
    name='stock_picking_type_code',
    create_type=False,
)


def upgrade() -> None:
    """Upgrade schema."""
    sa.Enum(
        'draft', 'confirmed', 'done', 'cancel', name='stock_picking_state'
    ).create(op.get_bind(), checkfirst=True)

    # ── Reference numbering on the operation type ────────────────────────────
    op.add_column(
        'stock_picking_types',
        sa.Column('sequence_code', sa.String(length=8), nullable=False, server_default='IN'),
    )
    op.add_column(
        'stock_picking_types',
        sa.Column('sequence_number', sa.Integer(), nullable=False, server_default='0'),
    )
    # Backfill so existing types produce sensible names.
    op.execute("UPDATE stock_picking_types SET sequence_code = 'IN' WHERE code = 'incoming'")
    op.execute("UPDATE stock_picking_types SET sequence_code = 'OUT' WHERE code = 'outgoing'")
    op.execute("UPDATE stock_picking_types SET sequence_code = 'INT' WHERE code = 'internal'")

    # ── Pickings ─────────────────────────────────────────────────────────────
    op.create_table(
        'stock_pickings',
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('origin', sa.String(length=128), nullable=True),
        sa.Column('picking_type_id', sa.UUID(), nullable=False),
        sa.Column('picking_type_code', PICKING_TYPE_CODE, nullable=False),
        sa.Column('state', PICKING_STATE, nullable=False, server_default='draft'),
        sa.Column('location_id', sa.UUID(), nullable=False),
        sa.Column('location_dest_id', sa.UUID(), nullable=False),
        sa.Column('partner_id', sa.UUID(), nullable=True),
        sa.Column('scheduled_date', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('date_done', sa.DateTime(timezone=True), nullable=True),
        sa.Column('backorder_id', sa.UUID(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['picking_type_id'], ['stock_picking_types.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_dest_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['partner_id'], ['partners.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['backorder_id'], ['stock_pickings.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'name', name='uq_stock_picking_name_per_company'),
    )
    op.create_index(op.f('ix_stock_pickings_company_id'), 'stock_pickings', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_pickings_id'), 'stock_pickings', ['id'], unique=False)
    op.create_index(op.f('ix_stock_pickings_name'), 'stock_pickings', ['name'], unique=False)
    op.create_index(op.f('ix_stock_pickings_picking_type_id'), 'stock_pickings', ['picking_type_id'], unique=False)
    op.create_index(op.f('ix_stock_pickings_state'), 'stock_pickings', ['state'], unique=False)
    op.create_index('ix_stock_pickings_company_state', 'stock_pickings', ['company_id', 'state'], unique=False)
    op.create_index('ix_stock_pickings_company_type', 'stock_pickings', ['company_id', 'picking_type_code'], unique=False)

    # ── Moves ────────────────────────────────────────────────────────────────
    op.create_table(
        'stock_moves',
        sa.Column('picking_id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('product_uom_qty', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('location_id', sa.UUID(), nullable=False),
        sa.Column('location_dest_id', sa.UUID(), nullable=False),
        sa.Column('state', PICKING_STATE, nullable=False, server_default='draft'),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['picking_id'], ['stock_pickings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['product_variants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_dest_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_stock_moves_company_id'), 'stock_moves', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_moves_id'), 'stock_moves', ['id'], unique=False)
    op.create_index(op.f('ix_stock_moves_picking_id'), 'stock_moves', ['picking_id'], unique=False)
    op.create_index(op.f('ix_stock_moves_product_id'), 'stock_moves', ['product_id'], unique=False)
    op.create_index(op.f('ix_stock_moves_state'), 'stock_moves', ['state'], unique=False)

    # ── Move lines ───────────────────────────────────────────────────────────
    op.create_table(
        'stock_move_lines',
        sa.Column('move_id', sa.UUID(), nullable=False),
        sa.Column('picking_id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('qty_done', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column('location_id', sa.UUID(), nullable=False),
        sa.Column('location_dest_id', sa.UUID(), nullable=False),
        sa.Column('lot_id', sa.UUID(), nullable=True),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['move_id'], ['stock_moves.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['picking_id'], ['stock_pickings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['product_variants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['location_dest_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_stock_move_lines_company_id'), 'stock_move_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_move_lines_id'), 'stock_move_lines', ['id'], unique=False)
    op.create_index(op.f('ix_stock_move_lines_move_id'), 'stock_move_lines', ['move_id'], unique=False)
    op.create_index(op.f('ix_stock_move_lines_picking_id'), 'stock_move_lines', ['picking_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_stock_move_lines_picking_id'), table_name='stock_move_lines')
    op.drop_index(op.f('ix_stock_move_lines_move_id'), table_name='stock_move_lines')
    op.drop_index(op.f('ix_stock_move_lines_id'), table_name='stock_move_lines')
    op.drop_index(op.f('ix_stock_move_lines_company_id'), table_name='stock_move_lines')
    op.drop_table('stock_move_lines')

    op.drop_index(op.f('ix_stock_moves_state'), table_name='stock_moves')
    op.drop_index(op.f('ix_stock_moves_product_id'), table_name='stock_moves')
    op.drop_index(op.f('ix_stock_moves_picking_id'), table_name='stock_moves')
    op.drop_index(op.f('ix_stock_moves_id'), table_name='stock_moves')
    op.drop_index(op.f('ix_stock_moves_company_id'), table_name='stock_moves')
    op.drop_table('stock_moves')

    op.drop_index('ix_stock_pickings_company_type', table_name='stock_pickings')
    op.drop_index('ix_stock_pickings_company_state', table_name='stock_pickings')
    op.drop_index(op.f('ix_stock_pickings_state'), table_name='stock_pickings')
    op.drop_index(op.f('ix_stock_pickings_picking_type_id'), table_name='stock_pickings')
    op.drop_index(op.f('ix_stock_pickings_name'), table_name='stock_pickings')
    op.drop_index(op.f('ix_stock_pickings_id'), table_name='stock_pickings')
    op.drop_index(op.f('ix_stock_pickings_company_id'), table_name='stock_pickings')
    op.drop_table('stock_pickings')

    op.drop_column('stock_picking_types', 'sequence_number')
    op.drop_column('stock_picking_types', 'sequence_code')

    sa.Enum(name='stock_picking_state').drop(op.get_bind(), checkfirst=True)
