"""Phase 15d: billing the schools.

- ``opay_started_via`` gains ``subscription``: a school's administrator paying
  its subscription invoice from Settings → Subscription.
- ``tnt_invoices.emailed_at``: when the invoice was emailed to the school's
  administrators, so it is sent once.

Revision ID: f5a7b9c1d3e6
Revises: e4f6a8b0c2d5
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f5a7b9c1d3e6"
down_revision: str | None = "e4f6a8b0c2d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A new enum value must commit on its own (0f3989b60dda says why).
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE opay_started_via ADD VALUE IF NOT EXISTS 'subscription'")
    op.add_column(
        "tnt_invoices",
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tnt_invoices", "emailed_at")
    # 'subscription' stays in opay_started_via: Postgres can't drop an enum
    # value, and leaving it unused harms nothing.
