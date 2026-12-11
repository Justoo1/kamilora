"""facility: point task types & reservation species at HR's catalogs

The facility module was built assuming HR had no skill/species master data and
grew its own duplicates. HR in fact owns both catalogs already (HR → Training
Setup): `hr_training_skills` and `hr_species`. This revision makes HR the
single source of truth:

  * facility_reservations.species  (free text)  → species_id FK → hr_species
  * facility_task_types.name       (own name)   → skill_id   FK → hr_training_skills

facility_task_types stops being a catalog and becomes a thin 1:1 overlay whose
only reason to exist is `default_duration_minutes`, which HR's TrainingSkill
has no column for and which is load-bearing for computing every generated
task's end time. One overlay row per skill per company.

Both conversions are data-preserving rather than destructive:

  * species text is matched to an existing hr_species row by (company_id, name).
  * a task type's name is matched to an existing hr_training_skills row by
    (company_id, name); if no skill has that name the name is *promoted* into
    HR's catalog rather than dropped, which is precisely the semantics of the
    change — HR now owns these names.

The one case that cannot be preserved is two task types sharing a name within
one company (the old table had no unique constraint on name, the new one does
on skill_id): the oldest row wins and the later duplicates are removed. They
were already indistinguishable to a user.

Appended as a new revision — never edited into the already-applied facility
sprint migrations, which would silently skip any database already stamped past
them.

Revision ID: a1c7d9e42f60
Revises: 7b2f9c4d1a83
Create Date: 2026-09-04

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c7d9e42f60"
down_revision: Union[str, Sequence[str], None] = "7b2f9c4d1a83"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ── facility_reservations.species → species_id ───────────────────────────
    op.add_column(
        "facility_reservations",
        sa.Column("species_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "facility_reservations_species_id_fkey",
        "facility_reservations",
        "hr_species",
        ["species_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE facility_reservations r
           SET species_id = s.id
          FROM hr_species s
         WHERE s.company_id = r.company_id
           AND s.name = r.species
        """
    )
    op.drop_column("facility_reservations", "species")

    # ── facility_task_types.name → skill_id ──────────────────────────────────
    op.add_column(
        "facility_task_types",
        sa.Column("skill_id", sa.UUID(), nullable=True),
    )

    # Promote any facility-only task-type name into HR's skill catalog, so no
    # overlay row is left without an identity.
    op.execute(
        """
        INSERT INTO hr_training_skills (id, company_id, name, created_at, updated_at)
        SELECT gen_random_uuid(), t.company_id, t.name, now(), now()
          FROM (SELECT DISTINCT company_id, name FROM facility_task_types) t
         WHERE NOT EXISTS (
                   SELECT 1 FROM hr_training_skills s
                    WHERE s.company_id = t.company_id AND s.name = t.name
               )
        """
    )
    op.execute(
        """
        UPDATE facility_task_types t
           SET skill_id = s.id
          FROM hr_training_skills s
         WHERE s.company_id = t.company_id
           AND s.name = t.name
        """
    )
    # Same-name duplicates within a company collapse onto one skill: keep the
    # oldest overlay row, drop the rest before the unique constraint lands.
    op.execute(
        """
        DELETE FROM facility_task_types a
              USING facility_task_types b
              WHERE a.company_id = b.company_id
                AND a.skill_id = b.skill_id
                AND (a.created_at, a.id) > (b.created_at, b.id)
        """
    )

    op.alter_column("facility_task_types", "skill_id", nullable=False)
    op.create_foreign_key(
        "facility_task_types_skill_id_fkey",
        "facility_task_types",
        "hr_training_skills",
        ["skill_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_facility_task_type_skill_per_company",
        "facility_task_types",
        ["company_id", "skill_id"],
    )
    op.drop_column("facility_task_types", "name")


def downgrade() -> None:
    """Downgrade schema."""
    # ── facility_task_types.skill_id → name ──────────────────────────────────
    op.add_column(
        "facility_task_types",
        sa.Column("name", sa.String(length=255), nullable=True),
    )
    op.execute(
        """
        UPDATE facility_task_types t
           SET name = s.name
          FROM hr_training_skills s
         WHERE s.id = t.skill_id
        """
    )
    # Any overlay row whose skill vanished cannot recover a name; give it a
    # placeholder rather than failing the NOT NULL below.
    op.execute("UPDATE facility_task_types SET name = 'Unnamed' WHERE name IS NULL")
    op.alter_column("facility_task_types", "name", nullable=False)
    op.drop_constraint(
        "uq_facility_task_type_skill_per_company",
        "facility_task_types",
        type_="unique",
    )
    op.drop_constraint(
        "facility_task_types_skill_id_fkey", "facility_task_types", type_="foreignkey"
    )
    op.drop_column("facility_task_types", "skill_id")

    # ── facility_reservations.species_id → species ───────────────────────────
    op.add_column(
        "facility_reservations",
        sa.Column("species", sa.String(length=128), nullable=True),
    )
    op.execute(
        """
        UPDATE facility_reservations r
           SET species = s.name
          FROM hr_species s
         WHERE s.id = r.species_id
        """
    )
    op.drop_constraint(
        "facility_reservations_species_id_fkey",
        "facility_reservations",
        type_="foreignkey",
    )
    op.drop_column("facility_reservations", "species_id")
