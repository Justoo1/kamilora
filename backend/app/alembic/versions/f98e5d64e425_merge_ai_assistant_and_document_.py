"""merge the ai_assistant head with the document_management head

`e1a7c3d94b20` (environmental) → `b3e9f5a21c47` (ai_assistant) branched off
`5f44f5357035` on feature/facility, while develop grew six revisions from that
same parent (supply_ordering ×4, then document_management `c7d8e9f0a1b2` →
`45ae22bd3d62`). Syncing develop into the branch left two heads.

Joined with a merge point rather than by repointing
`e1a7c3d94b20.down_revision`: both branch revisions are already applied on
dev databases, so rewriting their parent would make `alembic upgrade head`
skip develop's six revisions on any DB that already sits at `b3e9f5a21c47`.

No DDL — a merge point only reunites the graph.

Revision ID: f98e5d64e425
Revises: 45ae22bd3d62, b3e9f5a21c47
Create Date: 2026-10-09

"""

# revision identifiers, used by Alembic.
revision = "f98e5d64e425"
down_revision = ("45ae22bd3d62", "b3e9f5a21c47")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: a merge point carries no DDL of its own."""


def downgrade() -> None:
    """No-op: splitting back into two heads needs no DDL either."""
