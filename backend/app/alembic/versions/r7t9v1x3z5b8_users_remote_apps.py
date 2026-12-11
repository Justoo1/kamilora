"""users.remote_apps: apps a user may open from outside their IP list

Revision ID: r7t9v1x3z5b8
Revises: a4c8e1f2b9d3
Create Date: 2026-11-24 10:00:00.000000

A user with a sign-in IP list (users.allowed_ips) may sign in only from those
networks. With remote_apps set they may also sign in from elsewhere, but
there only those apps answer (auth/remote_access.py). NULL = none, which is
every existing account's behavior today.

Also adds the remote_apps_changed AuthEvent type. The ALTER TYPE commits on
its own, as in 8556acb5b90d: Postgres refuses a new enum value added earlier
in the same transaction. A sign-in from outside the list is recorded on the
existing login_success event (`detail.off_network`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "r7t9v1x3z5b8"
down_revision: str | Sequence[str] | None = "a4c8e1f2b9d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("remote_apps", postgresql.ARRAY(sa.String(length=64)), nullable=True),
    )
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'remote_apps_changed'")


def downgrade() -> None:
    op.drop_column("users", "remote_apps")
    # The eventtype value stays: Postgres cannot drop an enum value.
