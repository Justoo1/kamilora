"""tms: drop Implant (the table and the animal's implant date)

Revision ID: 79edb48232c9
Revises: 2024971989fa
Create Date: 2026-11-08

The users removed the Implant tab from the animal page (the users' UPDATES list,
2026-09-14), and its column stayed "so nothing recorded is lost"
(7e4a91c05d3b). The Odoo data the colony is migrated from settles it: the
live build holds 19 implant checks, every one of an animal since deleted, and
nine implant dates, all on animals dead since 2020-09-26. Nii, 2026-11-08:
remove it altogether, not hide it. The `tms_tristate` type stays: protein
dosed and surgery attempted use it.

**Data goes with the table.** `tms_implant_checks` is empty on every Kamilora
database (nothing ever wrote to it outside tests), and `implant_date` is set
on no Kamilora row (the import stops bringing it). The downgrade puts both back,
empty.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "79edb48232c9"
down_revision: str | Sequence[str] | None = "2024971989fa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_table("tms_implant_checks")
    op.drop_column("tms_test_systems", "implant_date")


def downgrade() -> None:
    """Downgrade schema: the table and the column come back, empty."""
    op.add_column(
        "tms_test_systems", sa.Column("implant_date", sa.Date(), nullable=True)
    )
    op.create_table(
        "tms_implant_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("test_system_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.Column(
            "is_functioning",
            postgresql.ENUM(name="tms_tristate", create_type=False),
            nullable=True,
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("checked_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_tms_implant_checks_company_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["test_system_id"],
            ["tms_test_systems.id"],
            name="fk_tms_implant_checks_test_system_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["checked_by_id"],
            ["users.id"],
            name="fk_tms_implant_checks_checked_by_id",
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_tms_implant_checks_company_id", "tms_implant_checks", ["company_id"]
    )
    op.create_index(
        "ix_tms_implant_checks_test_system_id",
        "tms_implant_checks",
        ["test_system_id"],
    )
    op.create_index(
        "ix_tms_implant_checks_checked_on", "tms_implant_checks", ["checked_on"]
    )
