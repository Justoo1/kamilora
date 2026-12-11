"""document_library: folders, documents, versions, tags, links, access log

Revision ID: b7d2e4f6a8c1
Revises: e7a9c1d3f5b6
Create Date: 2026-11-16 00:00:00.000000

Phase 1 of the Document Library (docs/DOCUMENT_LIBRARY_DESIGN.md): the
folder tree and its per-group access, documents with append-only versions,
tags, links from a document to any registered record, and the download /
preview log. New tables only; nothing existing changes.

``dl_document.current_version_id`` and ``dl_document_version.document_id``
point at each other, so the first foreign key is added once both tables
exist.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e4f6a8c1"
down_revision: str | Sequence[str] | None = "e7a9c1d3f5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dl_tag_category",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("sequence", sa.Integer(), server_default="10", nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        op.f("ix_dl_tag_category_company_id"),
        "dl_tag_category",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_tag_category_id"), "dl_tag_category", ["id"], unique=False
    )
    op.create_index(
        "uq_dl_tag_category_name",
        "dl_tag_category",
        ["company_id", sa.literal_column("lower(name)")],
        unique=True,
    )
    op.create_table(
        "dl_tag",
        sa.Column("category_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("color", sa.Integer(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint(
            "color IS NULL OR (color >= 0 AND color <= 11)", name="ck_dl_tag_color"
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["dl_tag_category.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dl_tag_category", "dl_tag", ["category_id"], unique=False)
    op.create_index(
        op.f("ix_dl_tag_company_id"), "dl_tag", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_dl_tag_id"), "dl_tag", ["id"], unique=False)
    op.create_index(
        "uq_dl_tag_name",
        "dl_tag",
        ["category_id", sa.literal_column("lower(name)")],
        unique=True,
    )
    op.create_table(
        "dl_folder",
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "inherit_access",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "is_system", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("study_id", sa.UUID(), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint(
            "parent_id IS NOT NULL OR inherit_access = false",
            name="ck_dl_folder_top_level_sets_access",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_id"], ["dl_folder.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["study_id"], ["sr_study.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dl_folder_company_id"), "dl_folder", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_dl_folder_id"), "dl_folder", ["id"], unique=False)
    op.create_index(
        op.f("ix_dl_folder_parent_id"), "dl_folder", ["parent_id"], unique=False
    )
    op.create_index(
        "uq_dl_folder_sibling_name",
        "dl_folder",
        [
            "company_id",
            sa.literal_column(
                "coalesce(parent_id, '00000000-0000-0000-0000-000000000000'::uuid)"
            ),
            sa.literal_column("lower(name)"),
        ],
        unique=True,
    )
    op.create_table(
        "dl_document",
        sa.Column("folder_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("owner_id", sa.UUID(), nullable=True),
        sa.Column("current_version_id", sa.UUID(), nullable=True),
        sa.Column("locked_by_id", sa.UUID(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "state", sa.String(length=10), server_default="active", nullable=False
        ),
        sa.Column("trashed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trashed_by_id", sa.UUID(), nullable=True),
        sa.Column("trash_reason", sa.Text(), nullable=True),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "legal_hold", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "source", sa.String(length=24), server_default="upload", nullable=False
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint(
            "source IN ('upload', 'attachment_migration', 'bulk_import')",
            name="ck_dl_document_source",
        ),
        sa.CheckConstraint(
            "state IN ('active', 'trashed', 'purged')", name="ck_dl_document_state"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["folder_id"], ["dl_folder.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["locked_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["trashed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dl_document_company_id"), "dl_document", ["company_id"], unique=False
    )
    op.create_index(
        "ix_dl_document_folder_state",
        "dl_document",
        ["company_id", "folder_id", "state"],
        unique=False,
    )
    op.create_index(op.f("ix_dl_document_id"), "dl_document", ["id"], unique=False)
    op.create_index(
        "uq_dl_document_active_name",
        "dl_document",
        ["folder_id", sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("state = 'active'"),
    )
    op.create_table(
        "dl_folder_access",
        sa.Column("folder_id", sa.UUID(), nullable=False),
        sa.Column("group_id", sa.UUID(), nullable=False),
        sa.Column("level", sa.String(length=10), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint(
            "level IN ('read', 'write', 'manage')", name="ck_dl_folder_access_level"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["folder_id"], ["dl_folder.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["group_id"], ["security_groups.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("folder_id", "group_id", name="uq_dl_folder_access_group"),
    )
    op.create_index(
        op.f("ix_dl_folder_access_company_id"),
        "dl_folder_access",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_folder_access_folder_id"),
        "dl_folder_access",
        ["folder_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_folder_access_id"), "dl_folder_access", ["id"], unique=False
    )
    op.create_table(
        "dl_document_tag",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"], ["dl_document.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["dl_tag.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("document_id", "tag_id"),
    )
    op.create_index(
        op.f("ix_dl_document_tag_tag_id"), "dl_document_tag", ["tag_id"], unique=False
    )
    op.create_table(
        "dl_document_version",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_backend", sa.String(length=10), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("change_note", sa.Text(), nullable=True),
        sa.Column("uploaded_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["document_id"], ["dl_document.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id", "version_no", name="uq_dl_document_version_no"
        ),
    )
    op.create_index(
        op.f("ix_dl_document_version_company_id"),
        "dl_document_version",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_document_version_document_id"),
        "dl_document_version",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_document_version_id"), "dl_document_version", ["id"], unique=False
    )
    op.create_foreign_key(
        "fk_dl_document_current_version_id",
        "dl_document",
        "dl_document_version",
        ["current_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_table(
        "dl_access_log",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("version_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("via_res_model", sa.String(length=64), nullable=True),
        sa.Column("via_res_id", sa.UUID(), nullable=True),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint(
            "action IN ('download', 'preview')", name="ck_dl_access_log_action"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["dl_document.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["version_id"], ["dl_document_version.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dl_access_log_company_id"),
        "dl_access_log",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_dl_access_log_document",
        "dl_access_log",
        ["document_id", "occurred_at"],
        unique=False,
    )
    op.create_index(op.f("ix_dl_access_log_id"), "dl_access_log", ["id"], unique=False)
    op.create_table(
        "dl_document_link",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("res_model", sa.String(length=64), nullable=False),
        sa.Column("res_id", sa.UUID(), nullable=False),
        sa.Column("res_name", sa.String(length=255), nullable=True),
        sa.Column("pinned_version_id", sa.UUID(), nullable=True),
        sa.Column("linked_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["document_id"], ["dl_document.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["linked_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["pinned_version_id"], ["dl_document_version.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id", "res_model", "res_id", name="uq_dl_document_link_record"
        ),
    )
    op.create_index(
        op.f("ix_dl_document_link_company_id"),
        "dl_document_link",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_document_link_document_id"),
        "dl_document_link",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_dl_document_link_id"), "dl_document_link", ["id"], unique=False
    )
    op.create_index(
        "ix_dl_document_link_record",
        "dl_document_link",
        ["res_model", "res_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_dl_document_current_version_id", "dl_document", type_="foreignkey"
    )
    for table in (
        "dl_document_link",
        "dl_access_log",
        "dl_document_version",
        "dl_document_tag",
        "dl_folder_access",
        "dl_document",
        "dl_folder",
        "dl_tag",
        "dl_tag_category",
    ):
        op.drop_table(table)
