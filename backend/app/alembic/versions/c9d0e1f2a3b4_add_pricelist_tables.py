"""add pricelist tables

PROD-301a (§4.12/§4.13): `pricelists`, `pricelist_items`, and the per-country
m2m `pricelist_countries` (D-15). The item `_order` (applied_on ASC =
most-specific-first) relies on the enum being DECLARED in ascending order.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-07-17 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

discount_policy_enum = postgresql.ENUM(
    "with_discount",
    "without_discount",
    name="pricelist_discount_policy_enum",
    create_type=False,
)
applied_on_enum = postgresql.ENUM(
    "0_product_variant",
    "1_product",
    "2_product_category",
    "3_global",
    name="pricelist_applied_on_enum",
    create_type=False,
)
compute_price_enum = postgresql.ENUM(
    "fixed",
    "percentage",
    "formula",
    name="pricelist_compute_price_enum",
    create_type=False,
)
base_enum = postgresql.ENUM(
    "list_price",
    "standard_price",
    "pricelist",
    name="pricelist_base_enum",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    discount_policy_enum.create(bind, checkfirst=True)
    applied_on_enum.create(bind, checkfirst=True)
    compute_price_enum.create(bind, checkfirst=True)
    base_enum.create(bind, checkfirst=True)

    op.create_table(
        "pricelists",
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
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="16"),
        sa.Column(
            "discount_policy",
            discount_policy_enum,
            nullable=False,
            server_default="with_discount",
        ),
        sa.Column("is_seed", sa.Boolean, nullable=False, server_default="false"),
    )
    op.create_index("ix_pricelists_company_id", "pricelists", ["company_id"])
    op.create_index("ix_pricelists_sequence", "pricelists", ["sequence"])

    op.create_table(
        "pricelist_items",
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
            "pricelist_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricelists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "applied_on", applied_on_enum, nullable=False, server_default="3_global"
        ),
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
        sa.Column(
            "categ_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_categories.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "min_quantity", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        sa.Column("date_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "compute_price", compute_price_enum, nullable=False, server_default="fixed"
        ),
        sa.Column("fixed_price", sa.Numeric(18, 6), nullable=True),
        sa.Column("percent_price", sa.Float, nullable=False, server_default="0"),
        sa.Column("base", base_enum, nullable=False, server_default="list_price"),
        sa.Column(
            "base_pricelist_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricelists.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "price_discount", sa.Numeric(16, 2), nullable=False, server_default="0"
        ),
        sa.Column("price_round", sa.Numeric(18, 6), nullable=False, server_default="0"),
        sa.Column(
            "price_surcharge", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        sa.Column(
            "price_min_margin", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        sa.Column(
            "price_max_margin", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.CheckConstraint(
            "base_pricelist_id IS NULL OR base_pricelist_id != pricelist_id",
            name="ck_pricelist_item_not_self_base",
        ),
        sa.CheckConstraint(
            "price_min_margin <= price_max_margin", name="ck_pricelist_item_margin"
        ),
    )
    op.create_index("ix_pricelist_items_company_id", "pricelist_items", ["company_id"])
    op.create_index(
        "ix_pricelist_items_pricelist_id", "pricelist_items", ["pricelist_id"]
    )
    op.create_index(
        "ix_pricelist_items_compute_price", "pricelist_items", ["compute_price"]
    )

    op.create_table(
        "pricelist_countries",
        sa.Column(
            "pricelist_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("pricelists.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("country_code", sa.String(2), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("pricelist_countries")
    op.drop_table("pricelist_items")
    op.drop_table("pricelists")
    bind = op.get_bind()
    base_enum.drop(bind, checkfirst=True)
    compute_price_enum.drop(bind, checkfirst=True)
    applied_on_enum.drop(bind, checkfirst=True)
    discount_policy_enum.drop(bind, checkfirst=True)
