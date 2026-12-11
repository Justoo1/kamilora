"""supply ordering — animal orders as read-only history

Revision ID: ad4e5f6a7b89
Revises: 9c5d1e2f3a67
Create Date: 2026-10-07

Decision 10 of the supply_ordering rebuild: Odoo's `study.animal_order` flow
stopped in May 2022 (85 rows) and is not rebuilt; the rows are imported into
this table so a study's record still says what was asked for. Every Odoo
reference (species, strain, director, duration, room, characteristics) is
text — there is nothing to keep in step with. Written only by the importer.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "ad4e5f6a7b89"
down_revision: str | Sequence[str] | None = "9c5d1e2f3a67"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "so_animal_order_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("odoo_name", sa.String(64), nullable=True),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("study_number", sa.String(32), nullable=True),
        sa.Column("study_director_name", sa.String(255), nullable=True),
        sa.Column("species", sa.String(100), nullable=True),
        sa.Column("strain", sa.String(100), nullable=True),
        sa.Column(
            "is_glp", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("male_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("female_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("male_characteristics", sa.Text(), nullable=True),
        sa.Column("female_characteristics", sa.Text(), nullable=True),
        sa.Column("duration", sa.String(100), nullable=True),
        sa.Column("date_needed", sa.Date(), nullable=True),
        sa.Column("date_release", sa.Date(), nullable=True),
        sa.Column("date_study_start", sa.Date(), nullable=True),
        sa.Column("request_number", sa.String(64), nullable=True),
        sa.Column("room", sa.String(100), nullable=True),
        sa.Column("date_scheduled_arrival", sa.Date(), nullable=True),
        sa.Column("state", sa.String(32), nullable=True),
        sa.Column("status_label", sa.String(64), nullable=True),
        sa.Column(
            "item_request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("so_item_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("ordered_by_name", sa.String(255), nullable=True),
        sa.Column("odoo_created_at", sa.DateTime(timezone=True), nullable=True),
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
    )
    op.create_index("ix_so_animal_order_history_id", "so_animal_order_history", ["id"])
    op.create_index(
        "ix_so_animal_order_history_company_id",
        "so_animal_order_history",
        ["company_id"],
    )
    op.create_index(
        "ix_so_animal_order_history_company",
        "so_animal_order_history",
        ["company_id", "date_needed"],
    )
    op.create_index(
        "ix_so_animal_order_history_study_id", "so_animal_order_history", ["study_id"]
    )


def downgrade() -> None:
    for name in (
        "ix_so_animal_order_history_study_id",
        "ix_so_animal_order_history_company",
        "ix_so_animal_order_history_company_id",
        "ix_so_animal_order_history_id",
    ):
        op.drop_index(name, table_name="so_animal_order_history")
    op.drop_table("so_animal_order_history")
