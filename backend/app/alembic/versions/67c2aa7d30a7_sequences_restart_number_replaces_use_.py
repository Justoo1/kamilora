"""sequences restart_number replaces use_date_range

Revision ID: 67c2aa7d30a7
Revises: 84ee70f93be1
Create Date: 2026-11-19 23:53:54.153139

`sequences.use_date_range` was a plain boolean that only ever meant "restart
this counter every calendar year" (via per-year `SequenceDateRange` child
rows). This replaces it with `restart_number`, a four-way enum
(false/daily/monthly/yearly) that lets a sequence restart its counter daily
or monthly too, not just yearly -- the same `SequenceDateRange` mechanism,
now sized to whichever period the caller picks.

Nothing outside the `sequences` module ever read `use_date_range` directly
(confirmed by a full-backend grep before writing this): every other module
draws numbers through `next_by_code`/`next_by_id`, which stays untouched.
Data: every row with `use_date_range=true` becomes `restart_number='yearly'`,
exactly preserving its existing behaviour; everything else becomes 'false'.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "67c2aa7d30a7"
down_revision: Union[str, Sequence[str], None] = "84ee70f93be1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    sa.Enum(
        "false", "daily", "monthly", "yearly", name="sequence_restart_period_enum"
    ).create(op.get_bind(), checkfirst=True)
    op.add_column(
        "sequences",
        sa.Column(
            "restart_number",
            sa.Enum(
                "false",
                "daily",
                "monthly",
                "yearly",
                name="sequence_restart_period_enum",
            ),
            nullable=True,
        ),
    )
    op.execute(
        """
        UPDATE sequences
        SET restart_number = (CASE WHEN use_date_range THEN 'yearly' ELSE 'false' END)
            ::sequence_restart_period_enum
        """
    )
    op.alter_column(
        "sequences", "restart_number", nullable=False, server_default="false"
    )
    op.drop_column("sequences", "use_date_range")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        "sequences",
        sa.Column("use_date_range", sa.Boolean(), nullable=True),
    )
    op.execute(
        "UPDATE sequences SET use_date_range = "
        "(restart_number != 'false'::sequence_restart_period_enum)"
    )
    op.alter_column(
        "sequences", "use_date_range", nullable=False, server_default="false"
    )
    op.drop_column("sequences", "restart_number")
    sa.Enum(name="sequence_restart_period_enum").drop(op.get_bind(), checkfirst=True)
