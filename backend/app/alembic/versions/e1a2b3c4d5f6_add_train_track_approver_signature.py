"""add_train_track_approver_signature

Revision ID: e1a2b3c4d5f6
Revises: d13653537c5a
Create Date: 2026-09-24

Hands-On Training and Curriculum documents now have independent Perform/Train
approver e-signatures (matching the Perform/Train approver security-group
split from d13653537c5a) instead of one combined approver signature.

Adds a Train-track signature slot to hr_signable_documents, mirroring the
existing approver_id/approver_signed_date/approver_signature columns (which
now mean "the Perform-track approver" for handson/curriculum, unchanged for
every other document type). Also tags hr_document_history rows with which
track was signed, so each track's audit snapshot is distinguishable.

Plain additive columns — no new Postgres ENUM type is introduced (track is
handled as a validated plain string, not a DB enum, consistent with how
track is already handled elsewhere in this module), so the "create the enum
type first" migration gotcha does not apply here.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "e1a2b3c4d5f6"
down_revision = "d13653537c5a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "hr_signable_documents",
        sa.Column("approver_train_id", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "hr_signable_documents",
        sa.Column(
            "approver_train_signed_date", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "hr_signable_documents",
        sa.Column("approver_train_signature", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_hr_signable_documents_approver_train_id",
        "hr_signable_documents",
        "users",
        ["approver_train_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "hr_document_history",
        sa.Column("track", sa.String(16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("hr_document_history", "track")

    op.drop_constraint(
        "fk_hr_signable_documents_approver_train_id",
        "hr_signable_documents",
        type_="foreignkey",
    )
    op.drop_column("hr_signable_documents", "approver_train_signature")
    op.drop_column("hr_signable_documents", "approver_train_signed_date")
    op.drop_column("hr_signable_documents", "approver_train_id")
