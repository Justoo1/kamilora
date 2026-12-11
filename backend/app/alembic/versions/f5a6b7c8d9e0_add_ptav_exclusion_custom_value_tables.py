"""add PTAV, exclusion, custom-value tables and combination junction

PROD-205a (§4.7, §4.8, §4.9): the per-template attribute-value
materialization layer the §5.1 variant engine runs on.

Revision ID: f5a6b7c8d9e0
Revises: e3c4d5f6a7b8
Create Date: 2026-07-16 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "e3c4d5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # product_template_attribute_values (PTAV §4.7)
    op.create_table(
        "product_template_attribute_values",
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
        sa.Column("ptav_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column(
            "product_attribute_value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attribute_values.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "attribute_line_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_template_attribute_lines.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "price_extra", sa.Numeric(18, 6), nullable=False, server_default="0"
        ),
        sa.Column(
            "product_tmpl_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "attribute_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attributes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "attribute_line_id",
            "product_attribute_value_id",
            name="uq_ptav_line_value",
        ),
    )
    op.create_index(
        "ix_ptav_company_id", "product_template_attribute_values", ["company_id"]
    )
    op.create_index(
        "ix_ptav_product_tmpl_id",
        "product_template_attribute_values",
        ["product_tmpl_id"],
    )
    op.create_index(
        "ix_ptav_attribute_id", "product_template_attribute_values", ["attribute_id"]
    )

    # product_variant_combination junction (variant ↔ PTAV, PTAV side RESTRICT)
    op.create_table(
        "product_variant_combination",
        sa.Column(
            "product_product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "product_template_attribute_value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "product_template_attribute_values.id", ondelete="RESTRICT"
            ),
            primary_key=True,
        ),
    )

    # product_template_attribute_exclusions (§4.8)
    op.create_table(
        "product_template_attribute_exclusions",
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
            "product_template_attribute_value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "product_template_attribute_values.id", ondelete="CASCADE"
            ),
            nullable=True,
        ),
        sa.Column(
            "product_tmpl_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_ptae_product_tmpl_id",
        "product_template_attribute_exclusions",
        ["product_tmpl_id"],
    )
    op.create_index(
        "ix_ptae_company_id",
        "product_template_attribute_exclusions",
        ["company_id"],
    )

    # exclusion value_ids m2m (PTAVs of the same template)
    op.create_table(
        "product_template_attribute_exclusion_values",
        sa.Column(
            "exclusion_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "product_template_attribute_exclusions.id", ondelete="CASCADE"
            ),
            primary_key=True,
        ),
        sa.Column(
            "product_template_attribute_value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "product_template_attribute_values.id", ondelete="CASCADE"
            ),
            primary_key=True,
        ),
    )

    # product_attribute_custom_values (§4.9 — storage only, RESTRICT FK)
    op.create_table(
        "product_attribute_custom_values",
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
            "custom_product_template_attribute_value_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "product_template_attribute_values.id", ondelete="RESTRICT"
            ),
            nullable=False,
        ),
        sa.Column("custom_value", sa.String(255), nullable=True),
    )
    op.create_index(
        "ix_pacv_company_id", "product_attribute_custom_values", ["company_id"]
    )


def downgrade() -> None:
    op.drop_table("product_attribute_custom_values")
    op.drop_table("product_template_attribute_exclusion_values")
    op.drop_table("product_template_attribute_exclusions")
    op.drop_table("product_variant_combination")
    op.drop_table("product_template_attribute_values")
