"""test management — study records point at Study Radar and Substance Tracker

Revision ID: a7b9c3d4e5f6
Revises: f6a8b2c3d4e5
Create Date: 2026-10-05

Odoo linked a study record to its ``study`` model and to ``test_substance``.
Kamilora stored both as text because, when this module was built, Study Radar had
no backend. It has one now, and Substance Tracker holds the register, so:

* ``study_reference_id`` — the column already existed, unenforced — gains a
  foreign key to ``sr_study`` (SET NULL) and an index. Any value that points
  at no study is nulled first; the typed study number beside it is what the
  record meant, and it stays.
* ``substance_id`` is new, a foreign key to ``st_substance`` (SET NULL). The
  typed ``substance_name`` stays beside it, for the import and for articles
  the register does not hold.

Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7b9c3d4e5f6"
down_revision: str | Sequence[str] | None = "f6a8b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "tms_study_assignments"


def upgrade() -> None:
    # Dangling references would fail the constraint; the study number typed
    # alongside is the record of what the animal was on, so nulling the id
    # loses nothing the users ever saw.
    op.execute(
        f"UPDATE {TABLE} SET study_reference_id = NULL "
        "WHERE study_reference_id IS NOT NULL "
        "AND study_reference_id NOT IN (SELECT id FROM sr_study)"
    )
    op.create_foreign_key(
        "fk_tms_study_assignments_study",
        TABLE,
        "sr_study",
        ["study_reference_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_tms_study_assignments_study_reference_id",
        TABLE,
        ["study_reference_id"],
    )

    op.add_column(
        TABLE,
        sa.Column("substance_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_tms_study_assignments_substance",
        TABLE,
        "st_substance",
        ["substance_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_tms_study_assignments_substance_id", TABLE, ["substance_id"])


def downgrade() -> None:
    op.drop_index("ix_tms_study_assignments_substance_id", table_name=TABLE)
    op.drop_constraint("fk_tms_study_assignments_substance", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "substance_id")
    op.drop_index("ix_tms_study_assignments_study_reference_id", table_name=TABLE)
    op.drop_constraint("fk_tms_study_assignments_study", TABLE, type_="foreignkey")
