"""add products tables

Revision ID: ca9f1e2d3b4a
Revises: 32a16a0da40b
Create Date: 2026-07-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ENUM as PgEnum

# revision identifiers, used by Alembic.
revision: str = "ca9f1e2d3b4a"
down_revision: Union[str, Sequence[str], None] = "32a16a0da40b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # §4.2: base product knows only consu|service (`storable` is stock-module).
    op.execute(
        "DO $$ BEGIN CREATE TYPE product_type_enum AS ENUM ('consu', 'service'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )
    op.execute(
        "DO $$ BEGIN CREATE TYPE attr_display_enum AS ENUM ('radio', 'select', 'color'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )

    # uom_categories
    op.create_table(
        "uom_categories",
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
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("is_seed", sa.Boolean, nullable=False, server_default="false"),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_uom_category_name_per_company"
        ),
    )
    op.create_index("ix_uom_categories_company_id", "uom_categories", ["company_id"])

    # uoms
    #   factor: UNCONSTRAINED-precision NUMERIC (no precision/scale) — §4.15 / D-9.
    #   Numeric(18,6) would truncate 1/12 and make a Dozen convert to 13 Units.
    op.create_table(
        "uoms",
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
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("uom_categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("factor", sa.Numeric(), nullable=False, server_default="1.0"),
        sa.Column("rounding", sa.Numeric(18, 6), nullable=False, server_default="0.01"),
        sa.Column(
            "uom_type", sa.String(20), nullable=False, server_default="reference"
        ),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("is_seed", sa.Boolean, nullable=False, server_default="false"),
        sa.CheckConstraint("factor != 0", name="ck_uom_factor_nonzero"),
        sa.CheckConstraint("rounding > 0", name="ck_uom_rounding_positive"),
        sa.CheckConstraint(
            "(uom_type = 'reference' AND factor = 1.0) OR (uom_type != 'reference')",
            name="ck_uom_reference_factor_one",
        ),
    )
    op.create_index("ix_uoms_category_id", "uoms", ["category_id"])
    op.create_index("ix_uoms_company_id", "uoms", ["company_id"])
    op.create_index("ix_uoms_active", "uoms", ["active"])
    # Exactly one ACTIVE reference UoM per category (uom_uom.py:66-94).
    op.create_index(
        "uq_uom_active_reference_per_category",
        "uoms",
        ["company_id", "category_id"],
        unique=True,
        postgresql_where=sa.text("uom_type = 'reference' AND active = true"),
    )

    # product_categories (§4.1 — D-2 tenancy: company_id NOT NULL; parent_id
    # cascades per Odoo product.py:30; is_seed flags the undeletable "All" root)
    op.create_table(
        "product_categories",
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
        sa.Column(
            "parent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_categories.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("complete_name", sa.String(512), nullable=True),
        sa.Column("is_seed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_product_categories_company_id", "product_categories", ["company_id"]
    )
    op.create_index("ix_product_categories_name", "product_categories", ["name"])

    # product_attributes (§4.4 — no `active`: product.attribute has no archive
    # lifecycle in Odoo; create_variant drives the §5.1 variant engine)
    op.execute(
        "DO $$ BEGIN CREATE TYPE attr_create_variant_enum AS ENUM "
        "('always', 'dynamic', 'no_variant'); "
        "EXCEPTION WHEN duplicate_object THEN null; END $$;"
    )
    op.create_table(
        "product_attributes",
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
        sa.Column("sequence", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "create_variant",
            PgEnum(name="attr_create_variant_enum", create_type=False),
            nullable=False,
            server_default="always",
        ),
        sa.Column(
            "display_type",
            PgEnum(name="attr_display_enum", create_type=False),
            nullable=False,
            server_default="radio",
        ),
    )
    op.create_index(
        "ix_product_attributes_company_id", "product_attributes", ["company_id"]
    )
    op.create_index(
        "ix_product_attributes_sequence", "product_attributes", ["sequence"]
    )

    # product_attribute_values (§4.5 — unique value name per attribute)
    op.create_table(
        "product_attribute_values",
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
            "attribute_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attributes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_custom", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("html_color", sa.String(32), nullable=True),
        sa.UniqueConstraint(
            "attribute_id", "name", name="uq_attr_value_name_per_attribute"
        ),
    )
    op.create_index(
        "ix_product_attr_values_attribute_id",
        "product_attribute_values",
        ["attribute_id"],
    )
    op.create_index(
        "ix_product_attr_values_sequence",
        "product_attribute_values",
        ["sequence"],
    )

    # product_templates
    op.create_table(
        "product_templates",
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
        sa.Column("sequence", sa.Integer, nullable=False, server_default="1"),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("description_purchase", sa.Text, nullable=True),
        sa.Column("description_sale", sa.Text, nullable=True),
        sa.Column(
            "type",
            PgEnum(name="product_type_enum", create_type=False),
            nullable=False,
            server_default="consu",
        ),
        sa.Column(
            "list_price", sa.Numeric(18, 6), nullable=False, server_default="1.0"
        ),
        sa.Column("sale_ok", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("purchase_ok", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("color", sa.Integer, nullable=True),
        sa.Column(
            "has_configurable_attributes",
            sa.Boolean,
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "categ_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "uom_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("uoms.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "uom_po_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("uoms.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_product_templates_company_id", "product_templates", ["company_id"]
    )
    op.create_index("ix_product_templates_name", "product_templates", ["name"])
    op.create_index("ix_product_templates_active", "product_templates", ["active"])
    op.create_index("ix_product_templates_type", "product_templates", ["type"])

    # product_template_taxes M2M
    op.create_table(
        "product_template_taxes",
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tax_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("taxes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    # product_template_attribute_lines (PTAL §4.6 — archived lines keep
    # identity for reactivation; product_tmpl_id/attribute_id immutable)
    op.create_table(
        "product_template_attribute_lines",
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
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column(
            "product_tmpl_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "attribute_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attributes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "product_tmpl_id", "attribute_id", name="uq_template_attribute_line"
        ),
    )
    op.create_index(
        "ix_pt_attr_lines_product_tmpl_id",
        "product_template_attribute_lines",
        ["product_tmpl_id"],
    )

    # product_template_attr_line_values M2M (value side RESTRICT, §4.6)
    op.create_table(
        "product_template_attr_line_values",
        sa.Column(
            "line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_template_attribute_lines.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attribute_values.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )

    # product_variants
    op.create_table(
        "product_variants",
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
            "product_tmpl_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("default_code", sa.String(64), nullable=True),
        sa.Column("barcode", sa.String(64), nullable=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column(
            "standard_price", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        # Deliberate float deviation (§4.3 — Odoo declares volume/weight float).
        sa.Column("volume", sa.Float, nullable=False, server_default="0"),
        sa.Column("weight", sa.Float, nullable=False, server_default="0"),
        sa.Column("combination_indices", sa.String(512), nullable=True),
        # "A barcode can only be assigned to one product!" — per tenant (D-2).
        sa.UniqueConstraint(
            "company_id", "barcode", name="uq_variant_barcode_per_tenant"
        ),
    )
    op.create_index(
        "ix_product_variants_company_id", "product_variants", ["company_id"]
    )
    op.create_index(
        "ix_product_variants_product_tmpl_id", "product_variants", ["product_tmpl_id"]
    )
    op.create_index(
        "ix_product_variants_default_code", "product_variants", ["default_code"]
    )
    op.create_index(
        "ix_product_variants_combination_indices",
        "product_variants",
        ["combination_indices"],
    )
    # D-4: at most one ACTIVE variant per combination (archived dups allowed).
    op.create_index(
        "uq_variant_active_combination",
        "product_variants",
        ["product_tmpl_id", "combination_indices"],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )

    # product_images
    op.create_table(
        "product_images",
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
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        # D-11 owner abstraction (owner_type ∈ {template, variant}); no FK yet.
        sa.Column("owner_type", sa.String(16), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "storage_backend", sa.String(32), nullable=False, server_default="local"
        ),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("key_1024", sa.String(512), nullable=True),
        sa.Column("key_512", sa.String(512), nullable=True),
        sa.Column("key_256", sa.String(512), nullable=True),
        sa.Column("key_128", sa.String(512), nullable=True),
        sa.Column("mime_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_main", sa.Boolean, nullable=False, server_default="false"),
    )
    op.create_index(
        "ix_product_images_owner",
        "product_images",
        ["company_id", "owner_type", "owner_id"],
    )


def downgrade() -> None:
    op.drop_table("product_images")
    op.drop_table("product_variants")
    op.drop_table("product_template_attr_line_values")
    op.drop_table("product_template_attribute_lines")
    op.drop_table("product_template_taxes")
    op.drop_table("product_templates")
    op.drop_table("product_attribute_values")
    op.drop_table("product_attributes")
    op.drop_table("product_categories")
    op.drop_table("uoms")
    op.drop_table("uom_categories")

    op.execute("DROP TYPE IF EXISTS attr_create_variant_enum")
    op.execute("DROP TYPE IF EXISTS attr_display_enum")
    op.execute("DROP TYPE IF EXISTS product_type_enum")
