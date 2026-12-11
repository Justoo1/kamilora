"""add hr_settings (company-wide equal opportunity statement)

Revision ID: 62345ecbcc1c
Revises: k8e3f5a7b9c2
Create Date: 2026-10-27 15:18:43.861163

Hand-stripped to hr_settings: autogenerate also picked up unrelated drift in
other modules, which is not this migration's to change.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "62345ecbcc1c"
down_revision: Union[str, Sequence[str], None] = "k8e3f5a7b9c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "hr_settings",
        sa.Column("equal_opportunity_statement", sa.Text(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_hr_settings_company"),
    )
    op.create_index(
        op.f("ix_hr_settings_company_id"), "hr_settings", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_hr_settings_id"), "hr_settings", ["id"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_hr_settings_id"), table_name="hr_settings")
    op.drop_index(op.f("ix_hr_settings_company_id"), table_name="hr_settings")
    op.drop_table("hr_settings")
