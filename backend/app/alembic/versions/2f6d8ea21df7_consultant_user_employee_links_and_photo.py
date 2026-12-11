"""consultant user/employee links and photo

Revision ID: 2f6d8ea21df7
Revises: 62345ecbcc1c
Create Date: 2026-10-28 12:00:00.000000

Hand-stripped to consultants: autogenerate also picked up unrelated drift in
other modules, which is not this migration's to change.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "2f6d8ea21df7"
down_revision: Union[str, Sequence[str], None] = "62345ecbcc1c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("consultants", sa.Column("user_id", sa.UUID(), nullable=True))
    op.add_column("consultants", sa.Column("employee_id", sa.UUID(), nullable=True))
    op.add_column(
        "consultants", sa.Column("photo_upload", sa.String(length=2048), nullable=True)
    )
    op.create_index(
        op.f("ix_consultants_user_id"), "consultants", ["user_id"], unique=False
    )
    op.create_index(
        op.f("ix_consultants_employee_id"), "consultants", ["employee_id"], unique=False
    )
    op.create_foreign_key(
        "fk_consultants_user_id_users",
        "consultants",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_consultants_employee_id_employees",
        "consultants",
        "employees",
        ["employee_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "fk_consultants_employee_id_employees", "consultants", type_="foreignkey"
    )
    op.drop_constraint("fk_consultants_user_id_users", "consultants", type_="foreignkey")
    op.drop_index(op.f("ix_consultants_employee_id"), table_name="consultants")
    op.drop_index(op.f("ix_consultants_user_id"), table_name="consultants")
    op.drop_column("consultants", "photo_upload")
    op.drop_column("consultants", "employee_id")
    op.drop_column("consultants", "user_id")
