"""ai_pending_actions.target_fingerprint — stale-write guard for auto writes

AI Assistant auto catalog (Tier 0), Phase 4: an update proposed through the
generic update_record surface against a module with no entity descriptor is
executed by calling the module's own route. The approval card shows an
old → new diff of the record as it was when proposed; this column freezes a
SHA-256 of that record so approval can refuse to write if it has changed since
("record changed since proposal, re-preview"). Most update routes expose no
updated_at/version, so a fingerprint of the GET body is the one check that
works for all of them.

Nullable with no default: every existing pending action, and every proposal
that is not an auto-catalog update, carries no fingerprint.

Hand-written — autogenerate picks up unrelated in-flight drift from other
modules on this branch (house gotcha; see the Phase 0 ai_assistant migration).

Revision ID: c3e8b1f0a7d4
Revises: a9c4e7d12f58
Create Date: 2026-10-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3e8b1f0a7d4"
down_revision: str | Sequence[str] | None = "a9c4e7d12f58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_pending_actions",
        sa.Column("target_fingerprint", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_pending_actions", "target_fingerprint")
