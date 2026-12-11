"""Refurnish: drop currency tables + retire currency RBAC groups (default USD).

Reverses the standalone currency module (c1a2b3d4e5f6). Odoo keeps res.currency
in `base`, not in `product`; the platform is now single-currency (USD default).
The CHAR(3) `currency` columns on products/pricelists/supplierinfo/partners/etc
STAY (default 'USD') — only the currency master + rate tables and the FX service
are gone. Also deletes the orphaned `currency` security groups (Currency
Admin/Manager/User); boot-sync no longer recreates them (APP_PERMISSIONS gone).

Downgrade recreates currencies + currency_rates exactly as c1a2b3d4e5f6 did; the
RBAC deletion is irreversible dead data (mirrors c2e5f1a9b3d7).

Revision ID: c3d4e5f6a7b8
Revises: b1c2d3e4f5a6
Create Date: 2026-07-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c3d4e5f6a7b8"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # currency_rates FKs currencies (ON DELETE CASCADE) — drop it first.
    op.drop_table("currency_rates")
    op.drop_table("currencies")

    # Retire the orphaned currency RBAC groups (user_groups cascade-delete).
    op.execute("DELETE FROM security_groups WHERE app_name = 'currency'")


def downgrade() -> None:
    op.create_table(
        "currencies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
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

    op.create_table(
        "currency_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Column(
            "currency_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("currencies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("rate", sa.Numeric(18, 6), nullable=False),
        sa.UniqueConstraint(
            "company_id", "currency_id", "date", name="uq_currency_rate_per_day"
        ),
    )
    op.create_index("ix_currency_rates_company_id", "currency_rates", ["company_id"])
    op.create_index("ix_currency_rates_currency_id", "currency_rates", ["currency_id"])
    op.create_index(
        "ix_currency_rates_lookup",
        "currency_rates",
        ["company_id", "currency_id", "date"],
    )
