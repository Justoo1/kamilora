"""website: a company's public site

Kamilora Phase 7a: every ``web_*`` table of ``api/v1/website/models.py``:
the site and the hostnames it answers on, its media library, pages (draft
and published blocks) with their published versions, redirects, menus, news
posts, events, forms with what visitors sent, and daily visit counts. New
tables and enums; nothing existing changes.

Revision ID: d5f7b9c1e3a4
Revises: b8d0f2a4c6e1
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d5f7b9c1e3a4"
down_revision: str | Sequence[str] | None = "b8d0f2a4c6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Dropped in this order: a table before the ones it points at.
TABLES = (
    "web_page_views",
    "web_form_submissions",
    "web_forms",
    "web_nav_items",
    "web_page_versions",
    "web_redirects",
    "web_posts",
    "web_events",
    "web_sites",
    "web_pages",
    "web_media",
    "web_domains",
)

ENUMS = (
    "web_submission_status",
    "web_nav_location",
    "web_post_status",
    "web_post_kind",
    "web_page_status",
    "web_media_kind",
    "web_domain_kind",
)


def upgrade() -> None:
    op.create_table(
        "web_domains",
        sa.Column("hostname", sa.String(length=253), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("subdomain", "custom", name="web_domain_kind"),
            nullable=False,
        ),
        sa.Column("is_primary", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_check_error", sa.String(length=300), nullable=True),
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
        sa.UniqueConstraint("hostname", name="uq_web_domains_hostname"),
    )
    op.create_index(
        op.f("ix_web_domains_company_id"), "web_domains", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_web_domains_id"), "web_domains", ["id"], unique=False)
    op.create_index(
        "uq_web_domains_primary",
        "web_domains",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("is_primary"),
        sqlite_where=sa.text("is_primary"),
    )
    op.create_table(
        "web_forms",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "submit_label", sa.String(length=40), server_default="Send", nullable=False
        ),
        sa.Column(
            "success_message",
            sa.String(length=500),
            server_default="Thank you. We have received your message.",
            nullable=False,
        ),
        sa.Column(
            "notify_emails",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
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
        op.f("ix_web_forms_company_id"), "web_forms", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_web_forms_id"), "web_forms", ["id"], unique=False)
    op.create_index(
        "uq_web_forms_name",
        "web_forms",
        ["company_id", sa.literal_column("lower(name)")],
        unique=True,
    )
    op.create_table(
        "web_page_views",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("path", sa.String(length=300), nullable=False),
        sa.Column("views", sa.Integer(), server_default="0", nullable=False),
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
        sa.UniqueConstraint("company_id", "day", "path", name="uq_web_page_views_day"),
    )
    op.create_index(
        op.f("ix_web_page_views_company_id"),
        "web_page_views",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_web_page_views_id"), "web_page_views", ["id"], unique=False
    )
    op.create_table(
        "web_redirects",
        sa.Column("from_path", sa.String(length=300), nullable=False),
        sa.Column("to_path", sa.String(length=500), nullable=False),
        sa.Column("is_automatic", sa.Boolean(), server_default="false", nullable=False),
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
        op.f("ix_web_redirects_company_id"),
        "web_redirects",
        ["company_id"],
        unique=False,
    )
    op.create_index(op.f("ix_web_redirects_id"), "web_redirects", ["id"], unique=False)
    op.create_index(
        "uq_web_redirects_from",
        "web_redirects",
        ["company_id", "from_path"],
        unique=True,
    )
    op.create_table(
        "web_form_submissions",
        sa.Column("form_id", sa.UUID(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("submitter_name", sa.String(length=200), nullable=True),
        sa.Column("submitter_email", sa.String(length=254), nullable=True),
        sa.Column("search_text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "new",
                "read",
                "replied",
                "spam",
                "archived",
                name="web_submission_status",
            ),
            server_default="new",
            nullable=False,
        ),
        sa.Column("spam_reason", sa.String(length=100), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("page_path", sa.String(length=300), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=300), nullable=True),
        sa.Column("handled_by_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["form_id"], ["web_forms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["handled_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_form_submissions_company_id"),
        "web_form_submissions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_web_form_submissions_company_status",
        "web_form_submissions",
        ["company_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_web_form_submissions_form_id"),
        "web_form_submissions",
        ["form_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_web_form_submissions_id"), "web_form_submissions", ["id"], unique=False
    )
    op.create_table(
        "web_media",
        sa.Column(
            "kind", sa.Enum("image", "document", name="web_media_kind"), nullable=False
        ),
        sa.Column("storage_backend", sa.String(length=10), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column(
            "renditions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("alt_text", sa.String(length=300), nullable=True),
        sa.Column("uploaded_by_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_media_company_id"), "web_media", ["company_id"], unique=False
    )
    op.create_index(
        "ix_web_media_company_kind", "web_media", ["company_id", "kind"], unique=False
    )
    op.create_index(op.f("ix_web_media_id"), "web_media", ["id"], unique=False)
    op.create_index(
        op.f("ix_web_media_uploaded_by_id"),
        "web_media",
        ["uploaded_by_id"],
        unique=False,
    )
    op.create_table(
        "web_events",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("is_all_day", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("start_time", sa.String(length=5), nullable=True),
        sa.Column("end_time", sa.String(length=5), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("summary", sa.String(length=400), nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("cover_media_id", sa.UUID(), nullable=True),
        sa.Column("is_published", sa.Boolean(), server_default="false", nullable=False),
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
            "end_date IS NULL OR end_date >= start_date", name="ck_web_events_dates"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["cover_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_events_company_id"), "web_events", ["company_id"], unique=False
    )
    op.create_index(
        "ix_web_events_company_start",
        "web_events",
        ["company_id", "start_date"],
        unique=False,
    )
    op.create_index(op.f("ix_web_events_id"), "web_events", ["id"], unique=False)
    op.create_index(
        "uq_web_events_slug", "web_events", ["company_id", "slug"], unique=True
    )
    op.create_table(
        "web_pages",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("is_home", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "published", name="web_page_status"),
            server_default="draft",
            nullable=False,
        ),
        sa.Column(
            "draft_content",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "published_content", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "has_unpublished_changes",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("seo_title", sa.String(length=70), nullable=True),
        sa.Column("seo_description", sa.String(length=200), nullable=True),
        sa.Column("share_media_id", sa.UUID(), nullable=True),
        sa.Column("no_index", sa.Boolean(), server_default="false", nullable=False),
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
        sa.ForeignKeyConstraint(["published_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["share_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_pages_company_id"), "web_pages", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_web_pages_id"), "web_pages", ["id"], unique=False)
    op.create_index(
        "uq_web_pages_home",
        "web_pages",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("is_home"),
        sqlite_where=sa.text("is_home"),
    )
    op.create_index(
        "uq_web_pages_slug", "web_pages", ["company_id", "slug"], unique=True
    )
    op.create_table(
        "web_posts",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("news", "announcement", name="web_post_kind"),
            server_default="news",
            nullable=False,
        ),
        sa.Column("excerpt", sa.String(length=400), nullable=True),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("cover_media_id", sa.UUID(), nullable=True),
        sa.Column("is_pinned", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "scheduled", "published", name="web_post_status"),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("author_id", sa.UUID(), nullable=True),
        sa.Column("seo_description", sa.String(length=200), nullable=True),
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
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["cover_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_posts_company_id"), "web_posts", ["company_id"], unique=False
    )
    op.create_index(
        "ix_web_posts_company_status",
        "web_posts",
        ["company_id", "status", "published_at"],
        unique=False,
    )
    op.create_index(op.f("ix_web_posts_id"), "web_posts", ["id"], unique=False)
    op.create_index(
        "uq_web_posts_slug", "web_posts", ["company_id", "slug"], unique=True
    )
    op.create_table(
        "web_sites",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("tagline", sa.String(length=200), nullable=True),
        sa.Column("is_published", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "theme",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("logo_media_id", sa.UUID(), nullable=True),
        sa.Column("favicon_media_id", sa.UUID(), nullable=True),
        sa.Column(
            "contact",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "social",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("footer_text", sa.String(length=500), nullable=True),
        sa.Column("seo_title", sa.String(length=70), nullable=True),
        sa.Column("seo_description", sa.String(length=200), nullable=True),
        sa.Column("share_media_id", sa.UUID(), nullable=True),
        sa.Column("verification_tag", sa.String(length=200), nullable=True),
        sa.Column(
            "announcement_active", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("announcement_text", sa.String(length=300), nullable=True),
        sa.Column("announcement_link", sa.String(length=500), nullable=True),
        sa.Column(
            "maintenance_mode", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("maintenance_message", sa.String(length=500), nullable=True),
        sa.Column("submission_retention_days", sa.Integer(), nullable=True),
        sa.Column("ping_token", sa.String(length=64), nullable=False),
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
            "submission_retention_days IS NULL OR (submission_retention_days >= 1 AND submission_retention_days <= 3650)",
            name="ck_web_sites_retention",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["favicon_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["logo_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["share_media_id"], ["web_media.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_web_sites_company"),
    )
    op.create_index(
        op.f("ix_web_sites_company_id"), "web_sites", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_web_sites_id"), "web_sites", ["id"], unique=False)
    op.create_table(
        "web_nav_items",
        sa.Column(
            "location",
            sa.Enum("header", "footer", name="web_nav_location"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column("page_id", sa.UUID(), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "open_in_new_tab", sa.Boolean(), server_default="false", nullable=False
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
            "(page_id IS NOT NULL AND url IS NULL) OR (page_id IS NULL AND url IS NOT NULL)",
            name="ck_web_nav_items_target",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["page_id"], ["web_pages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["web_nav_items.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_web_nav_items_company_id"),
        "web_nav_items",
        ["company_id"],
        unique=False,
    )
    op.create_index(op.f("ix_web_nav_items_id"), "web_nav_items", ["id"], unique=False)
    op.create_index(
        op.f("ix_web_nav_items_page_id"), "web_nav_items", ["page_id"], unique=False
    )
    op.create_index(
        op.f("ix_web_nav_items_parent_id"), "web_nav_items", ["parent_id"], unique=False
    )
    op.create_table(
        "web_page_versions",
        sa.Column("page_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_by_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["page_id"], ["web_pages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["published_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("page_id", "number", name="uq_web_page_versions_number"),
    )
    op.create_index(
        op.f("ix_web_page_versions_company_id"),
        "web_page_versions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_web_page_versions_id"), "web_page_versions", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_web_page_versions_page_id"),
        "web_page_versions",
        ["page_id"],
        unique=False,
    )


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    for name in ENUMS:
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
