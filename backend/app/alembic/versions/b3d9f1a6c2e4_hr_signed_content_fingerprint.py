"""hr signed content fingerprint

Revision ID: b3d9f1a6c2e4
Revises: a7c4e2f91b30
Create Date: 2026-11-01

A fingerprint of what an HR document printed when the employee signed it. HR's
own edits void a signed document as they happen, but some of a document's
content is written elsewhere — an employee's SOP readings come from the SOP
Tracker (its API, bulk updates and Celery reconciliation), never through HR.
Comparing the fingerprint before a document is shown, printed or approved
catches every such change. Existing signatures start without one and are
baselined the first time they are checked.
"""

import sqlalchemy as sa
from alembic import op

revision = "b3d9f1a6c2e4"
down_revision = "a7c4e2f91b30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "hr_signable_documents",
        sa.Column("content_fingerprint", sa.String(length=80), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("hr_signable_documents", "content_fingerprint")
