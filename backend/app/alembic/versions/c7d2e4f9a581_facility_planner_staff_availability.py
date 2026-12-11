"""facility study planner: consultant terms and staff day preferences

Revision ID: c7d2e4f9a581
Revises: b3f6a9d1e472
Create Date: 2026-11-29 12:00:00.000000

docs/FACILITY_STUDY_PLANNER_DESIGN.md, phase 3 follow-up. Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c7d2e4f9a581"
down_revision: str | Sequence[str] | None = "b3f6a9d1e472"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "facility_consultant_terms",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("available_from", sa.Date(), nullable=True),
        sa.Column("available_to", sa.Date(), nullable=True),
        sa.Column("weekdays", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_resort", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "user_id", name="uq_facility_consultant_terms_user"
        ),
    )
    for col in ("company_id", "id"):
        op.create_index(
            op.f(f"ix_facility_consultant_terms_{col}"),
            "facility_consultant_terms",
            [col],
        )

    op.create_table(
        "facility_staff_preferences",
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for col in ("company_id", "id", "user_id"):
        op.create_index(
            op.f(f"ix_facility_staff_preferences_{col}"),
            "facility_staff_preferences",
            [col],
        )


def downgrade() -> None:
    op.drop_table("facility_staff_preferences")
    op.drop_table("facility_consultant_terms")
