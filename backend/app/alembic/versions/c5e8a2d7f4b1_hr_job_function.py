"""hr job function

Revision ID: c5e8a2d7f4b1
Revises: b3d9f1a6c2e4
Create Date: 2026-11-02

An employee's job function and job function manager — a functional reporting
line separate from their manager — and the saved layout of the org chart's
Job Function view. Ported from the legacy Odoo organizational-chart addon
(hr.employee.job_function / job_manager, chart.data.job_data).
"""

import sqlalchemy as sa
from alembic import op

revision = "c5e8a2d7f4b1"
down_revision = "b3d9f1a6c2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "employees", sa.Column("job_function", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "employees", sa.Column("job_function_manager_id", sa.UUID(), nullable=True)
    )
    op.create_foreign_key(
        "employees_job_function_manager_id_fkey",
        "employees",
        "employees",
        ["job_function_manager_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("hr_org_chart_data", sa.Column("job_data", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("hr_org_chart_data", "job_data")
    op.drop_constraint(
        "employees_job_function_manager_id_fkey", "employees", type_="foreignkey"
    )
    op.drop_column("employees", "job_function_manager_id")
    op.drop_column("employees", "job_function")
