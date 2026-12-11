"""veterinary: vet_case_records (a colony record entered from a case)

Revision ID: d6f8b0c2e4a7
Revises: c5e7a9b1d3f6
Create Date: 2026-11-18 00:00:03.000000

Veterinary Care now enters an animal's health records (vaccinations, physical
exams, temperatures, ...) through Test Management's own services. When one is
entered from a case, this table says which case. The record stays in its
`tms_*` table; it is addressed here by kind and id with no foreign key, so
Test Management keeps no dependency on this module. One new table; nothing
existing changes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6f8b0c2e4a7"
down_revision: str | Sequence[str] | None = "c5e7a9b1d3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vet_case_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("test_system_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("record_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["case_id"], ["vet_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["test_system_id"], ["tms_test_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "record_id", name="uq_vet_case_record"),
    )
    op.create_index("ix_vet_case_records_id", "vet_case_records", ["id"])
    op.create_index(
        "ix_vet_case_records_company_id", "vet_case_records", ["company_id"]
    )
    op.create_index("ix_vet_case_records_case_id", "vet_case_records", ["case_id"])
    op.create_index(
        "ix_vet_case_records_test_system_id", "vet_case_records", ["test_system_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_vet_case_records_test_system_id", table_name="vet_case_records")
    op.drop_index("ix_vet_case_records_case_id", table_name="vet_case_records")
    op.drop_index("ix_vet_case_records_company_id", table_name="vet_case_records")
    op.drop_index("ix_vet_case_records_id", table_name="vet_case_records")
    op.drop_table("vet_case_records")
