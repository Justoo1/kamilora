"""merge heads: product branch + develop (sop sequence / companies decimal accuracy)

The feature/products head (``f7a8b9c0d1e2``) and the develop head
(``354148d4a79f`` — itself a merge of ``a2ea410050c2`` add sequence to
sop_documents and ``d22b81989574`` add decimal accuracy to companies) diverged.
The two branches touch disjoint tables (product RBAC / product schema vs.
sop_documents + companies), so this is a no-op merge that rejoins the history
into a single head.

Revision ID: f8a9b0c1d2e3
Revises: 354148d4a79f, f7a8b9c0d1e2
Create Date: 2026-07-31
"""

from collections.abc import Sequence

revision: str = "f8a9b0c1d2e3"
down_revision: str | Sequence[str] | None = ("354148d4a79f", "f7a8b9c0d1e2")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
