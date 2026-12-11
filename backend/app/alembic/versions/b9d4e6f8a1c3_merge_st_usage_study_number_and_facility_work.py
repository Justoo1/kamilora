"""merge substance tracker study number with the Facility study planner

`c7e2a9d4b6f1` (st_substance_usage.study_number) and the planner chain ending
at `d8e3f5a1b692` (facility work) both grew from `f3a5c7e9b1d4`. See
`ae101850b772` for why the two are joined here rather than one repointed.

No DDL — a merge point only reunites the graph.

Revision ID: b9d4e6f8a1c3
Revises: c7e2a9d4b6f1, d8e3f5a1b692
Create Date: 2026-12-01
"""

from collections.abc import Sequence

revision: str = "b9d4e6f8a1c3"
down_revision: str | Sequence[str] | None = ("c7e2a9d4b6f1", "d8e3f5a1b692")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
