"""users.is_admin NOT NULL, default false

Revision ID: f3b5d7e9a1c2
Revises: d8f1a3c5e7b9
Create Date: 2026-11-04 13:00:00.000000

users.is_admin was nullable with no database default since the initial
schema, so an account inserted outside the app (a SQL bootstrap, an import)
got NULL. Two things broke on those accounts: the startup companion backfill
skipped them (is_admin = false never matches NULL), and the user list errors
on them (the API schema needs a true/false).

A blank already means "not an administrator" everywhere (every check is
`if user.is_admin` or a filter on true), so blanks become false, nobody's
rights change, and the column refuses NULL from now on. Only is_admin: the
other yes/no flags on users (active, email_verified, is_locked, sso_only)
are left exactly as they are.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3b5d7e9a1c2"
down_revision: Union[str, Sequence[str], None] = "d8f1a3c5e7b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE users SET is_admin = false WHERE is_admin IS NULL")
    op.alter_column(
        "users",
        "is_admin",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.false(),
    )


def downgrade() -> None:
    op.alter_column(
        "users",
        "is_admin",
        existing_type=sa.Boolean(),
        nullable=True,
        server_default=None,
    )
