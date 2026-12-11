"""QADM deviation / NCR / CAPA numbers get their own prefixes (QDEV-/QNCR-/QCAPA-)

QADM and the Deviation Tracker each seeded DEV-, NCR- and CAPA- sequences
from independent no-gap counters (qadm_* vs dvt_* codes), so the same number
— DEV-2026-0001 — could identify two different records in two modules. That
breaks every "look it up by its number" path: a user, an inspector, and the AI
Assistant, which routed a Deviation Tracker question to QADM because QADM
claimed DEV-.

The Deviation Tracker keeps DEV-/NCR-/CAPA- (it holds the records users
already quote); QADM's series move to QDEV-/QNCR-/QCAPA-. sequences/seed.py
now seeds the new prefixes, but the seeder never touches an existing row, so
this migration rewrites the rows already seeded per company.

Only rows still carrying the exact old default are changed — a tenant that
customised its prefix keeps it. Counters (number_next, date ranges) are not
touched, and no record is renumbered: numbers already issued are part of the
GxP record and stay as they are.

Hand-written data migration.

Revision ID: d5f2a9c4b81e
Revises: c3e8b1f0a7d4
Create Date: 2026-10-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5f2a9c4b81e"
down_revision: str | Sequence[str] | None = "c3e8b1f0a7d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# code → (old default prefix, new prefix)
_CHANGES = {
    "qadm_deviation": ("DEV-%(range_year)s-", "QDEV-%(range_year)s-"),
    "qadm_ncr": ("NCR-%(range_year)s-", "QNCR-%(range_year)s-"),
    "qadm_capa": ("CAPA-%(range_year)s-", "QCAPA-%(range_year)s-"),
}

_UPDATE = sa.text(
    "UPDATE sequences SET prefix = :to_prefix WHERE code = :code AND prefix = :from_prefix"
)


def upgrade() -> None:
    bind = op.get_bind()
    for code, (old, new) in _CHANGES.items():
        bind.execute(_UPDATE, {"code": code, "from_prefix": old, "to_prefix": new})


def downgrade() -> None:
    bind = op.get_bind()
    for code, (old, new) in _CHANGES.items():
        bind.execute(_UPDATE, {"code": code, "from_prefix": new, "to_prefix": old})
