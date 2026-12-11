"""add currency tables

Revision ID: c1a2b3d4e5f6
Revises: db8e2f3c4a5b
Create Date: 2026-07-14 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c1a2b3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "db8e2f3c4a5b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # currencies
    op.create_table(
        "currencies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("code", sa.String(3), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("decimal_places", sa.Integer, nullable=False, server_default="2"),
        sa.Column("rounding", sa.Numeric(18, 6), nullable=False, server_default="0.01"),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.UniqueConstraint("company_id", "code", name="uq_currency_code_per_company"),
    )
    op.create_index("ix_currencies_company_id", "currencies", ["company_id"])
    op.create_index("ix_currencies_active", "currencies", ["active"])

    # currency_rates
    op.create_table(
        "currency_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("currency_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("currencies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("rate", sa.Numeric(18, 6), nullable=False),
        sa.UniqueConstraint("company_id", "currency_id", "date", name="uq_currency_rate_per_day"),
    )
    op.create_index("ix_currency_rates_company_id", "currency_rates", ["company_id"])
    op.create_index("ix_currency_rates_currency_id", "currency_rates", ["currency_id"])
    op.create_index("ix_currency_rates_lookup", "currency_rates", ["company_id", "currency_id", "date"])


def downgrade() -> None:
    op.drop_table("currency_rates")
    op.drop_table("currencies")
