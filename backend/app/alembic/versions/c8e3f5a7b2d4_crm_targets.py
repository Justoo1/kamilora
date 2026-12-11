"""crm — monthly targets per salesperson (CRM rebuild, stage R)

Revision ID: c8e3f5a7b2d4
Revises: 3915577ff612
Create Date: 2026-10-13

Decision 6: of Odoo's four target notions one survives — an amount per
salesperson per month that the dashboard compares with what they won.
Hand-authored; nothing is seeded. Re-parented from ``b7d2e4f6a1c3`` onto the
merge revision ``3915577ff612`` after develop joined the CRM and login-OTP
chains while this stage was in flight (2026-10-13); it had only ever run on
the dev database, which was stepped back first.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c8e3f5a7b2d4"
down_revision: str | Sequence[str] | None = "3915577ff612"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crm_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.UniqueConstraint(
            "company_id", "user_id", "month", name="uq_crm_target_user_month"
        ),
        sa.CheckConstraint("amount >= 0", name="ck_crm_targets_amount_nonneg"),
    )
    op.create_index("ix_crm_targets_id", "crm_targets", ["id"])
    op.create_index("ix_crm_targets_company_id", "crm_targets", ["company_id"])


def downgrade() -> None:
    op.drop_table("crm_targets")
