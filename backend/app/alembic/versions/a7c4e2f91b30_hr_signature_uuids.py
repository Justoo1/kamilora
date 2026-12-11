"""hr signature uuids

Revision ID: a7c4e2f91b30
Revises: 2f6d8ea21df7
Create Date: 2026-10-31

Every signature printed on a PDF report now carries its ID underneath it,
DocuSign style. sop_signatures / qadm_signature / dvt_signature rows already
have one (their primary key); hr_signable_documents keeps its three signatures
as columns on one row, so each signature slot gets its own UUID column here.
The model issues a fresh one whenever the matching *_signature column is
written. Signatures already on file are backfilled so existing reports print
an ID too.
"""

import sqlalchemy as sa
from alembic import op

revision = "a7c4e2f91b30"
down_revision = "2f6d8ea21df7"
branch_labels = None
depends_on = None

_SLOTS = ("employee", "approver", "approver_train")


def upgrade() -> None:
    for slot in _SLOTS:
        op.add_column(
            "hr_signable_documents",
            sa.Column(f"{slot}_signature_uuid", sa.UUID(), nullable=True),
        )
        op.execute(
            f"UPDATE hr_signable_documents SET {slot}_signature_uuid = gen_random_uuid() "
            f"WHERE {slot}_signature IS NOT NULL AND {slot}_signature <> ''"
        )


def downgrade() -> None:
    for slot in reversed(_SLOTS):
        op.drop_column("hr_signable_documents", f"{slot}_signature_uuid")
