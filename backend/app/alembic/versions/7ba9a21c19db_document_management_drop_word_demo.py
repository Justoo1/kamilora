"""document management — Word Demo taken out

Revision ID: 7ba9a21c19db
Revises: 028fe99dd19d
Create Date: 2026-10-16

Word Demo (Odoo's developer practice model, rebuilt in 45ae22bd3d62 at the
users' request) is taken out again at theirs (Nii, 2026-10-16: "we want to
take out word demo"). This drops its table and the import map's
`word_demo_id`, and deletes the templates bound to it and the `word.demo`
import rows. The deleted templates' .docx files stay in storage,
unreferenced: a migration has no storage client, and each is a few KB.

The `word_demo` value stays on `dm_template_entity_enum`: Postgres has no
DROP VALUE, and no row uses it after this. The downgrade rebuilds the empty
table and column; the deleted rows do not come back.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "7ba9a21c19db"
down_revision: str | Sequence[str] | None = "028fe99dd19d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM dm_odoo_import_map WHERE odoo_model = 'word.demo'")
    op.drop_column("dm_odoo_import_map", "word_demo_id")
    op.drop_index("ix_dm_word_demo_company_study", table_name="dm_word_demo")
    op.drop_index("ix_dm_word_demo_id", table_name="dm_word_demo")
    op.drop_table("dm_word_demo")
    # Compared as text: on a fresh database 45ae22bd3d62 adds the enum value in
    # this same transaction, and Postgres refuses a new enum value's use there
    # ("unsafe use of new value"), which a literal 'word_demo' would be.
    op.execute("DELETE FROM dm_templates WHERE entity::text = 'word_demo'")


def downgrade() -> None:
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
