"""Add Study Radar animal groups.

Study design — which animals are dosed, in what groups. The substance registers
that were briefly in this module have moved to ``substance_tracker``, which has
its own migration; this one keeps only what belongs to a study.

Revision ID: 620a40806c5e
Revises: 4c195fca3e25
Create Date: 2026-09-16
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "620a40806c5e"
down_revision = "4c195fca3e25"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sr_animal_group",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=True,
        ),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_study.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column(
            "species_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("male_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("female_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="10"),
        sa.UniqueConstraint("study_id", "name", name="uq_sr_animal_group_name"),
        sa.CheckConstraint(
            "male_count >= 0 AND female_count >= 0",
            name="ck_sr_animal_group_counts_non_negative",
        ),
    )
    op.create_index("ix_sr_animal_group_company_id", "sr_animal_group", ["company_id"])
    op.create_index(
        "ix_sr_animal_group_study", "sr_animal_group", ["study_id", "sequence"]
    )


def downgrade() -> None:
    op.drop_table("sr_animal_group")
