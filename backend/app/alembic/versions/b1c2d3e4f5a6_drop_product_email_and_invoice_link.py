"""Refurnish: drop product email templates + invoice_lines.product_id.

Reverses PROD-802a (product_email_templates entity + product_templates FK)
and PROD-801a (invoice_lines.product_id gate) — both belong to the sibling
product_email_template addon, not base Odoo `product`. Accounting no longer
links to products; the invoice email hook is gone. Downgrade recreates all
three exactly as their original migrations did.

Revision ID: b1c2d3e4f5a6
Revises: a4b5c6d7e8f9
Create Date: 2026-07-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b1c2d3e4f5a6"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # invoice_lines.product_id (PROD-801a gate).
    op.drop_index("ix_invoice_lines_product", table_name="invoice_lines")
    op.drop_constraint(
        "fk_invoice_lines_product_id", "invoice_lines", type_="foreignkey"
    )
    op.drop_column("invoice_lines", "product_id")

    # product_templates.email_template_id + product_email_templates (PROD-802a).
    op.drop_constraint(
        "fk_product_templates_email_template_id",
        "product_templates",
        type_="foreignkey",
    )
    op.drop_column("product_templates", "email_template_id")
    op.drop_table("product_email_templates")


def downgrade() -> None:
    # Recreate product_email_templates + the product_templates FK (a4b5c6d7e8f9).
    op.create_table(
        "product_email_templates",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, index=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(998), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_product_email_template_name_per_company"
        ),
    )
    op.add_column(
        "product_templates",
        sa.Column("email_template_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_product_templates_email_template_id",
        "product_templates",
        "product_email_templates",
        ["email_template_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Recreate invoice_lines.product_id (f3a4b5c6d7e8).
    op.add_column(
        "invoice_lines",
        sa.Column("product_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoice_lines_product_id",
        "invoice_lines",
        "product_variants",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_invoice_lines_product", "invoice_lines", ["product_id"])
