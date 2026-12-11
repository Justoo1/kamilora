"""add sop reviewer state and signature kind

Adds the ``in_review`` value to ``sop_version_state`` and the ``reviewer``
value to ``sop_signature_kind``, backing the optional reviewer sign-off
sub-feature (gated by FEATURE_SOP_REVIEWER — see
api/v1/sop_tracker/services/versions.py). Both values are inert until a
region turns the flag on: submit_version only routes a version through
`in_review` when the flag is set, otherwise it goes straight to `inqueue`
exactly as before.

Revision ID: 86ca295a202c
Revises: 791fda1f4eb2
Create Date: 2026-09-29

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "86ca295a202c"
down_revision: str | Sequence[str] | None = "791fda1f4eb2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block. Alembic
    # wraps migrations in a transaction, so commit it first and run each DDL
    # statement on the raw connection with autocommit.
    op.execute("COMMIT")
    op.execute(
        "ALTER TYPE sop_version_state ADD VALUE IF NOT EXISTS 'in_review' BEFORE 'inqueue'"
    )
    op.execute("COMMIT")
    op.execute(
        "ALTER TYPE sop_signature_kind ADD VALUE IF NOT EXISTS 'reviewer' BEFORE 'approver'"
    )


def downgrade() -> None:
    # PostgreSQL cannot drop a single enum value — rebuild both types without
    # the new members. Any in-flight `in_review` version is put back in
    # `draft` (its pre-submit state); any `reviewer` signature is deleted
    # rather than remapped to `submitter`, since a version can already have
    # its own submitter signature and (version_id, kind) is unique.
    op.execute("COMMIT")

    op.execute("UPDATE sop_versions SET state = 'draft' WHERE state = 'in_review'")
    op.execute("UPDATE sop_versions SET prior_state = 'draft' WHERE prior_state = 'in_review'")
    op.execute("ALTER TYPE sop_version_state RENAME TO sop_version_state_old")
    op.execute(
        "CREATE TYPE sop_version_state AS ENUM "
        "('draft', 'inqueue', 'approved', 'rejected', 'edit')"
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

    op.execute("DELETE FROM sop_signatures WHERE kind = 'reviewer'")
    op.execute("ALTER TYPE sop_signature_kind RENAME TO sop_signature_kind_old")
    op.execute("CREATE TYPE sop_signature_kind AS ENUM ('submitter', 'approver')")
    op.execute(
        "ALTER TABLE sop_signatures ALTER COLUMN kind TYPE sop_signature_kind "
        "USING kind::text::sop_signature_kind"
    )
    op.execute("DROP TYPE sop_signature_kind_old")
