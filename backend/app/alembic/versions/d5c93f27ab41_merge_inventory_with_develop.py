"""merge heads: feature/inventory-improvements + develop (SOP index snapshots)

The inventory head (``b8e1c46f20a7`` — a costing method on the product
category) and the develop head (``c7f1a4e9b2d3`` — itself a merge of the SOP
index snapshots and sop_tracker collapse branches) diverged when develop was
merged into this branch.

The two sides touch disjoint tables — ``product_categories`` on one, the SOP
document tables on the other — so this is a no-op merge that rejoins the history
into a single head. Nothing to apply; the point is that
``alembic upgrade head`` has one answer again.

Without it the backend does not start at all: ``entrypoint.sh`` runs
``alembic upgrade head`` under ``set -e``, and "Multiple head revisions are
present" exits before the app does. That is how staging went down for 24 minutes
on 2026-08-10, and the guard against it — CI's single-head check — only runs on
a pull request, so a merge made locally reaches nobody until it is pushed.

Revision ID: d5c93f27ab41
Revises: b8e1c46f20a7, c7f1a4e9b2d3
Create Date: 2026-08-26
"""

from collections.abc import Sequence

revision: str = "d5c93f27ab41"
down_revision: str | Sequence[str] | None = ("b8e1c46f20a7", "c7f1a4e9b2d3")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
