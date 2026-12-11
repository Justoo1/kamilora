"""add stock quants

Revision ID: e6c93f1d40b7
Revises: d5b02e7c1a48
Create Date: 2026-08-07 18:10:00.000000

NAP-132 / S3. The on-hand ledger: how much of one product sits at one location.

The unique constraint uses NULLS NOT DISTINCT (Postgres 15+). That is load
bearing, not a nicety — lot_id is NULL for every by-quantity product, and under
the default NULLS DISTINCT rule Postgres would allow unlimited duplicate rows
for exactly the case we always hit, quietly breaking on-hand totals.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e6c93f1d40b7'
down_revision: str | Sequence[str] | None = 'd5b02e7c1a48'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'stock_quants',
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('location_id', sa.UUID(), nullable=False),
        sa.Column('lot_id', sa.UUID(), nullable=True),
        sa.Column('quantity', sa.Numeric(18, 6), nullable=False, server_default='0'),
        sa.Column(
            'reserved_quantity', sa.Numeric(18, 6), nullable=False, server_default='0'
        ),
        sa.Column(
            'in_date',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=True,
        ),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['product_id'], ['product_variants.id'], ondelete='CASCADE'),
        # RESTRICT: stock must never be orphaned by deleting its location.
        sa.ForeignKeyConstraint(['location_id'], ['stock_locations.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_stock_quants_company_id'), 'stock_quants', ['company_id'], unique=False)
    op.create_index(op.f('ix_stock_quants_id'), 'stock_quants', ['id'], unique=False)
    op.create_index(op.f('ix_stock_quants_location_id'), 'stock_quants', ['location_id'], unique=False)
    op.create_index(op.f('ix_stock_quants_product_id'), 'stock_quants', ['product_id'], unique=False)
    op.create_index('ix_stock_quants_company_location', 'stock_quants', ['company_id', 'location_id'], unique=False)

    # Emitted as raw DDL: NULLS NOT DISTINCT has no op.create_unique_constraint
    # keyword. See the module docstring for why the default rule won't do.
    op.execute(
        'ALTER TABLE stock_quants ADD CONSTRAINT uq_stock_quant_product_location_lot '
        'UNIQUE NULLS NOT DISTINCT (product_id, location_id, lot_id)'
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'uq_stock_quant_product_location_lot', 'stock_quants', type_='unique'
    )
    op.drop_index('ix_stock_quants_company_location', table_name='stock_quants')
    op.drop_index(op.f('ix_stock_quants_product_id'), table_name='stock_quants')
    op.drop_index(op.f('ix_stock_quants_location_id'), table_name='stock_quants')
    op.drop_index(op.f('ix_stock_quants_id'), table_name='stock_quants')
    op.drop_index(op.f('ix_stock_quants_company_id'), table_name='stock_quants')
    op.drop_table('stock_quants')
