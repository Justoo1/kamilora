"""hr curriculum tables

Revision ID: dc3021dccfcd
Revises: 7fcb8dcfc42d
Create Date: 2026-06-08 18:07:49.856243

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'dc3021dccfcd'
down_revision: Union[str, Sequence[str], None] = '7fcb8dcfc42d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE: the spurious invoices / tax_groups / taxes index ops that autogenerate
    # injects (pre-existing accounting model/DB drift, unrelated to HR) were stripped.
    # The `approval_state` enum already exists (created by the hands-on migration
    # 7e187b5d491e), so create_type=False reuses it instead of re-creating.
    op.create_table('hr_curriculum_records',
    sa.Column('employee_id', sa.UUID(), nullable=False),
    sa.Column('skill_id', sa.UUID(), nullable=False),
    sa.Column('trainer_id', sa.UUID(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('state_perform', postgresql.ENUM('submitted', 'approved', 'rejected', name='approval_state', create_type=False), nullable=False),
    sa.Column('date_signed_perform', sa.Date(), nullable=True),
    sa.Column('approver_perform_id', sa.UUID(), nullable=True),
    sa.Column('state_train', postgresql.ENUM('submitted', 'approved', 'rejected', name='approval_state', create_type=False), nullable=False),
    sa.Column('date_signed_train', sa.Date(), nullable=True),
    sa.Column('approver_train_id', sa.UUID(), nullable=True),
    sa.Column('sent', sa.Boolean(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['approver_perform_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['approver_train_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['skill_id'], ['hr_training_skills.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['trainer_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'employee_id', 'skill_id', name='uq_curriculum_employee_skill')
    )
    op.create_index('ix_curriculum_company_employee', 'hr_curriculum_records', ['company_id', 'employee_id'], unique=False)
    op.create_index(op.f('ix_hr_curriculum_records_company_id'), 'hr_curriculum_records', ['company_id'], unique=False)
    op.create_index(op.f('ix_hr_curriculum_records_employee_id'), 'hr_curriculum_records', ['employee_id'], unique=False)
    op.create_index(op.f('ix_hr_curriculum_records_id'), 'hr_curriculum_records', ['id'], unique=False)
    op.create_table('hr_curriculum_sessions',
    sa.Column('curriculum_record_id', sa.UUID(), nullable=False),
    sa.Column('session_date', sa.Date(), nullable=True),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['curriculum_record_id'], ['hr_curriculum_records.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hr_curriculum_sessions_company_id'), 'hr_curriculum_sessions', ['company_id'], unique=False)
    op.create_index(op.f('ix_hr_curriculum_sessions_curriculum_record_id'), 'hr_curriculum_sessions', ['curriculum_record_id'], unique=False)
    op.create_index(op.f('ix_hr_curriculum_sessions_id'), 'hr_curriculum_sessions', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # `approval_state` is intentionally NOT dropped — other tables still use it.
    op.drop_index(op.f('ix_hr_curriculum_sessions_id'), table_name='hr_curriculum_sessions')
    op.drop_index(op.f('ix_hr_curriculum_sessions_curriculum_record_id'), table_name='hr_curriculum_sessions')
    op.drop_index(op.f('ix_hr_curriculum_sessions_company_id'), table_name='hr_curriculum_sessions')
    op.drop_table('hr_curriculum_sessions')
    op.drop_index(op.f('ix_hr_curriculum_records_id'), table_name='hr_curriculum_records')
    op.drop_index(op.f('ix_hr_curriculum_records_employee_id'), table_name='hr_curriculum_records')
    op.drop_index(op.f('ix_hr_curriculum_records_company_id'), table_name='hr_curriculum_records')
    op.drop_index('ix_curriculum_company_employee', table_name='hr_curriculum_records')
    op.drop_table('hr_curriculum_records')
    # ### end Alembic commands ###
