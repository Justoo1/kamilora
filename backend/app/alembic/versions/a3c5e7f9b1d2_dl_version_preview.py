"""document_library: dl_version_preview (PDF previews of Word/Excel versions)

Revision ID: a3c5e7f9b1d2
Revises: b8d4f0a2c6e1
Create Date: 2026-11-19 00:00:00.000000

Word and Excel files are previewed in the browser as a PDF the server makes
from the file (LibreOffice, headless) the first time someone previews that
version; the PDF is stored and reused. One row per version. New table only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c5e7f9b1d2"
down_revision: str | Sequence[str] | None = "b8d4f0a2c6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dl_version_preview",
        sa.Column("version_id", sa.UUID(), nullable=False),
        sa.Column("storage_backend", sa.String(length=10), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["version_id"], ["dl_document_version.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_id", name="uq_dl_version_preview_version"),
    )
    op.create_index(op.f("ix_dl_version_preview_company_id"), "dl_version_preview", ["company_id"])
    op.create_index(op.f("ix_dl_version_preview_id"), "dl_version_preview", ["id"])


def downgrade() -> None:
    op.drop_table("dl_version_preview")
