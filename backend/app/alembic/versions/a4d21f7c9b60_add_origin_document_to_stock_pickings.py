"""add origin_document to stock_pickings

A source document can now be given as a file as well as a reference. Two
nullable columns and nothing else — no backfill, because every existing
transfer legitimately has neither.

Revision ID: a4d21f7c9b60
Revises: e7bef10398c5
Create Date: 2026-09-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4d21f7c9b60"
down_revision: str | Sequence[str] | None = "e7bef10398c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "stock_pickings",
        sa.Column("origin_document", sa.String(length=2048), nullable=True),
    )
    op.add_column(
        "stock_pickings",
        sa.Column("origin_document_name", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("stock_pickings", "origin_document_name")
    op.drop_column("stock_pickings", "origin_document")
