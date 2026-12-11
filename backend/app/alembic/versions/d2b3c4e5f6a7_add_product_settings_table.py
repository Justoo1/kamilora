"""add product_settings table

Revision ID: d2b3c4e5f6a7
Revises: c1a2b3d4e5f6
Create Date: 2026-07-14 01:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d2b3c4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "c1a2b3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("variants_enabled", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("packaging_enabled", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("pricelists_enabled", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("discount_per_line_enabled", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("pricelist_mode", sa.String(20), nullable=False, server_default="basic"),
        sa.Column("weight_in_lbs", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("volume_in_cubic_feet", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("digits_product_price", sa.Integer, nullable=False, server_default="2"),
        sa.Column("digits_discount", sa.Integer, nullable=False, server_default="2"),
        sa.Column("digits_stock_weight", sa.Integer, nullable=False, server_default="2"),
        sa.Column("digits_volume", sa.Integer, nullable=False, server_default="2"),
        sa.Column("digits_product_uom", sa.Integer, nullable=False, server_default="2"),
        sa.UniqueConstraint("company_id", name="uq_product_settings_per_company"),
    )
    op.create_index("ix_product_settings_company_id", "product_settings", ["company_id"])


def downgrade() -> None:
    op.drop_table("product_settings")
