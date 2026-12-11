"""hr_add_employee_leaves

Revision ID: 9185756bd022
Revises: 993a10445e65
Create Date: 2026-09-02 15:11:08.635839

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9185756bd022'
down_revision: Union[str, Sequence[str], None] = '993a10445e65'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('hr_employee_leaves',
    sa.Column('employee_id', sa.UUID(), nullable=False),
    sa.Column('leave_type', sa.String(length=64), nullable=True),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=False),
    sa.Column('status', sa.Enum('pending', 'approved', 'rejected', 'cancelled', name='hr_leave_status'), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('end_date >= start_date', name='ck_hr_employee_leaves_end_after_start'),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hr_employee_leaves_company_employee_status', 'hr_employee_leaves', ['company_id', 'employee_id', 'status'], unique=False)
    op.create_index(op.f('ix_hr_employee_leaves_company_id'), 'hr_employee_leaves', ['company_id'], unique=False)
    op.create_index(op.f('ix_hr_employee_leaves_employee_id'), 'hr_employee_leaves', ['employee_id'], unique=False)
    op.create_index(op.f('ix_hr_employee_leaves_id'), 'hr_employee_leaves', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_hr_employee_leaves_id'), table_name='hr_employee_leaves')
    op.drop_index(op.f('ix_hr_employee_leaves_employee_id'), table_name='hr_employee_leaves')
    op.drop_index(op.f('ix_hr_employee_leaves_company_id'), table_name='hr_employee_leaves')
    op.drop_index('ix_hr_employee_leaves_company_employee_status', table_name='hr_employee_leaves')
    op.drop_table('hr_employee_leaves')

    sa.Enum(name='hr_leave_status').drop(op.get_bind(), checkfirst=True)
