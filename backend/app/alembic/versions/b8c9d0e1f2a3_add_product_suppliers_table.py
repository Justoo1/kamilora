"""add product_suppliers table

PROD-211a (§4.11): vendor pricelist lines, Odoo `name` renamed to
`partner_id` (D-16). Variant FK is CASCADE (owned config — documented
deviation from Odoo's SET NULL, which would silently retarget the line to
all variants).

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-07-16 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_suppliers",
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
            "partner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("product_name", sa.String(255), nullable=True),
        sa.Column("product_code", sa.String(64), nullable=True),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="1"),
        sa.Column("min_qty", sa.Numeric(18, 6), nullable=False, server_default="0"),
        sa.Column("price", sa.Numeric(18, 6), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("date_start", sa.Date, nullable=True),
        sa.Column("date_end", sa.Date, nullable=True),
        sa.Column(
            "product_tmpl_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("delay", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_index(
        "ix_product_suppliers_company_id", "product_suppliers", ["company_id"]
    )
    op.create_index(
        "ix_product_suppliers_partner_id", "product_suppliers", ["partner_id"]
    )
    op.create_index(
        "ix_product_suppliers_product_tmpl_id",
        "product_suppliers",
        ["product_tmpl_id"],
    )


def downgrade() -> None:
    op.drop_table("product_suppliers")
