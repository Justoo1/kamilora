"""merge heads: inventory module + sop tracker bug fixes

PR #193 (SOP bug fixes) and PR #192 (inventory module) both branched from
``9a97e8146973`` and merged into develop six minutes apart, leaving two heads:
``e5f2a3b4c6d7`` (backfill sop_versions.locked) and ``b7e3d09c5142`` (picking
types unique by sequence). ``alembic upgrade head`` cannot resolve that, so the
staging deploy failed on boot.

The two branches touch disjoint tables — sop_document_types / sop_versions on
one side, stock and picking tables on the other — so this is a no-op merge that
rejoins the history into a single head.

Revision ID: 64a37bee67e7
Revises: b7e3d09c5142, e5f2a3b4c6d7
Create Date: 2026-08-10
"""

from collections.abc import Sequence

revision: str = "64a37bee67e7"
down_revision: str | Sequence[str] | None = ("b7e3d09c5142", "e5f2a3b4c6d7")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
