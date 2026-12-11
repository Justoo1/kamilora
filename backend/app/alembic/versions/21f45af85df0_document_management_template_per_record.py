"""document management — one template per document per record, plus a default

Revision ID: 21f45af85df0
Revises: fc24a53ed1c6
Create Date: 2026-10-17

Nii, 2026-10-17: "one template per document per record, plus an optional
default for every other record". A template whose Record is set serves that
study or deviation; one with no Record is the document's default for every
other. The one-template-per-document constraint becomes two partial unique
indexes: one template per (document, record), and one default per document.
Existing templates have no Record, or one each, so none clash.

The downgrade restores one template per document: it keeps each document's
default (or, without one, its oldest template) and deletes the rest; their
.docx files stay in storage, unreferenced.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "21f45af85df0"
down_revision: str | Sequence[str] | None = "fc24a53ed1c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_dm_templates_binding", "dm_templates", type_="unique")
    op.create_index(
        "uq_dm_templates_record",
        "dm_templates",
        ["company_id", "discriminator", "sample_record_id"],
        unique=True,
        postgresql_where=sa.text("sample_record_id IS NOT NULL"),
    )
    op.create_index(
        "uq_dm_templates_default",
        "dm_templates",
        ["company_id", "discriminator"],
        unique=True,
        postgresql_where=sa.text("sample_record_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_dm_templates_default", table_name="dm_templates")
    op.drop_index("uq_dm_templates_record", table_name="dm_templates")
    op.execute(
        """
        DELETE FROM dm_templates t
        USING dm_templates keep
        WHERE keep.company_id = t.company_id
          AND keep.discriminator = t.discriminator
          AND keep.id <> t.id
          AND t.sample_record_id IS NOT NULL
          AND (keep.sample_record_id IS NULL OR keep.uploaded_at < t.uploaded_at
               OR (keep.uploaded_at = t.uploaded_at AND keep.id < t.id))
        """
    )
    op.create_unique_constraint(
        "uq_dm_templates_binding",
        "dm_templates",
        ["company_id", "entity", "discriminator"],
    )
