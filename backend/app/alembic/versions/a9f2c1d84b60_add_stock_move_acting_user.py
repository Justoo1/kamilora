"""stock moves record who made the change

Revision ID: a9f2c1d84b60
Revises: c4e8a1b7d203
Create Date: 2026-08-20 14:05:00.000000

NAP-180. Every stock movement already records what moved, from where, to where,
when and why. None of them recorded *who*.

`stock_pickings.user_id` is Odoo's Responsible — who is answerable for the
transfer — which is a different question and often a different person. An
adjustment has no picking at all, so it carried no name whatsoever.

`stock_moves.user_id` means: who caused this movement to affect on-hand. It is
stamped when stock actually moves, not when the document is drafted.

**Nullable, and stays nullable.** Every row that predates this has no answer, and
inventing one would be worse than an honest blank. Draft and cancelled moves are
legitimately NULL too — nothing moved, so nobody moved it.

**SET NULL, not RESTRICT.** History has to outlive the person. Deleting a user
must clear the name, never block the delete or take the movement with it.

Adds one column and its FK, and nothing else — no autogenerate, because models
and migrations are known to have drifted in places and a generated revision here
would sweep that drift up with it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a9f2c1d84b60"
down_revision: str | Sequence[str] | None = "c4e8a1b7d203"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK_NAME = "fk_stock_moves_user_id"
INDEX_NAME = "ix_stock_moves_user_id"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "stock_moves",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(INDEX_NAME, "stock_moves", ["user_id"])
    op.create_foreign_key(
        FK_NAME,
        "stock_moves",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(FK_NAME, "stock_moves", type_="foreignkey")
    op.drop_index(INDEX_NAME, table_name="stock_moves")
    op.drop_column("stock_moves", "user_id")
