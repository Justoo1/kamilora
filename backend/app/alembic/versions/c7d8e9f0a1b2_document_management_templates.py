"""document management — Word templates

Revision ID: c7d8e9f0a1b2
Revises: ad4e5f6a7b89
Create Date: 2026-10-08

Step 2 of the document_management rebuild (`_odoo-modules/_rebuild/
document_management/TRACKER.md`): the registry of uploaded `.docx` templates
that Odoo's `export.to.word` was, bound to (entity, discriminator) and unique
per binding, plus the Odoo-id map the migration script keeps so a rerun
updates rather than duplicates.

Hand-authored. The files themselves live in `core/storage.py`; only their
keys are here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c7d8e9f0a1b2"
down_revision: str | Sequence[str] | None = "ad4e5f6a7b89"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENTITIES = ("study", "deviation")


def upgrade() -> None:
    entity_enum = sa.Enum(*ENTITIES, name="dm_template_entity_enum")
    entity_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "dm_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "entity",
            postgresql.ENUM(
                *ENTITIES, name="dm_template_entity_enum", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("discriminator", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("storage_backend", sa.String(32), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "tags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "unknown_tags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "invalid_tags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "uploaded_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "company_id", "entity", "discriminator", name="uq_dm_templates_binding"
        ),
    )
    op.create_index("ix_dm_templates_id", "dm_templates", ["id"])
    op.create_index(
        "ix_dm_templates_company_entity", "dm_templates", ["company_id", "entity"]
    )

    op.create_table(
        "dm_odoo_import_map",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.Integer(), nullable=False),
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dm_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "company_id", "odoo_model", "odoo_id", name="uq_dm_odoo_import_map"
        ),
    )
    op.create_index("ix_dm_odoo_import_map_id", "dm_odoo_import_map", ["id"])


def downgrade() -> None:
    op.drop_index("ix_dm_odoo_import_map_id", table_name="dm_odoo_import_map")
    op.drop_table("dm_odoo_import_map")
    op.drop_index("ix_dm_templates_company_entity", table_name="dm_templates")
    op.drop_index("ix_dm_templates_id", table_name="dm_templates")
    op.drop_table("dm_templates")
    sa.Enum(name="dm_template_entity_enum").drop(op.get_bind(), checkfirst=True)
