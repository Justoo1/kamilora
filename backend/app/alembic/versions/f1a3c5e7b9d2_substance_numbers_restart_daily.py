"""substance tracker numbers whose format carries the day restart daily

A Substance Tracker number such as ``R261205-01`` is the register prefix, the
date the substance was registered and a counter for that day. The four
``st_*`` sequences were seeded to restart yearly, so once a region's format
gained the date (Settings → Sequences) the counter ran on across days:
``R261204-15``, ``R261205-16``, ``R261205-17`` instead of starting at ``-01``
each morning.

This switches those sequences to restart daily -- only where the format
actually carries the day (``%(day)s`` or ``%(doy)s``, in any of their
draw/range/current spellings). A format without the date has to keep one
running counter, or a daily restart would hand out the same number every day.

The old [Jan 1, Dec 31] counter rows are left in place: the sequences engine
no longer treats a range wider than the current restart period as covering a
date, so they simply stop being drawn from.

Revision ID: f1a3c5e7b9d2
Revises: c9e1a3b5d7f2
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f1a3c5e7b9d2"
down_revision: str | Sequence[str] | None = "c9e1a3b5d7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        r"""
        UPDATE sequences
        SET restart_number = 'daily'::sequence_restart_period_enum
        WHERE code IN (
                'st_test_article',
                'st_reagent',
                'st_controlled_substance',
                'st_veterinary_medicine'
            )
          AND restart_number <> 'daily'::sequence_restart_period_enum
          AND (prefix || suffix) ~ '%\((range_|current_)?(day|doy)\)s'
        """
    )


def downgrade() -> None:
    # Data-only. Which rows were yearly (or never restarting) before cannot be
    # told apart from ones an administrator set to daily since, so nothing is
    # reverted; set a sequence's restart in Settings → Sequences if needed.
    pass
