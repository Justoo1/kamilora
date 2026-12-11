"""widen_invoice_line_description_to_text

Revision ID: 0a6d6811897e
Revises: f1a2b3c4d5e6
Create Date: 2026-05-19 09:11:50.656592

Widens invoice_lines.description from VARCHAR(255) to TEXT so it can hold
rich text (sanitized HTML with tables/styling), matching the existing
invoices.note TEXT column. Chained after f1a2b3c4d5e6 to keep a single
linear Alembic head.

(The autogenerate run also flagged an unrelated drift on
ix_invoices_source_invoice_id; that is intentionally NOT touched here —
this migration is scoped to the description column only.)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0a6d6811897e'
down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        'invoice_lines', 'description',
        existing_type=sa.VARCHAR(length=255),
        type_=sa.Text(),
        existing_nullable=False,
    )


def downgrade() -> None:
    """Downgrade schema.

    NOTE: any description longer than 255 chars will be truncated by
    PostgreSQL on downgrade.
    """
    op.alter_column(
        'invoice_lines', 'description',
        existing_type=sa.Text(),
        type_=sa.VARCHAR(length=255),
        existing_nullable=False,
    )
