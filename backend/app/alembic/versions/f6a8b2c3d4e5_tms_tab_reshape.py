"""test management — TB readings, procedure types, vet treatment and dental reshaped

Revision ID: f6a8b2c3d4e5
Revises: e5f7a1b2c3d4
Create Date: 2026-10-05

Four tabs reshaped to the colony staff's list (the users' UPDATES list, 2026-09-14) and
the live Odoo page they use (evidence/live-screenshots/05):

* **TB testing.** The live form takes several Observation · Grading lines at
  24, 48 and 72 hours; ours had one text field per hour. A child table,
  ``tms_tb_readings``, holds them. Existing text is carried over as one
  reading per hour so nothing typed is lost; the old columns then go. Lot
  number, expiration date and dose sit under the medication, as asked.
* **Procedures.** A ``tms_procedure_types`` catalogue (the live menu has one)
  and a nullable FK from the procedure. The free-text column stays for what
  was typed before and for the import.
* **Veterinary treatment.** The users renamed the columns, and the renames
  are MOVES, not relabels: Reason → Prescribed, Treatment → Frequency,
  Treatment Medication → Reason, plus a Comment. Data is moved column to
  column, then the two old columns go.
* **Dental.** Date · Reason · Comments. ``recorded_on`` is backfilled from
  the completed date, else the due date, else the day the row was created,
  so every row has the one date the new form shows. Dental leaves the Due
  list with its due date (decision 3 in the tracker).

Hand-written. Data-moving statements are plain SQL and run before the drops.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f6a8b2c3d4e5"
down_revision: str | Sequence[str] | None = "e5f7a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── TB testing ──────────────────────────────────────────────────────────
    op.create_table(
        "tms_tb_readings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "tb_test_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tms_tb_tests.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("hours", sa.Integer(), nullable=False),
        sa.Column("observation", sa.Text(), nullable=True),
        sa.Column("grading", sa.String(64), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("hours IN (24, 48, 72)", name="ck_tms_tb_reading_hours"),
    )
    op.add_column(
        "tms_tb_tests", sa.Column("lot_number", sa.String(128), nullable=True)
    )
    op.add_column(
        "tms_tb_tests", sa.Column("expiration_date", sa.Date(), nullable=True)
    )
    op.add_column("tms_tb_tests", sa.Column("dose", sa.String(128), nullable=True))
    # What was typed into the single fields becomes one reading per hour.
    op.execute(
        """
        INSERT INTO tms_tb_readings (id, company_id, tb_test_id, hours, observation, grading, sequence)
        SELECT gen_random_uuid(), company_id, id, 24, result_24h_observation, result_24h_grading, 0
        FROM tms_tb_tests
        WHERE result_24h_observation IS NOT NULL OR result_24h_grading IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO tms_tb_readings (id, company_id, tb_test_id, hours, observation, grading, sequence)
        SELECT gen_random_uuid(), company_id, id, 48, result_48h, NULL, 0
        FROM tms_tb_tests WHERE result_48h IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO tms_tb_readings (id, company_id, tb_test_id, hours, observation, grading, sequence)
        SELECT gen_random_uuid(), company_id, id, 72, result_72h, NULL, 0
        FROM tms_tb_tests WHERE result_72h IS NOT NULL
        """
    )
    for column in (
        "result_24h_observation",
        "result_24h_grading",
        "result_48h",
        "result_72h",
    ):
        op.drop_column("tms_tb_tests", column)

    # ── Procedure types ─────────────────────────────────────────────────────
    op.create_table(
        "tms_procedure_types",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False, index=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_tms_procedure_type_name_per_company"
        ),
    )
    op.add_column(
        "tms_procedures",
        sa.Column(
            "procedure_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tms_procedure_types.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # ── Veterinary treatment: the renames are moves ─────────────────────────
    op.add_column(
        "tms_veterinary_treatments",
        sa.Column("prescribed", sa.String(255), nullable=True),
    )
    op.add_column(
        "tms_veterinary_treatments",
        sa.Column("frequency", sa.String(255), nullable=True),
    )
    op.add_column(
        "tms_veterinary_treatments", sa.Column("comment", sa.Text(), nullable=True)
    )
    op.execute(
        """
        UPDATE tms_veterinary_treatments
        SET prescribed = reason, frequency = treatment, reason = treatment_medication
        """
    )
    op.drop_column("tms_veterinary_treatments", "treatment")
    op.drop_column("tms_veterinary_treatments", "treatment_medication")

    # ── Dental: Date · Reason · Comments ────────────────────────────────────
    op.add_column(
        "tms_dental_records", sa.Column("recorded_on", sa.Date(), nullable=True)
    )
    op.add_column(
        "tms_dental_records", sa.Column("reason", sa.String(255), nullable=True)
    )
    op.execute(
        """
        UPDATE tms_dental_records
        SET recorded_on = COALESCE(completed_on, next_due_on, created_at::date)
        """
    )
    op.alter_column("tms_dental_records", "recorded_on", nullable=False)
    op.create_index("ix_tms_dental_recorded_on", "tms_dental_records", ["recorded_on"])
    op.drop_index("ix_tms_dental_due", table_name="tms_dental_records")
    op.drop_column("tms_dental_records", "is_required")
    op.drop_column("tms_dental_records", "next_due_on")
    op.drop_column("tms_dental_records", "completed_on")


def downgrade() -> None:
    # Dental
    op.add_column(
        "tms_dental_records",
        sa.Column(
            "is_required",
            postgresql.ENUM("yes", "no", "na", name="tms_tristate", create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "tms_dental_records", sa.Column("next_due_on", sa.Date(), nullable=True)
    )
    op.add_column(
        "tms_dental_records", sa.Column("completed_on", sa.Date(), nullable=True)
    )
    op.execute("UPDATE tms_dental_records SET completed_on = recorded_on")
    op.create_index(
        "ix_tms_dental_due", "tms_dental_records", ["company_id", "next_due_on"]
    )
    op.drop_index("ix_tms_dental_recorded_on", table_name="tms_dental_records")
    op.drop_column("tms_dental_records", "reason")
    op.drop_column("tms_dental_records", "recorded_on")

    # Veterinary treatment
    op.add_column(
        "tms_veterinary_treatments",
        sa.Column("treatment", sa.String(255), nullable=True),
    )
    op.add_column(
        "tms_veterinary_treatments",
        sa.Column("treatment_medication", sa.String(255), nullable=True),
    )
    op.execute(
        """
        UPDATE tms_veterinary_treatments
        SET treatment = frequency, treatment_medication = reason, reason = prescribed
        """
    )
    op.drop_column("tms_veterinary_treatments", "comment")
    op.drop_column("tms_veterinary_treatments", "frequency")
    op.drop_column("tms_veterinary_treatments", "prescribed")

    # Procedure types
    op.drop_column("tms_procedures", "procedure_type_id")
    op.drop_table("tms_procedure_types")

    # TB testing
    op.add_column(
        "tms_tb_tests", sa.Column("result_24h_observation", sa.Text(), nullable=True)
    )
    op.add_column(
        "tms_tb_tests", sa.Column("result_24h_grading", sa.String(64), nullable=True)
    )
    op.add_column("tms_tb_tests", sa.Column("result_48h", sa.Text(), nullable=True))
    op.add_column("tms_tb_tests", sa.Column("result_72h", sa.Text(), nullable=True))
    op.execute(
        """
        UPDATE tms_tb_tests t SET
          result_24h_observation = (SELECT string_agg(observation, '; ' ORDER BY sequence) FROM tms_tb_readings r WHERE r.tb_test_id = t.id AND r.hours = 24),
          result_24h_grading     = (SELECT string_agg(grading, '; ' ORDER BY sequence) FROM tms_tb_readings r WHERE r.tb_test_id = t.id AND r.hours = 24),
          result_48h             = (SELECT string_agg(coalesce(observation, '') || coalesce(' · ' || grading, ''), '; ' ORDER BY sequence) FROM tms_tb_readings r WHERE r.tb_test_id = t.id AND r.hours = 48),
          result_72h             = (SELECT string_agg(coalesce(observation, '') || coalesce(' · ' || grading, ''), '; ' ORDER BY sequence) FROM tms_tb_readings r WHERE r.tb_test_id = t.id AND r.hours = 72)
        """
    )
    for column in ("dose", "expiration_date", "lot_number"):
        op.drop_column("tms_tb_tests", column)
    op.drop_table("tms_tb_readings")
