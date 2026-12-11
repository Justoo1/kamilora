"""add_hr_tables

Revision ID: 6564ab2ab066
Revises: c6889bf653ae
Create Date: 2026-04-29 12:33:09.225261

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6564ab2ab066'
down_revision: Union[str, Sequence[str], None] = '269515be76df'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Phase 1: departments — manager_id column created without FK constraint.
    # The FK to employees is deferred to after employees is created (Phase 3).
    op.create_table('departments',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('manager_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_departments_company_id'), 'departments', ['company_id'], unique=False)
    op.create_index(op.f('ix_departments_id'), 'departments', ['id'], unique=False)
    op.create_index(op.f('ix_departments_name'), 'departments', ['name'], unique=False)

    # Phase 2: job_positions — safe to add FK to departments now.
    op.create_table('job_positions',
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('department_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_job_positions_company_id'), 'job_positions', ['company_id'], unique=False)
    op.create_index(op.f('ix_job_positions_id'), 'job_positions', ['id'], unique=False)
    op.create_index(op.f('ix_job_positions_name'), 'job_positions', ['name'], unique=False)

    # Phase 3: employees — all FKs safe now; departments and job_positions exist.
    op.create_table('employees',
    sa.Column('first_name', sa.String(length=128), nullable=False),
    sa.Column('last_name', sa.String(length=128), nullable=False),
    sa.Column('employee_number', sa.String(length=64), nullable=True),
    sa.Column('employment_type', sa.Enum('full_time', 'part_time', 'contractor', 'intern', name='employment_type'), nullable=False),
    sa.Column('status', sa.Enum('active', 'inactive', 'on_leave', name='employee_status'), nullable=False),
    sa.Column('department_id', sa.UUID(), nullable=True),
    sa.Column('job_position_id', sa.UUID(), nullable=True),
    sa.Column('manager_id', sa.UUID(), nullable=True),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('partner_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['department_id'], ['departments.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['job_position_id'], ['job_positions.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['manager_id'], ['employees.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['partner_id'], ['partners.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'employee_number', name='uq_employee_number_per_company'),
    sa.UniqueConstraint('user_id', name='uq_employee_user_id')
    )
    op.create_index('ix_employees_company_department', 'employees', ['company_id', 'department_id'], unique=False)
    op.create_index(op.f('ix_employees_company_id'), 'employees', ['company_id'], unique=False)
    op.create_index('ix_employees_company_status', 'employees', ['company_id', 'status'], unique=False)
    op.create_index(op.f('ix_employees_id'), 'employees', ['id'], unique=False)

    # Phase 4: deferred FK — employees now exists, safe to add departments.manager_id → employees.id.
    op.create_foreign_key(
        'fk_departments_manager_id',
        'departments', 'employees',
        ['manager_id'], ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Drop deferred FK first (added last in upgrade).
    op.drop_constraint('fk_departments_manager_id', 'departments', type_='foreignkey')

    op.drop_index(op.f('ix_employees_id'), table_name='employees')
    op.drop_index('ix_employees_company_status', table_name='employees')
    op.drop_index(op.f('ix_employees_company_id'), table_name='employees')
    op.drop_index('ix_employees_company_department', table_name='employees')
    op.drop_table('employees')

    op.drop_index(op.f('ix_job_positions_name'), table_name='job_positions')
    op.drop_index(op.f('ix_job_positions_id'), table_name='job_positions')
    op.drop_index(op.f('ix_job_positions_company_id'), table_name='job_positions')
    op.drop_table('job_positions')

    op.drop_index(op.f('ix_departments_name'), table_name='departments')
    op.drop_index(op.f('ix_departments_id'), table_name='departments')
    op.drop_index(op.f('ix_departments_company_id'), table_name='departments')
    op.drop_table('departments')

    sa.Enum(name='employee_status').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='employment_type').drop(op.get_bind(), checkfirst=True)
