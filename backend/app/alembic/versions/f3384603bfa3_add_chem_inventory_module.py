"""add chem_inventory module

Revision ID: f3384603bfa3
Revises: fcb87ad402d2
Create Date: 2026-10-07 00:04:45.400474

Autogenerate bundled in a large amount of pre-existing drift unrelated to
this change (index renames, type changes and an unrelated table drop left
over from other work not yet migrated) — the same situation
`fcb87ad402d2` hit. Hand-trimmed to just the six new tables this module
owns, created in dependency order (the five lookups and the per-day number
counter first, then `chem_chemical`, then the chemical/storage-option link
table).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f3384603bfa3'
down_revision: Union[str, Sequence[str], None] = 'fcb87ad402d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('chem_container',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('container_weight', sa.String(length=64), nullable=True),
    sa.Column('unit_of_measure', sa.String(length=64), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_chem_container_name')
    )
    op.create_index(op.f('ix_chem_container_company_id'), 'chem_container', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_container_id'), 'chem_container', ['id'], unique=False)
    op.create_table('chem_fate',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_chem_fate_name')
    )
    op.create_index(op.f('ix_chem_fate_company_id'), 'chem_fate', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_fate_id'), 'chem_fate', ['id'], unique=False)
    op.create_table('chem_number_counters',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('last_number', sa.Integer(), server_default='0', nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'day', name='uq_chem_number_counter_day')
    )
    op.create_index(op.f('ix_chem_number_counters_company_id'), 'chem_number_counters', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_number_counters_id'), 'chem_number_counters', ['id'], unique=False)
    op.create_table('chem_receipt_condition',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_chem_receipt_condition_name')
    )
    op.create_index(op.f('ix_chem_receipt_condition_company_id'), 'chem_receipt_condition', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_receipt_condition_id'), 'chem_receipt_condition', ['id'], unique=False)
    op.create_table('chem_storage_condition',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_chem_storage_condition_name')
    )
    op.create_index(op.f('ix_chem_storage_condition_company_id'), 'chem_storage_condition', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_storage_condition_id'), 'chem_storage_condition', ['id'], unique=False)
    op.create_table('chem_storage_option',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_chem_storage_option_name')
    )
    op.create_index(op.f('ix_chem_storage_option_company_id'), 'chem_storage_option', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_storage_option_id'), 'chem_storage_option', ['id'], unique=False)
    op.create_table('chem_chemical',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('chemical_number', sa.String(length=32), nullable=False),
    sa.Column('barcode', sa.String(length=32), nullable=False),
    sa.Column('barcode_print_size', sa.Integer(), server_default='100', nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('department', sa.String(length=255), nullable=True),
    sa.Column('manufacturer_id', sa.UUID(), nullable=True),
    sa.Column('client_id', sa.UUID(), nullable=True),
    sa.Column('batch_lot_number', sa.String(length=128), nullable=True),
    sa.Column('lot_end_date', sa.Date(), nullable=True),
    sa.Column('date_open_start', sa.Date(), nullable=True),
    sa.Column('date_received', sa.Date(), nullable=True),
    sa.Column('expiration_date', sa.Date(), nullable=True),
    sa.Column('expiration_based_on', sa.String(length=128), nullable=True),
    sa.Column('amount_received', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('amount_received_unit_id', sa.UUID(), nullable=True),
    sa.Column('chemical_and_container_weight', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('chemical_and_container_weight_unit_id', sa.UUID(), nullable=True),
    sa.Column('chemical_concentration', sa.String(length=128), nullable=True),
    sa.Column('test_article_concentration', sa.String(length=128), nullable=True),
    sa.Column('balance_used', sa.String(length=128), nullable=True),
    sa.Column('physical_characterization', sa.Text(), nullable=True),
    sa.Column('final_disposition', sa.Date(), nullable=True),
    sa.Column('fate_id', sa.UUID(), nullable=True),
    sa.Column('storage_condition_id', sa.UUID(), nullable=True),
    sa.Column('storage_location_id', sa.UUID(), nullable=True),
    sa.Column('receipt_condition_id', sa.UUID(), nullable=True),
    sa.Column('container_id', sa.UUID(), nullable=True),
    sa.Column('container_description', sa.String(length=255), nullable=True),
    sa.Column('comments', sa.Text(), nullable=True),
    sa.Column('is_exclude_from_mss', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('hazardous_to_health', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('seriously_harmful', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('environmentally_hazardous', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('corrosive', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('flammable', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('gas_under_pressure', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('explosive', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('oxidizing', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('toxic', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('radioactive', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('drug', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('drug_precursor', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('controlled_substance', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('amount_received IS NULL OR amount_received >= 0', name='ck_chem_chemical_amount_received_non_negative'),
    sa.CheckConstraint('barcode_print_size BETWEEN 1 AND 100', name='ck_chem_chemical_print_size_range'),
    sa.CheckConstraint('expiration_date IS NULL OR date_received IS NULL OR date_received <= expiration_date', name='ck_chem_chemical_received_before_expiry'),
    sa.ForeignKeyConstraint(['amount_received_unit_id'], ['st_reference_value.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['chemical_and_container_weight_unit_id'], ['st_reference_value.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['client_id'], ['partners.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['container_id'], ['chem_container.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['fate_id'], ['chem_fate.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['manufacturer_id'], ['partners.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['receipt_condition_id'], ['chem_receipt_condition.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['storage_condition_id'], ['chem_storage_condition.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['storage_location_id'], ['st_reference_value.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'barcode', name='uq_chem_chemical_barcode'),
    sa.UniqueConstraint('company_id', 'chemical_number', name='uq_chem_chemical_number')
    )
    op.create_index(op.f('ix_chem_chemical_company_id'), 'chem_chemical', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_chemical_id'), 'chem_chemical', ['id'], unique=False)
    op.create_index(op.f('ix_chem_chemical_name'), 'chem_chemical', ['name'], unique=False)
    op.create_table('chem_chemical_storage_option',
    sa.Column('chemical_id', sa.UUID(), nullable=False),
    sa.Column('option_id', sa.UUID(), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['chemical_id'], ['chem_chemical.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['option_id'], ['chem_storage_option.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chemical_id', 'option_id', name='uq_chem_chemical_storage_option')
    )
    op.create_index(op.f('ix_chem_chemical_storage_option_company_id'), 'chem_chemical_storage_option', ['company_id'], unique=False)
    op.create_index(op.f('ix_chem_chemical_storage_option_id'), 'chem_chemical_storage_option', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_chem_chemical_storage_option_id'), table_name='chem_chemical_storage_option')
    op.drop_index(op.f('ix_chem_chemical_storage_option_company_id'), table_name='chem_chemical_storage_option')
    op.drop_table('chem_chemical_storage_option')
    op.drop_index(op.f('ix_chem_chemical_name'), table_name='chem_chemical')
    op.drop_index(op.f('ix_chem_chemical_id'), table_name='chem_chemical')
    op.drop_index(op.f('ix_chem_chemical_company_id'), table_name='chem_chemical')
    op.drop_table('chem_chemical')
    op.drop_index(op.f('ix_chem_storage_option_id'), table_name='chem_storage_option')
    op.drop_index(op.f('ix_chem_storage_option_company_id'), table_name='chem_storage_option')
    op.drop_table('chem_storage_option')
    op.drop_index(op.f('ix_chem_storage_condition_id'), table_name='chem_storage_condition')
    op.drop_index(op.f('ix_chem_storage_condition_company_id'), table_name='chem_storage_condition')
    op.drop_table('chem_storage_condition')
    op.drop_index(op.f('ix_chem_receipt_condition_id'), table_name='chem_receipt_condition')
    op.drop_index(op.f('ix_chem_receipt_condition_company_id'), table_name='chem_receipt_condition')
    op.drop_table('chem_receipt_condition')
    op.drop_index(op.f('ix_chem_number_counters_id'), table_name='chem_number_counters')
    op.drop_index(op.f('ix_chem_number_counters_company_id'), table_name='chem_number_counters')
    op.drop_table('chem_number_counters')
    op.drop_index(op.f('ix_chem_fate_id'), table_name='chem_fate')
    op.drop_index(op.f('ix_chem_fate_company_id'), table_name='chem_fate')
    op.drop_table('chem_fate')
    op.drop_index(op.f('ix_chem_container_id'), table_name='chem_container')
    op.drop_index(op.f('ix_chem_container_company_id'), table_name='chem_container')
    op.drop_table('chem_container')
