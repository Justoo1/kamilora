"""tms: tab fields per Nii's list (2026-10-09)

Each record tab collects the fields Nii listed, with the users' own Kamilora
UPDATES requests kept where the two differ (dental, vet treatment, BCS, TB
lot / expiry / dose, no Implant tab). Where a field changes a column's meaning
or type, the column changes here; where a field merely stops being shown, its
column stays so nothing recorded is lost.

- Vaccinations: the form asks for date and duration only, so the vaccine type
  becomes optional.
- Birth records: Born Stillborn is a yes/no toggle, not a count.
- Physical exams: the thirteen selects plus heart and respiratory rate of the
  Odoo form, as columns on the exam.

Revision ID: 7e4a91c05d3b
Revises: 45ae22bd3d62
Create Date: 2026-10-09
"""

import sqlalchemy as sa
from alembic import op

revision = "7e4a91c05d3b"
down_revision = "45ae22bd3d62"
branch_labels = None
depends_on = None

_EXAM_SELECTS = (
    ("body_condition", 8),
    ("mucous_membrane", 16),
    ("hydration", 16),
    ("integumentary", 16),
    ("face", 16),
    ("ears", 16),
    ("eyes", 16),
    ("respiratory_system", 16),
    ("cardiovascular_system", 16),
    ("lymph_nodes", 16),
    ("abdominal_palpation", 16),
    ("musculoskeletal", 16),
    ("reproductive_system", 16),
)


def upgrade() -> None:
    # Vaccinations: type optional.
    op.alter_column("tms_vaccinations", "vaccine_type", nullable=True)

    # Birth records: stillborn as a toggle.
    op.drop_constraint(
        "ck_tms_birth_record_counts_non_negative", "tms_birth_records", type_="check"
    )
    op.alter_column(
        "tms_birth_records",
        "born_stillborn",
        type_=sa.Boolean(),
        postgresql_using="CASE WHEN born_stillborn IS NULL THEN NULL "
        "ELSE born_stillborn > 0 END",
    )
    op.create_check_constraint(
        "ck_tms_birth_record_counts_non_negative",
        "tms_birth_records",
        "(total_birth IS NULL OR total_birth >= 0) "
        "AND (number IS NULL OR number >= 0) "
        "AND (found_dead IS NULL OR found_dead >= 0) "
        "AND (euthanized IS NULL OR euthanized >= 0)",
    )

    # Physical exams.
    for name, length in _EXAM_SELECTS:
        op.add_column(
            "tms_physical_exams", sa.Column(name, sa.String(length), nullable=True)
        )
    op.add_column(
        "tms_physical_exams", sa.Column("heart_rate", sa.Numeric(8, 2), nullable=True)
    )
    op.add_column(
        "tms_physical_exams",
        sa.Column("respiratory_rate", sa.Numeric(8, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tms_physical_exams", "respiratory_rate")
    op.drop_column("tms_physical_exams", "heart_rate")
    for name, _length in reversed(_EXAM_SELECTS):
        op.drop_column("tms_physical_exams", name)

    op.drop_constraint(
        "ck_tms_birth_record_counts_non_negative", "tms_birth_records", type_="check"
    )
    op.alter_column(
        "tms_birth_records",
        "born_stillborn",
        type_=sa.Integer(),
        postgresql_using="CASE WHEN born_stillborn IS NULL THEN NULL "
        "WHEN born_stillborn THEN 1 ELSE 0 END",
    )
    op.create_check_constraint(
        "ck_tms_birth_record_counts_non_negative",
        "tms_birth_records",
        "(total_birth IS NULL OR total_birth >= 0) "
        "AND (number IS NULL OR number >= 0) "
        "AND (born_stillborn IS NULL OR born_stillborn >= 0) "
        "AND (found_dead IS NULL OR found_dead >= 0) "
        "AND (euthanized IS NULL OR euthanized >= 0)",
    )

    # Rows recorded without a vaccine type cannot go back under NOT NULL, and
    # guessing a type for them would invent data — refuse instead.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM tms_vaccinations WHERE vaccine_type IS NULL) "
        "THEN RAISE EXCEPTION 'tms_vaccinations has rows without a vaccine type; "
        "set one on each before downgrading'; END IF; END $$;"
    )
    op.alter_column("tms_vaccinations", "vaccine_type", nullable=False)
