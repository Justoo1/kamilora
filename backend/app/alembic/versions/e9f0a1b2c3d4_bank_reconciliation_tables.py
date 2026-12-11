"""bank reconciliation tables

Adds BankStatement, BankStatementLine, and BankStatementLineMove tables,
and extends account_move_lines with a bank_reconciled flag.

Revision ID: e9f0a1b2c3d4
Revises: d954c5e8419c
Create Date: 2026-06-10 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e9f0a1b2c3d4"
down_revision: Union[str, Sequence[str], None] = "d954c5e8419c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Add bank_reconciled to account_move_lines
    op.add_column(
        "account_move_lines",
        sa.Column(
            "bank_reconciled", sa.Boolean(), nullable=False, server_default="false"
        ),
    )
    op.create_index(
        "ix_account_move_lines_bank_reconciled",
        "account_move_lines",
        ["bank_reconciled"],
        unique=False,
    )

    # 2. bank_statements
    op.create_table(
        "bank_statements",
        sa.Column("journal_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column(
            "balance_start",
            sa.Numeric(precision=18, scale=6),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "balance_end_statement",
            sa.Numeric(precision=18, scale=6),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "state",
            postgresql.ENUM(
                "draft",
                "open",
                "reconciled",
                "cancelled",
                name="bank_statement_state_enum",
                create_type=True,
            ),
            nullable=False,
            server_default="draft",
        ),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_bank_statements_id"), "bank_statements", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_bank_statements_company_id"),
        "bank_statements",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statements_journal_id",
        "bank_statements",
        ["journal_id"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statements_company_state",
        "bank_statements",
        ["company_id", "state"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statements_company_date",
        "bank_statements",
        ["company_id", "date"],
        unique=False,
    )

    # 3. bank_statement_lines
    op.create_table(
        "bank_statement_lines",
        sa.Column("statement_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("payment_ref", sa.String(length=255), nullable=True),
        sa.Column("partner_id", sa.UUID(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column(
            "running_balance", sa.Numeric(precision=18, scale=6), nullable=True
        ),
        sa.Column("narration", sa.Text(), nullable=True),
        sa.Column(
            "is_reconciled", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column("move_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["statement_id"], ["bank_statements.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partners.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_bank_statement_lines_id"),
        "bank_statement_lines",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_bank_statement_lines_company_id"),
        "bank_statement_lines",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statement_lines_statement_id",
        "bank_statement_lines",
        ["statement_id"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statement_lines_is_reconciled",
        "bank_statement_lines",
        ["is_reconciled"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statement_lines_company_date",
        "bank_statement_lines",
        ["company_id", "date"],
        unique=False,
    )

    # 4. bank_statement_line_moves (junction)
    op.create_table(
        "bank_statement_line_moves",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("statement_line_id", sa.UUID(), nullable=False),
        sa.Column("move_line_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["statement_line_id"],
            ["bank_statement_lines.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["move_line_id"], ["account_move_lines.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_bank_statement_line_moves_statement_line_id",
        "bank_statement_line_moves",
        ["statement_line_id"],
        unique=False,
    )
    op.create_index(
        "ix_bank_statement_line_moves_move_line_id",
        "bank_statement_line_moves",
        ["move_line_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_bank_statement_line_moves_move_line_id",
        table_name="bank_statement_line_moves",
    )
    op.drop_index(
        "ix_bank_statement_line_moves_statement_line_id",
        table_name="bank_statement_line_moves",
    )
    op.drop_table("bank_statement_line_moves")

    op.drop_index(
        "ix_bank_statement_lines_company_date", table_name="bank_statement_lines"
    )
    op.drop_index(
        "ix_bank_statement_lines_is_reconciled", table_name="bank_statement_lines"
    )
    op.drop_index(
        "ix_bank_statement_lines_statement_id", table_name="bank_statement_lines"
    )
    op.drop_index(
        op.f("ix_bank_statement_lines_company_id"), table_name="bank_statement_lines"
    )
    op.drop_index(
        op.f("ix_bank_statement_lines_id"), table_name="bank_statement_lines"
    )
    op.drop_table("bank_statement_lines")

    op.drop_index("ix_bank_statements_company_date", table_name="bank_statements")
    op.drop_index("ix_bank_statements_company_state", table_name="bank_statements")
    op.drop_index("ix_bank_statements_journal_id", table_name="bank_statements")
    op.drop_index(
        op.f("ix_bank_statements_company_id"), table_name="bank_statements"
    )
    op.drop_index(op.f("ix_bank_statements_id"), table_name="bank_statements")
    op.drop_table("bank_statements")
    op.execute("DROP TYPE IF EXISTS bank_statement_state_enum")

    op.drop_index(
        "ix_account_move_lines_bank_reconciled", table_name="account_move_lines"
    )
    op.drop_column("account_move_lines", "bank_reconciled")
