"""chatter — scheduled activities (CRM rebuild, stage B)

Revision ID: d9f1a3c5e7b2
Revises: c8e3f5a7b2d4
Create Date: 2026-10-13

Odoo's ``mail.activity`` for Kamilora: ``chatter_activity_types`` (seeded per
company at startup: Call / Email / Meeting / To-do) and ``chatter_activities``
on any record the chatter registry knows — polymorphic ``(res_model, res_id)``
with no FK, as ``chatter_messages`` is. Hand-authored; the enum is created
with checkfirst so a rerun after a partial failure is harmless.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d9f1a3c5e7b2"
down_revision: str | Sequence[str] | None = "c8e3f5a7b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

activity_status = postgresql.ENUM(
    "planned", "done", "cancelled", name="chatter_activity_status", create_type=False
)


def _uuid():
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    sa.Enum("planned", "done", "cancelled", name="chatter_activity_status").create(
        op.get_bind(), checkfirst=True
    )

    op.create_table(
        "chatter_activity_types",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "company_id",
            _uuid(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("icon", sa.String(32), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.UniqueConstraint("company_id", "name", name="uq_chatter_activity_type_name"),
    )
    op.create_index("ix_chatter_activity_types_id", "chatter_activity_types", ["id"])
    op.create_index(
        "ix_chatter_activity_types_company_id", "chatter_activity_types", ["company_id"]
    )

    op.create_table(
        "chatter_activities",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "company_id",
            _uuid(),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("res_model", sa.String(64), nullable=False),
        sa.Column("res_id", _uuid(), nullable=False),
        sa.Column(
            "activity_type_id",
            _uuid(),
            sa.ForeignKey("chatter_activity_types.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("summary", sa.String(255), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column(
            "assignee_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", activity_status, nullable=False, server_default="planned"),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "done_by_id",
            _uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminded_on", sa.Date(), nullable=True),
    )
    op.create_index("ix_chatter_activities_id", "chatter_activities", ["id"])
    op.create_index(
        "ix_chatter_activities_company_id", "chatter_activities", ["company_id"]
    )
    op.create_index(
        "ix_chatter_activities_record",
        "chatter_activities",
        ["res_model", "res_id", "status"],
    )
    op.create_index(
        "ix_chatter_activities_assignee",
        "chatter_activities",
        ["assignee_id", "status", "due_on"],
    )


def downgrade() -> None:
    op.drop_table("chatter_activities")
    op.drop_table("chatter_activity_types")
    sa.Enum(name="chatter_activity_status").drop(op.get_bind(), checkfirst=True)
