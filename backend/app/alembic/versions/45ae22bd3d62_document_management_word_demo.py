"""document management — Word Demo

Revision ID: 45ae22bd3d62
Revises: c7d8e9f0a1b2
Create Date: 2026-10-08

Odoo's "Word Demo" tab (`word.demo`), rebuilt at Nii's request (SPEC q11):
its table, a `word_demo` value on the template entity enum so a template can
be bound to it, and an import-map column for `word.demo` rows.

Hand-authored. The enum value is added with IF NOT EXISTS so a rerun after a
partial failure is harmless; Postgres cannot drop an enum value, so the
downgrade leaves it in place (unused).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "45ae22bd3d62"
down_revision: str | Sequence[str] | None = "c7d8e9f0a1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE dm_template_entity_enum ADD VALUE IF NOT EXISTS 'word_demo'")

    op.create_table(
        "dm_word_demo",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("study_number", sa.String(64), nullable=False),
        sa.Column("x_day", sa.Integer(), nullable=False),
        sa.Column("dose_route", sa.String(255), nullable=False),
        sa.Column("test_substance_name", sa.String(255), nullable=False),
        sa.Column("client_company_name", sa.String(255), nullable=False),
        sa.Column("client_street", sa.String(255), nullable=False),
        sa.Column("client_city", sa.String(128), nullable=False),
        sa.Column("client_state_zip", sa.String(64), nullable=False),
        sa.Column("client_country", sa.String(128), nullable=False),
        sa.Column("client_project_number", sa.String(128), nullable=True),
        sa.Column("client_sponsor_representative", sa.String(255), nullable=False),
        sa.Column("study_director_name", sa.String(255), nullable=False),
        sa.Column("species_strain", sa.String(255), nullable=False),
        sa.Column("docs_type", sa.String(16), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")
        ),
        sa.CheckConstraint(
            "docs_type IS NULL OR docs_type IN ('Adult', 'Youth', 'Child')",
            name="ck_dm_word_demo_docs_type",
        ),
    )
    op.create_index("ix_dm_word_demo_id", "dm_word_demo", ["id"])
    op.create_index(
        "ix_dm_word_demo_company_study", "dm_word_demo", ["company_id", "study_number"]
    )

    op.add_column(
        "dm_odoo_import_map",
        sa.Column(
            "word_demo_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dm_word_demo.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("dm_odoo_import_map", "word_demo_id")
    op.drop_index("ix_dm_word_demo_company_study", table_name="dm_word_demo")
    op.drop_index("ix_dm_word_demo_id", table_name="dm_word_demo")
    op.drop_table("dm_word_demo")
    # The enum keeps 'word_demo': Postgres has no DROP VALUE. Delete any
    # template still bound to it first if the value must not be used.
    op.execute("DELETE FROM dm_templates WHERE entity = 'word_demo'")
