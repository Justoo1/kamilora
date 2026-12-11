"""Add Sale Order Study Sale flag and its Invoice Schedule lines.

A sale order that originates a Study Radar study can now say so
(``study_sale``) and carry its own billing-stage percentages
(``sale_order_invoice_schedule_lines``), the same "40% at Protocol Issued"
shape as Study Radar's own ``InvoiceScheduleTemplate`` ("Invoice Schedule
Config") — reused as the source of selectable stages rather than duplicated,
per that model's own docstring. A study's Billing Schedule is generated from
these lines instead of the company-wide config when its sale order has them.

``stage_id`` is a plain UUID, not a foreign key: ``sales`` must stay unaware
of ``study_radar`` the same way ``sr_study.sale_order_id`` stays a one-way
link the other way (see that column's comment in
``39e7200d9f12_add_sr_study_external_study_director.py``'s predecessors) — a
reverse foreign key here would make the two modules depend on each other.

Revision ID: 7b1f3a9c2e4d
Revises: 39e7200d9f12
Create Date: 2026-09-25
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7b1f3a9c2e4d"
down_revision = "39e7200d9f12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sale_orders",
        sa.Column(
            "study_sale",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_index("ix_sale_orders_study_sale", "sale_orders", ["study_sale"])

    op.create_table(
        "sale_order_invoice_schedule_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sale_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stage_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("stage_name", sa.String(length=255), nullable=False),
        sa.Column("percentage", sa.Numeric(5, 2), nullable=False),
        sa.CheckConstraint(
            "percentage > 0 AND percentage <= 100",
            name="ck_sale_order_invoice_schedule_line_percentage_range",
        ),
    )
    # `BaseModel.company_id` is `index=True`, so the model expects
    # `ix_<table>_company_id` by that exact name.
    op.create_index(
        "ix_sale_order_invoice_schedule_lines_company_id",
        "sale_order_invoice_schedule_lines",
        ["company_id"],
    )
    op.create_index(
        "ix_sale_order_invoice_schedule_lines_order_id",
        "sale_order_invoice_schedule_lines",
        ["order_id"],
    )


def downgrade() -> None:
    op.drop_table("sale_order_invoice_schedule_lines")
    op.drop_index("ix_sale_orders_study_sale", table_name="sale_orders")
    op.drop_column("sale_orders", "study_sale")
