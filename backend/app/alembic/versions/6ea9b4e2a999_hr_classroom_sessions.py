"""hr classroom sessions

Revision ID: 6ea9b4e2a999
Revises: 4f065d74b05e
Create Date: 2026-06-08 13:35:52.288876

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '6ea9b4e2a999'
down_revision: Union[str, Sequence[str], None] = '4f065d74b05e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE: the spurious invoices / tax_groups / taxes index ops that autogenerate
    # injects (pre-existing accounting model/DB drift, unrelated to HR) were stripped.
    # The `approval_state` enum already exists in the DB (created by the hands-on
    # migration 7e187b5d491e), so create_type=False reuses it instead of re-creating.
    op.create_table('hr_classroom_sessions',
    sa.Column('employee_id', sa.UUID(), nullable=False),
    sa.Column('training_id', sa.UUID(), nullable=False),
    sa.Column('date_attended', sa.Date(), nullable=True),
    sa.Column('trainer_name', sa.String(length=255), nullable=True),
    sa.Column('state', postgresql.ENUM('submitted', 'approved', 'rejected', name='approval_state', create_type=False), nullable=False),
    sa.Column('reviewer_id', sa.UUID(), nullable=True),
    sa.Column('company_id', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['training_id'], ['hr_trainings.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_classroom_company_employee', 'hr_classroom_sessions', ['company_id', 'employee_id'], unique=False)
    op.create_index(op.f('ix_hr_classroom_sessions_company_id'), 'hr_classroom_sessions', ['company_id'], unique=False)
    op.create_index(op.f('ix_hr_classroom_sessions_employee_id'), 'hr_classroom_sessions', ['employee_id'], unique=False)
    op.create_index(op.f('ix_hr_classroom_sessions_id'), 'hr_classroom_sessions', ['id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # `approval_state` is intentionally NOT dropped here — the hands-on tables still
    # use it; it is owned by migration 7e187b5d491e.
    op.drop_index(op.f('ix_hr_classroom_sessions_id'), table_name='hr_classroom_sessions')
    op.drop_index(op.f('ix_hr_classroom_sessions_employee_id'), table_name='hr_classroom_sessions')
    op.drop_index(op.f('ix_hr_classroom_sessions_company_id'), table_name='hr_classroom_sessions')
    op.drop_index('ix_classroom_company_employee', table_name='hr_classroom_sessions')
    op.drop_table('hr_classroom_sessions')
