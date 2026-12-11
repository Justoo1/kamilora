"""merge the expiry-horizon head back onto the purchase/facility merge

`c41a7f6b92de` (inventory: expiry warning window per product category) branched
off `2f2cfb953f46`, the same facility revision that `9b0c1d2e3f4a` already
merged with the purchase lineage. That left two heads again and the backend
refused to boot on `alembic upgrade head`.

Joined with a second merge point rather than by repointing
`c41a7f6b92de.down_revision`: that revision is already committed, so rewriting
its parent would rewrite history other clones have.

No DDL — a merge point only reunites the graph.

Revision ID: a0b1c2d3e4f5
Revises: 9b0c1d2e3f4a, c41a7f6b92de
Create Date: 2026-09-15

"""

# revision identifiers, used by Alembic.
revision = "a0b1c2d3e4f5"
down_revision = ("9b0c1d2e3f4a", "c41a7f6b92de")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: a merge point carries no DDL of its own."""


def downgrade() -> None:
    """No-op: splitting back into two heads needs no DDL either."""
