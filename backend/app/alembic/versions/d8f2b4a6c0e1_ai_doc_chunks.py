"""AI assistant: full-text document index; Document Library "ai_read" access

- ``ai_doc_chunks``: passages of effective SOPs and Document Library files,
  with a generated ``tsvector`` and a GIN index, for ``search_documents``.
  Derived data; ``ai_assistant.index_documents`` fills it.
- ``dl_access_log.action`` may also be ``ai_read`` (the assistant quoted the
  document to the user).

Revision ID: d8f2b4a6c0e1
Revises: c2e6a8d4f0b3
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d8f2b4a6c0e1"
down_revision: str | Sequence[str] | None = "c2e6a8d4f0b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_doc_chunks",
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("res_model", sa.String(length=64), nullable=False),
        sa.Column("res_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("section", sa.String(length=255), nullable=True),
        sa.Column("link", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english', coalesce(title, '') || ' ' || "
                "coalesce(section, '') || ' ' || content)",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ai_doc_chunks_search",
        "ai_doc_chunks",
        ["search"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_ai_doc_chunks_record",
        "ai_doc_chunks",
        ["company_id", "res_model", "res_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_doc_chunks_source_version_id"),
        "ai_doc_chunks",
        ["source_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_doc_chunks_company_id"),
        "ai_doc_chunks",
        ["company_id"],
        unique=False,
    )
    op.create_index(op.f("ix_ai_doc_chunks_id"), "ai_doc_chunks", ["id"], unique=False)

    op.drop_constraint("ck_dl_access_log_action", "dl_access_log", type_="check")
    op.create_check_constraint(
        "ck_dl_access_log_action",
        "dl_access_log",
        "action IN ('download', 'preview', 'ai_read')",
    )


def downgrade() -> None:
    # An ai_read row cannot satisfy the old rule; it stays as history and
    # the old constraint is restored NOT VALID so existing rows survive.
    op.drop_constraint("ck_dl_access_log_action", "dl_access_log", type_="check")
    op.execute(
        "ALTER TABLE dl_access_log ADD CONSTRAINT ck_dl_access_log_action "
        "CHECK (action IN ('download', 'preview')) NOT VALID"
    )
    op.drop_index(op.f("ix_ai_doc_chunks_id"), table_name="ai_doc_chunks")
    op.drop_index(op.f("ix_ai_doc_chunks_company_id"), table_name="ai_doc_chunks")
    op.drop_index(
        op.f("ix_ai_doc_chunks_source_version_id"), table_name="ai_doc_chunks"
    )
    op.drop_index("ix_ai_doc_chunks_record", table_name="ai_doc_chunks")
    op.drop_index("ix_ai_doc_chunks_search", table_name="ai_doc_chunks")
    op.drop_table("ai_doc_chunks")
