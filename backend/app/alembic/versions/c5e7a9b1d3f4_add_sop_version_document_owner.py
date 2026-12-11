"""add sop_versions.document_owner_id

Revision ID: c5e7a9b1d3f4
Revises: b7d2e6a1f453
Create Date: 2026-11-11 00:00:00.000000

Each SOP version remembers who owned its document when the version was
prepared: the name printed beside "Prepared by". Until now the print used
sop_versions.owner_id, which is whoever raised the revision (the submitter);
on 118 US versions that is not the document owner who signed as author.

Existing rows: the person recorded on the version's author signature (on the
versions that came from Odoo that is the document owner of the time, as
Odoo's own print shows), else the document's present owner. Additive and
nullable: code that does not know the column is unaffected, and readers fall
back to owner_id where it is empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5e7a9b1d3f4"
down_revision: str | Sequence[str] | None = "b7d2e6a1f453"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sop_versions",
        sa.Column("document_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_sop_versions_document_owner_id_users",
        "sop_versions",
        "users",
        ["document_owner_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE sop_versions v
        SET document_owner_id = COALESCE(
            (SELECT s.signed_by_user_id FROM sop_signatures s
              WHERE s.version_id = v.id AND s.kind = 'submitter'),
            (SELECT d.owner_id FROM sop_documents d WHERE d.id = v.document_id)
        )
        WHERE v.document_owner_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_sop_versions_document_owner_id_users", "sop_versions", type_="foreignkey"
    )
    op.drop_column("sop_versions", "document_owner_id")
