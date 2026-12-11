"""supply ordering — item requests

Revision ID: 7a3f9c2d1e45
Revises: 5f44f5357035
Create Date: 2026-10-07

Step 2 of the supply_ordering rebuild (`_odoo-modules/_rebuild/supply_ordering/
TRACKER.md`): the internal item request that sits ahead of a purchase order.
Odoo's `supply_ordering.item_request`, minus the status catalogue, the dead
columns and the one2many-driven state compute (see the module's models.py).

Hand-authored. The purchase-order-line link (`purchase_order_line_id`) is added
by the purchase-link step, not here, so this migration touches no purchase
table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "7a3f9c2d1e45"
down_revision: str | Sequence[str] | None = "5f44f5357035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = ("submitted", "approved", "on_po", "ordered", "delivered", "rejected")


def upgrade() -> None:
    state_enum = sa.Enum(*STATES, name="so_item_request_state_enum")
    state_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "so_item_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column(
            "requester_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_variants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("date_needed", sa.Date(), nullable=False),
        sa.Column(
            "vendor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("partners.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "unit_price", sa.Numeric(20, 6), nullable=False, server_default="0"
        ),
        sa.Column("product_code", sa.String(64), nullable=True),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "auto_create_po",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column(
            "state",
            postgresql.ENUM(
                *STATES, name="so_item_request_state_enum", create_type=False
            ),
            nullable=False,
            server_default="submitted",
        ),
        sa.Column(
            "approved_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "rejected_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_so_item_requests_name"),
        sa.CheckConstraint("quantity > 0", name="ck_so_item_requests_qty_positive"),
        sa.CheckConstraint(
            "unit_price >= 0", name="ck_so_item_requests_price_non_negative"
        ),
    )
    op.create_index("ix_so_item_requests_id", "so_item_requests", ["id"])
    op.create_index(
        "ix_so_item_requests_company_id", "so_item_requests", ["company_id"]
    )
    op.create_index(
        "ix_so_item_requests_company_state",
        "so_item_requests",
        ["company_id", "state"],
    )
    op.create_index(
        "ix_so_item_requests_company_active",
        "so_item_requests",
        ["company_id", "is_active"],
    )
    op.create_index(
        "ix_so_item_requests_requester_id", "so_item_requests", ["requester_id"]
    )
    op.create_index("ix_so_item_requests_vendor_id", "so_item_requests", ["vendor_id"])
    op.create_index("ix_so_item_requests_study_id", "so_item_requests", ["study_id"])
    op.create_index(
        "ix_so_item_requests_product_id", "so_item_requests", ["product_id"]
    )


def downgrade() -> None:
    for name in (
        "ix_so_item_requests_product_id",
        "ix_so_item_requests_study_id",
        "ix_so_item_requests_vendor_id",
        "ix_so_item_requests_requester_id",
        "ix_so_item_requests_company_active",
        "ix_so_item_requests_company_state",
        "ix_so_item_requests_company_id",
        "ix_so_item_requests_id",
    ):
        op.drop_index(name, table_name="so_item_requests")
    op.drop_table("so_item_requests")
    sa.Enum(name="so_item_request_state_enum").drop(op.get_bind(), checkfirst=True)
