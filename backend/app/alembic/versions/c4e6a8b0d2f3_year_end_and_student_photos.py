"""year-end tools and student photos

Kamilora Phase 11. ``sch_classes.previous_class_id``: the class a copy was
made from (next year's Primary 3A remembers this year's), which the year-end
timetable copy and the repeat target follow. ``sch_students`` gains a photo:
the stored image (``photo_backend``/``photo_key``), a small square JPEG kept
in the row (``photo_thumb``) for lists, registers and the offline bundle, and
``photo_updated_at``. ``exm_settings.report_card_photos`` prints the photo on
report cards (on by default).

Revision ID: c4e6a8b0d2f3
Revises: b3d5f7a9c1e2
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4e6a8b0d2f3"
down_revision: str | Sequence[str] | None = "b3d5f7a9c1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sch_classes",
        sa.Column("previous_class_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_sch_classes_previous_class",
        "sch_classes",
        "sch_classes",
        ["previous_class_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_sch_classes_previous_class_id", "sch_classes", ["previous_class_id"]
    )

    op.add_column(
        "sch_students", sa.Column("photo_backend", sa.String(8), nullable=True)
    )
    op.add_column("sch_students", sa.Column("photo_key", sa.String(255), nullable=True))
    op.add_column(
        "sch_students", sa.Column("photo_thumb", sa.LargeBinary(), nullable=True)
    )
    op.add_column(
        "sch_students",
        sa.Column("photo_updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "exm_settings",
        sa.Column(
            "report_card_photos",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("exm_settings", "report_card_photos")
    op.drop_column("sch_students", "photo_updated_at")
    op.drop_column("sch_students", "photo_thumb")
    op.drop_column("sch_students", "photo_key")
    op.drop_column("sch_students", "photo_backend")
    op.drop_index("ix_sch_classes_previous_class_id", table_name="sch_classes")
    op.drop_constraint(
        "fk_sch_classes_previous_class", "sch_classes", type_="foreignkey"
    )
    op.drop_column("sch_classes", "previous_class_id")
