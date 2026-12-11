"""sales — quotation outcomes (CRM rebuild, layer A, stage A1)

Revision ID: a1c5e7f9b3d2
Revises: c3e8a1f5b2d6
Create Date: 2026-10-12

What the sales team's Odoo had on the quotation and Kamilora's ``sales`` did not:
a ``lost`` state with a reason and date, a won date set on confirm, a
probability, free "additional info", the customer's reference, payment terms
snapshotted from the customer, tags (the "GRANT" tag behind their list
filter), and a per-line "changes note". Plus the two configuration tables
those need (``sale_lost_reasons``, ``sale_tags``) and the tag link table.

Hand-authored. The enum value is added with IF NOT EXISTS so a rerun after a
partial failure is harmless; Postgres cannot drop an enum value, so the
downgrade leaves it in place (unused). Existing orders get the probability
their state implies (draft 50 / sent 70 / confirmed 100 / cancelled 0).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1c5e7f9b3d2"
down_revision: str | Sequence[str] | None = "c3e8a1f5b2d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE sale_order_state_enum ADD VALUE IF NOT EXISTS 'lost'")

    op.create_table(
        "sale_lost_reasons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_sale_lost_reason_name_per_company"
        ),
    )
    op.create_index("ix_sale_lost_reasons_id", "sale_lost_reasons", ["id"])
    op.create_index(
        "ix_sale_lost_reasons_company_id", "sale_lost_reasons", ["company_id"]
    )

    op.create_table(
        "sale_tags",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("color", sa.String(20), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_sale_tag_name_per_company"),
    )
    op.create_index("ix_sale_tags_id", "sale_tags", ["id"])
    op.create_index("ix_sale_tags_company_id", "sale_tags", ["company_id"])

    op.create_table(
        "sale_order_tag_links",
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sale_orders.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sale_tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    op.add_column(
        "sale_orders",
        sa.Column(
            "probability",
            sa.Numeric(5, 2),
            nullable=False,
            server_default=sa.text("50"),
        ),
    )
    op.add_column(
        "sale_orders", sa.Column("won_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sale_orders", sa.Column("lost_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sale_orders",
        sa.Column(
            "lost_reason_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sale_lost_reasons.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "sale_orders", sa.Column("lost_from_state", sa.String(16), nullable=True)
    )
    op.add_column("sale_orders", sa.Column("additional_info", sa.Text(), nullable=True))
    op.add_column(
        "sale_orders", sa.Column("client_reference", sa.String(64), nullable=True)
    )
    op.add_column(
        "sale_orders", sa.Column("payment_terms", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        "ck_sale_orders_probability_range",
        "sale_orders",
        "probability >= 0 AND probability <= 100",
    )
    op.create_index("ix_sale_orders_salesperson_id", "sale_orders", ["salesperson_id"])

    # The probability each existing order's state implies. 'lost' is not
    # referenced here on purpose: a value added to an enum in this
    # transaction cannot be used until it commits.
    op.execute(
        """
        UPDATE sale_orders
        SET probability = CASE state::text
            WHEN 'draft' THEN 50
            WHEN 'sent' THEN 70
            WHEN 'sale' THEN 100
            ELSE 0
        END
        """
    )

    op.add_column(
        "sale_order_lines", sa.Column("changes_note", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("sale_order_lines", "changes_note")

    op.drop_index("ix_sale_orders_salesperson_id", table_name="sale_orders")
    op.drop_constraint("ck_sale_orders_probability_range", "sale_orders", type_="check")
    for column in (
        "payment_terms",
        "client_reference",
        "additional_info",
        "lost_from_state",
        "lost_reason_id",
        "lost_at",
        "won_at",
        "probability",
    ):
        op.drop_column("sale_orders", column)

    op.drop_table("sale_order_tag_links")
    op.drop_index("ix_sale_tags_company_id", table_name="sale_tags")
    op.drop_index("ix_sale_tags_id", table_name="sale_tags")
    op.drop_table("sale_tags")
    op.drop_index("ix_sale_lost_reasons_company_id", table_name="sale_lost_reasons")
    op.drop_index("ix_sale_lost_reasons_id", table_name="sale_lost_reasons")
    op.drop_table("sale_lost_reasons")
    # The 'lost' enum value stays: Postgres cannot drop one. Any row still in
    # that state would have to be moved first by hand.
