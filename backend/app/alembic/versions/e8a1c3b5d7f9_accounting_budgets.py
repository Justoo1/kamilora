"""accounting: budgets and budget lines

Kamilora Phase 5: ``acc_budgets`` (a name, a date range, draft / approved /
cancelled, notes; Chatter-enabled) and ``acc_budget_lines`` (one amount per
income or expense account per budget), both in ``api/v1/accounting/models.py``.
New tables and one new enum; nothing existing changes.

Revision ID: e8a1c3b5d7f9
Revises: d3f5a7c9e1b4
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8a1c3b5d7f9"
down_revision: str | Sequence[str] | None = "d3f5a7c9e1b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BUDGET_STATE = postgresql.ENUM(
    "draft", "approved", "cancelled", name="acc_budget_state", create_type=False
)


def _base_columns() -> list[sa.Column]:
    """``BaseModel``'s columns: company, id and timestamps."""
    return [
        sa.Column("company_id", sa.UUID(), nullable=True),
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
    # The type first, explicitly (CLAUDE.md "Alembic enums"); the column below
    # refers to it with create_type=False so it is not created twice.
    postgresql.ENUM("draft", "approved", "cancelled", name="acc_budget_state").create(
        op.get_bind(), checkfirst=True
    )

    op.create_table(
        "acc_budgets",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("state", BUDGET_STATE, server_default="draft", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        *_base_columns(),
        sa.CheckConstraint("date_to >= date_from", name="ck_acc_budgets_date_order"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_acc_budgets_company_id"), "acc_budgets", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_acc_budgets_id"), "acc_budgets", ["id"], unique=False)
    op.create_index(
        "ix_acc_budgets_company_state",
        "acc_budgets",
        ["company_id", "state"],
        unique=False,
    )
    op.create_index(
        "uq_acc_budgets_name",
        "acc_budgets",
        ["company_id", sa.literal_column("lower(name)")],
        unique=True,
    )

    op.create_table(
        "acc_budget_lines",
        sa.Column("budget_id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column(
            "amount",
            sa.Numeric(precision=12, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("note", sa.String(length=255), nullable=True),
        *_base_columns(),
        sa.CheckConstraint("amount >= 0", name="ck_acc_budget_lines_amount"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["budget_id"], ["acc_budgets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "budget_id", "account_id", name="uq_acc_budget_lines_budget_account"
        ),
    )
    op.create_index(
        "ix_acc_budget_lines_account", "acc_budget_lines", ["account_id"], unique=False
    )
    op.create_index(
        "ix_acc_budget_lines_budget", "acc_budget_lines", ["budget_id"], unique=False
    )
    op.create_index(
        op.f("ix_acc_budget_lines_company_id"),
        "acc_budget_lines",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_acc_budget_lines_id"), "acc_budget_lines", ["id"], unique=False
    )


def downgrade() -> None:
    op.drop_table("acc_budget_lines")
    op.drop_table("acc_budgets")
    postgresql.ENUM(name="acc_budget_state").drop(op.get_bind(), checkfirst=True)
