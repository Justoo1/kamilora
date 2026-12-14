"""Invoice lines keep the order they were entered in

Revision ID: b8d0f2a4c6e1
Revises: a7c9e1f3b5d2
Create Date: 2026-12-11

`invoice_lines` had no position, and its ids are random UUIDs with one
`created_at` for every line of a save, so a document's lines came back in
any order (on screen and on the PDF). Existing lines are numbered by
`created_at`, then id: the best order the data still holds.
"""

import sqlalchemy as sa
from alembic import op

revision = "b8d0f2a4c6e1"
down_revision = "a7c9e1f3b5d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoice_lines",
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        """
        UPDATE invoice_lines AS l
        SET sequence = n.pos
        FROM (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY invoice_id ORDER BY created_at, id
                   ) - 1 AS pos
            FROM invoice_lines
        ) AS n
        WHERE l.id = n.id
        """
    )


def downgrade() -> None:
    op.drop_column("invoice_lines", "sequence")
