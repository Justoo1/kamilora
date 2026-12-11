"""substance_tracker balance equipment and witness removal

Revision ID: 84ee70f93be1
Revises: d6f8b0c2e4a5
Create Date: 2026-11-19 18:49:37.676064

Two changes to Substance Tracker (Pharmacy):

* The witness feature (`st_substance_usage.witnessed_by_user_id` and its
  `ck_st_substance_usage_witness_differs` check) is dropped entirely.
* `st_substance_usage.balance_equipment` -- the "balance used" field -- was
  free text (an asset number typed in by hand) for the same reason
  `chem_chemical.balance_used` once was: no equipment/maintenance entity to
  point at yet. It now FKs into `maintenance`'s equipment register instead,
  the same conversion `c2f6a4e8d917` already made for `chem_inventory`.
  `st_substance` also gains the same column, new, for the substance's own
  default balance (independent of any one withdrawal).

Data: best-effort backfill by matching the old free-text value against an
equipment row's `asset_number` in the same company (case/whitespace
insensitive) before the text column is dropped. A value that does not match
any equipment row is simply lost -- there is no way to invent an equipment
record from a typed string, and `substance_tracker` has no production
tenants yet (dev/test only).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "84ee70f93be1"
down_revision: Union[str, Sequence[str], None] = "d6f8b0c2e4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # -- Witness removal --------------------------------------------------
    op.drop_constraint(
        "ck_st_substance_usage_witness_differs",
        "st_substance_usage",
        type_="check",
    )
    op.drop_column("st_substance_usage", "witnessed_by_user_id")

    # -- st_substance_usage.balance_equipment -> balance_used_equipment_id -
    op.add_column(
        "st_substance_usage",
        sa.Column(
            "balance_used_equipment_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_st_substance_usage_balance_used_equipment_id",
        "st_substance_usage",
        "mt_equipment",
        ["balance_used_equipment_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE st_substance_usage AS u
        SET balance_used_equipment_id = e.id
        FROM mt_equipment AS e
        WHERE u.company_id = e.company_id
          AND u.balance_equipment IS NOT NULL
          AND e.asset_number IS NOT NULL
          AND lower(trim(u.balance_equipment)) = lower(trim(e.asset_number))
        """
    )
    op.drop_column("st_substance_usage", "balance_equipment")

    # -- st_substance.balance_used_equipment_id (new) ----------------------
    op.add_column(
        "st_substance",
        sa.Column(
            "balance_used_equipment_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_st_substance_balance_used_equipment_id",
        "st_substance",
        "mt_equipment",
        ["balance_used_equipment_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "fk_st_substance_balance_used_equipment_id", "st_substance", type_="foreignkey"
    )
    op.drop_column("st_substance", "balance_used_equipment_id")

    op.add_column(
        "st_substance_usage",
        sa.Column("balance_equipment", sa.String(length=128), nullable=True),
    )
    op.execute(
        """
        UPDATE st_substance_usage AS u
        SET balance_equipment = e.asset_number
        FROM mt_equipment AS e
        WHERE u.balance_used_equipment_id = e.id
        """
    )
    op.drop_constraint(
        "fk_st_substance_usage_balance_used_equipment_id",
        "st_substance_usage",
        type_="foreignkey",
    )
    op.drop_column("st_substance_usage", "balance_used_equipment_id")

    op.add_column(
        "st_substance_usage",
        sa.Column("witnessed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "st_substance_usage_witnessed_by_user_id_fkey",
        "st_substance_usage",
        "users",
        ["witnessed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_st_substance_usage_witness_differs",
        "st_substance_usage",
        "witnessed_by_user_id IS NULL OR witnessed_by_user_id <> performed_by_user_id",
    )
