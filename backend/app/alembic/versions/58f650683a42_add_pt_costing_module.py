"""add pt_costing module

Revision ID: 58f650683a42
Revises: 68a4a0b65034
Create Date: 2026-10-07 13:52:51.115039

Autogenerate bundled in a large amount of pre-existing drift unrelated to
this change (index renames, type changes, an unrelated table drop, and a
few unrelated column alterations) — the same situation every other
migration in this history that touches a table autogenerate also wants to
"fix" has hit. Hand-trimmed to just this module's own tables, in dependency
order (the plain catalogue lists and settings first, then `cost_estimates`,
then the line tables that FK into it), plus the one column this module adds
to `products.product_templates` (`use_in_quotation` — see that model's own
docstring note).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '58f650683a42'
down_revision: Union[str, Sequence[str], None] = '68a4a0b65034'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('cost_types',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_pk', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_cost_type_name')
    )
    op.create_index(op.f('ix_cost_types_company_id'), 'cost_types', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_types_id'), 'cost_types', ['id'], unique=False)
    op.create_table('pk_expenses',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('cost', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pk_expenses_company_id'), 'pk_expenses', ['company_id'], unique=False)
    op.create_index(op.f('ix_pk_expenses_id'), 'pk_expenses', ['id'], unique=False)
    op.create_table('pk_models',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('cost', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pk_models_company_id'), 'pk_models', ['company_id'], unique=False)
    op.create_index(op.f('ix_pk_models_id'), 'pk_models', ['id'], unique=False)
    op.create_table('pk_productions',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('labor_rate', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('est_hours', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pk_productions_company_id'), 'pk_productions', ['company_id'], unique=False)
    op.create_index(op.f('ix_pk_productions_id'), 'pk_productions', ['id'], unique=False)
    op.create_table('pk_samples',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('time', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pk_samples_company_id'), 'pk_samples', ['company_id'], unique=False)
    op.create_index(op.f('ix_pk_samples_id'), 'pk_samples', ['id'], unique=False)
    op.create_table('pt_costing_settings',
    sa.Column('cost_per_man_hour', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('margin_percentage', sa.Numeric(precision=7, scale=4), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_pt_costing_settings_company_id'), 'pt_costing_settings', ['company_id'], unique=False)
    op.create_index(op.f('ix_pt_costing_settings_id'), 'pt_costing_settings', ['id'], unique=False)
    op.create_table('task_phases',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_task_phase_name')
    )
    op.create_index(op.f('ix_task_phases_company_id'), 'task_phases', ['company_id'], unique=False)
    op.create_index(op.f('ix_task_phases_id'), 'task_phases', ['id'], unique=False)
    op.create_table('cost_tasks',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('phase_id', sa.UUID(), nullable=False),
    sa.Column('work_code', sa.String(length=64), nullable=True),
    sa.Column('is_default', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['phase_id'], ['task_phases.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_tasks_company_id'), 'cost_tasks', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_tasks_id'), 'cost_tasks', ['id'], unique=False)
    op.create_table('direct_costs',
    sa.Column('product_id', sa.UUID(), nullable=True),
    sa.Column('category_id', sa.UUID(), nullable=True),
    sa.Column('cost_kind', sa.Enum('product', 'consumable', 'service', 'animal', 'study', 'courier', name='pt_cost_kind'), nullable=False),
    sa.Column('cost', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_default', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['category_id'], ['product_categories.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['product_id'], ['product_variants.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'product_id', name='uq_direct_cost_product')
    )
    op.create_index(op.f('ix_direct_costs_company_id'), 'direct_costs', ['company_id'], unique=False)
    op.create_index(op.f('ix_direct_costs_id'), 'direct_costs', ['id'], unique=False)
    op.create_table('cost_estimates',
    sa.Column('name', sa.String(length=32), nullable=False),
    sa.Column('unrevisioned_name', sa.String(length=32), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('comments', sa.Text(), nullable=True),
    sa.Column('partner_id', sa.UUID(), nullable=True),
    sa.Column('cost_type_id', sa.UUID(), nullable=False),
    sa.Column('quotation_product_id', sa.UUID(), nullable=False),
    sa.Column('rel_product_id', sa.UUID(), nullable=True),
    sa.Column('rel_sale_order_id', sa.UUID(), nullable=True),
    sa.Column('state', sa.Enum('draft', 'locked', 'cancel', name='pt_cost_estimate_state'), nullable=False),
    sa.Column('is_generated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_quoted', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('revised', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_revised', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('revision_number', sa.Integer(), server_default='0', nullable=False),
    sa.Column('revised_date', sa.DateTime(timezone=True), nullable=True),
    sa.Column('parent_id', sa.UUID(), nullable=True),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('man_hour_rate', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('margin_percentage', sa.Numeric(precision=7, scale=4), nullable=False),
    sa.Column('adj_percentage', sa.Numeric(precision=7, scale=4), server_default='0', nullable=False),
    sa.Column('profit_margin', sa.Numeric(precision=7, scale=4), nullable=True),
    sa.Column('pk', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_type_id'], ['cost_types.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['parent_id'], ['cost_estimates.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['partner_id'], ['partners.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['quotation_product_id'], ['product_variants.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['rel_product_id'], ['product_variants.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['rel_sale_order_id'], ['sale_orders.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'name', name='uq_cost_estimate_name')
    )
    op.create_index(op.f('ix_cost_estimates_company_id'), 'cost_estimates', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_estimates_id'), 'cost_estimates', ['id'], unique=False)
    op.create_index(op.f('ix_cost_estimates_name'), 'cost_estimates', ['name'], unique=False)
    op.create_index('ix_cost_estimates_parent_id', 'cost_estimates', ['parent_id'], unique=False)
    op.create_index('ix_cost_estimates_state', 'cost_estimates', ['state'], unique=False)
    op.create_table('cost_direct_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('sequence', sa.Integer(), server_default='10', nullable=False),
    sa.Column('display_type', sa.Enum('section', 'note', name='pt_line_display_type'), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=True),
    sa.Column('direct_cost_id', sa.UUID(), nullable=True),
    sa.Column('units', sa.Integer(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['direct_cost_id'], ['direct_costs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('cost_estimate_id', 'direct_cost_id', name='uq_cost_direct_line_item')
    )
    op.create_index(op.f('ix_cost_direct_lines_company_id'), 'cost_direct_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_direct_lines_id'), 'cost_direct_lines', ['id'], unique=False)
    op.create_table('cost_pk_expense_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('expense_id', sa.UUID(), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('units', sa.Integer(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['expense_id'], ['pk_expenses.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_pk_expense_lines_company_id'), 'cost_pk_expense_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_pk_expense_lines_id'), 'cost_pk_expense_lines', ['id'], unique=False)
    op.create_table('cost_pk_model_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('model_id', sa.UUID(), nullable=True),
    sa.Column('cost_per_animal', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('num_animals', sa.Integer(), nullable=True),
    sa.Column('num_spares', sa.Integer(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['model_id'], ['pk_models.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_pk_model_lines_company_id'), 'cost_pk_model_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_pk_model_lines_id'), 'cost_pk_model_lines', ['id'], unique=False)
    op.create_table('cost_pk_production_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('production_id', sa.UUID(), nullable=True),
    sa.Column('est_hours', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('labor_rate', sa.Numeric(precision=16, scale=4), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['production_id'], ['pk_productions.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_pk_production_lines_company_id'), 'cost_pk_production_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_pk_production_lines_id'), 'cost_pk_production_lines', ['id'], unique=False)
    op.create_table('cost_pk_sample_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('sample_id', sa.UUID(), nullable=False),
    sa.Column('num_samples', sa.Integer(), nullable=True),
    sa.Column('time_per_sample', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sample_id'], ['pk_samples.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_pk_sample_lines_company_id'), 'cost_pk_sample_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_pk_sample_lines_id'), 'cost_pk_sample_lines', ['id'], unique=False)
    op.create_table('cost_task_lines',
    sa.Column('cost_estimate_id', sa.UUID(), nullable=False),
    sa.Column('sequence', sa.Integer(), server_default='10', nullable=False),
    sa.Column('display_type', sa.Enum('section', 'note', name='pt_line_display_type'), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=True),
    sa.Column('phase_id', sa.UUID(), nullable=True),
    sa.Column('task_id', sa.UUID(), nullable=True),
    sa.Column('repeat', sa.Integer(), nullable=True),
    sa.Column('hour_per_repeat', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('num_of_workers', sa.Integer(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['cost_estimate_id'], ['cost_estimates.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['phase_id'], ['task_phases.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['task_id'], ['cost_tasks.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cost_task_lines_company_id'), 'cost_task_lines', ['company_id'], unique=False)
    op.create_index(op.f('ix_cost_task_lines_id'), 'cost_task_lines', ['id'], unique=False)
    op.add_column('product_templates', sa.Column('use_in_quotation', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('product_templates', 'use_in_quotation')
    op.drop_index(op.f('ix_cost_task_lines_id'), table_name='cost_task_lines')
    op.drop_index(op.f('ix_cost_task_lines_company_id'), table_name='cost_task_lines')
    op.drop_table('cost_task_lines')
    op.drop_index(op.f('ix_cost_pk_sample_lines_id'), table_name='cost_pk_sample_lines')
    op.drop_index(op.f('ix_cost_pk_sample_lines_company_id'), table_name='cost_pk_sample_lines')
    op.drop_table('cost_pk_sample_lines')
    op.drop_index(op.f('ix_cost_pk_production_lines_id'), table_name='cost_pk_production_lines')
    op.drop_index(op.f('ix_cost_pk_production_lines_company_id'), table_name='cost_pk_production_lines')
    op.drop_table('cost_pk_production_lines')
    op.drop_index(op.f('ix_cost_pk_model_lines_id'), table_name='cost_pk_model_lines')
    op.drop_index(op.f('ix_cost_pk_model_lines_company_id'), table_name='cost_pk_model_lines')
    op.drop_table('cost_pk_model_lines')
    op.drop_index(op.f('ix_cost_pk_expense_lines_id'), table_name='cost_pk_expense_lines')
    op.drop_index(op.f('ix_cost_pk_expense_lines_company_id'), table_name='cost_pk_expense_lines')
    op.drop_table('cost_pk_expense_lines')
    op.drop_index(op.f('ix_cost_direct_lines_id'), table_name='cost_direct_lines')
    op.drop_index(op.f('ix_cost_direct_lines_company_id'), table_name='cost_direct_lines')
    op.drop_table('cost_direct_lines')
    op.drop_index('ix_cost_estimates_state', table_name='cost_estimates')
    op.drop_index('ix_cost_estimates_parent_id', table_name='cost_estimates')
    op.drop_index(op.f('ix_cost_estimates_name'), table_name='cost_estimates')
    op.drop_index(op.f('ix_cost_estimates_id'), table_name='cost_estimates')
    op.drop_index(op.f('ix_cost_estimates_company_id'), table_name='cost_estimates')
    op.drop_table('cost_estimates')
    op.drop_index(op.f('ix_direct_costs_id'), table_name='direct_costs')
    op.drop_index(op.f('ix_direct_costs_company_id'), table_name='direct_costs')
    op.drop_table('direct_costs')
    op.drop_index(op.f('ix_cost_tasks_id'), table_name='cost_tasks')
    op.drop_index(op.f('ix_cost_tasks_company_id'), table_name='cost_tasks')
    op.drop_table('cost_tasks')
    op.drop_index(op.f('ix_task_phases_id'), table_name='task_phases')
    op.drop_index(op.f('ix_task_phases_company_id'), table_name='task_phases')
    op.drop_table('task_phases')
    op.drop_index(op.f('ix_pt_costing_settings_id'), table_name='pt_costing_settings')
    op.drop_index(op.f('ix_pt_costing_settings_company_id'), table_name='pt_costing_settings')
    op.drop_table('pt_costing_settings')
    op.drop_index(op.f('ix_pk_samples_id'), table_name='pk_samples')
    op.drop_index(op.f('ix_pk_samples_company_id'), table_name='pk_samples')
    op.drop_table('pk_samples')
    op.drop_index(op.f('ix_pk_productions_id'), table_name='pk_productions')
    op.drop_index(op.f('ix_pk_productions_company_id'), table_name='pk_productions')
    op.drop_table('pk_productions')
    op.drop_index(op.f('ix_pk_models_id'), table_name='pk_models')
    op.drop_index(op.f('ix_pk_models_company_id'), table_name='pk_models')
    op.drop_table('pk_models')
    op.drop_index(op.f('ix_pk_expenses_id'), table_name='pk_expenses')
    op.drop_index(op.f('ix_pk_expenses_company_id'), table_name='pk_expenses')
    op.drop_table('pk_expenses')
    op.drop_index(op.f('ix_cost_types_id'), table_name='cost_types')
    op.drop_index(op.f('ix_cost_types_company_id'), table_name='cost_types')
    op.drop_table('cost_types')
