"""add sop_version_state 'awaiting_owner'

Revision ID: d6f8b0c2e4a5
Revises: c5e7a9b1d3f4
Create Date: 2026-11-11 00:00:00.000000

A version submitted by someone who does not own its document waits in
'awaiting_owner' for the document owner's author signature before it goes to
review or the approval queue. Additive: no existing row changes state.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d6f8b0c2e4a5"
down_revision: str | Sequence[str] | None = "c5e7a9b1d3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block. Alembic
    # wraps migrations in one, so commit it first (as 86ca295a202c does).
    op.execute("COMMIT")
    op.execute(
        "ALTER TYPE sop_version_state ADD VALUE IF NOT EXISTS 'awaiting_owner' "
        "BEFORE 'in_review'"
    )


def downgrade() -> None:
    # PostgreSQL cannot drop one enum value: rebuild the type without it. A
    # version waiting for its owner's signature goes back to draft, the state
    # it was submitted from, so its submitter can submit it again.
    op.execute("COMMIT")
    op.execute("UPDATE sop_versions SET state = 'draft' WHERE state = 'awaiting_owner'")
    op.execute(
        "UPDATE sop_versions SET prior_state = 'draft' "
        "WHERE prior_state = 'awaiting_owner'"
    )
    op.execute("ALTER TYPE sop_version_state RENAME TO sop_version_state_old")
    op.execute(
        "CREATE TYPE sop_version_state AS ENUM "
        "('draft', 'in_review', 'inqueue', 'approved', 'rejected', 'edit')"
    )
    op.execute(
        "ALTER TABLE sop_versions ALTER COLUMN state TYPE sop_version_state "
        "USING state::text::sop_version_state"
    )
    op.execute(
        "ALTER TABLE sop_versions ALTER COLUMN prior_state TYPE sop_version_state "
        "USING prior_state::text::sop_version_state"
    )
    op.execute("DROP TYPE sop_version_state_old")
