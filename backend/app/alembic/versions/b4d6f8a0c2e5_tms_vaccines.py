"""tms: a list of vaccines; a vaccination names one and holds its next due date

Revision ID: b4d6f8a0c2e5
Revises: a3c5e7f9b1d4
Create Date: 2026-11-18 00:00:01.000000

Staff could see that an animal had been vaccinated but not with what, or what
came next (user feedback, 2026-11-18). The addon knew two vaccines because it
had two tables; `tms_vaccines` is a list a colony adds to. Each vaccination
points at one, and its next due date is entered rather than worked out from a
duration, so the duration and the due date become optional.

Every existing vaccination filed under one of the addon's two types is linked
to that vaccine, which is created for its company. Nothing is dropped:
`vaccine_type`, the interval and the due date stay as they are.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b4d6f8a0c2e5"
down_revision: str | Sequence[str] | None = "a3c5e7f9b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The addon's two, by the names staff use, in list order.
_LEGACY = (("rabies", "Rabies", 10), ("distemper_parvo", "Distemper/Parvo", 20))


def upgrade() -> None:
    vaccine_type = postgresql.ENUM(
        "rabies", "distemper_parvo", name="tms_vaccine_type", create_type=False
    )
    op.create_table(
        "tms_vaccines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("legacy_type", vaccine_type, nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "name", name="uq_tms_vaccine_name_per_company"
        ),
    )
    op.create_index("ix_tms_vaccines_company_id", "tms_vaccines", ["company_id"])
    op.create_index("ix_tms_vaccines_name", "tms_vaccines", ["name"])

    op.add_column("tms_vaccinations", sa.Column("vaccine_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_tms_vaccinations_vaccine_id",
        "tms_vaccinations",
        "tms_vaccines",
        ["vaccine_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_tms_vaccinations_vaccine_id", "tms_vaccinations", ["vaccine_id"]
    )

    # One vaccine per company for each type its vaccinations already use,
    # then every such vaccination linked to it.
    for kind, name, sequence in _LEGACY:
        op.execute(
            sa.text(
                """
                INSERT INTO tms_vaccines
                    (id, company_id, name, legacy_type, sequence, is_active)
                SELECT gen_random_uuid(), c.company_id, :name,
                       CAST(:kind AS tms_vaccine_type), :sequence, true
                FROM (
                    SELECT DISTINCT company_id FROM tms_vaccinations
                    WHERE vaccine_type = CAST(:kind AS tms_vaccine_type)
                ) AS c
                """
            ).bindparams(kind=kind, name=name, sequence=sequence)
        )
    op.execute(
        """
        UPDATE tms_vaccinations AS v
        SET vaccine_id = c.id
        FROM tms_vaccines AS c
        WHERE c.company_id = v.company_id
          AND c.legacy_type = v.vaccine_type
          AND v.vaccine_id IS NULL
        """
    )

    op.alter_column("tms_vaccinations", "interval_count", nullable=True)
    op.alter_column("tms_vaccinations", "interval_unit", nullable=True)
    op.alter_column("tms_vaccinations", "next_due_on", nullable=True)
    op.drop_constraint(
        "ck_tms_vaccination_interval_positive", "tms_vaccinations", type_="check"
    )
    op.create_check_constraint(
        "ck_tms_vaccination_interval_positive",
        "tms_vaccinations",
        "interval_count IS NULL OR interval_count > 0",
    )
    op.drop_constraint(
        "ck_tms_vaccination_due_after_given", "tms_vaccinations", type_="check"
    )
    op.create_check_constraint(
        "ck_tms_vaccination_due_after_given",
        "tms_vaccinations",
        "next_due_on IS NULL OR next_due_on >= given_on",
    )


def downgrade() -> None:
    # The older shape needs a duration and a due date on every row: stop,
    # saying how many lack one, rather than invent them.
    missing = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM tms_vaccinations "
                "WHERE next_due_on IS NULL OR interval_count IS NULL "
                "OR interval_unit IS NULL"
            )
        )
        .scalar()
    )
    if missing:
        raise RuntimeError(
            f"{missing} vaccination(s) have no duration or no next due date, "
            "which the earlier schema requires. Give each one both before "
            "downgrading."
        )
    op.drop_constraint(
        "ck_tms_vaccination_due_after_given", "tms_vaccinations", type_="check"
    )
    op.create_check_constraint(
        "ck_tms_vaccination_due_after_given",
        "tms_vaccinations",
        "next_due_on >= given_on",
    )
    op.drop_constraint(
        "ck_tms_vaccination_interval_positive", "tms_vaccinations", type_="check"
    )
    op.create_check_constraint(
        "ck_tms_vaccination_interval_positive",
        "tms_vaccinations",
        "interval_count > 0",
    )
    op.alter_column("tms_vaccinations", "next_due_on", nullable=False)
    op.alter_column("tms_vaccinations", "interval_unit", nullable=False)
    op.alter_column("tms_vaccinations", "interval_count", nullable=False)

    op.drop_index("ix_tms_vaccinations_vaccine_id", table_name="tms_vaccinations")
    op.drop_constraint(
        "fk_tms_vaccinations_vaccine_id", "tms_vaccinations", type_="foreignkey"
    )
    op.drop_column("tms_vaccinations", "vaccine_id")
    op.drop_index("ix_tms_vaccines_name", table_name="tms_vaccines")
    op.drop_index("ix_tms_vaccines_company_id", table_name="tms_vaccines")
    op.drop_table("tms_vaccines")
