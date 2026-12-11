"""users.allowed_ips: per-user login IP allowlist

Revision ID: 8556acb5b90d
Revises: f3b5d7e9a1c2
Create Date: 2026-11-05 10:00:00.000000

An administrator may restrict a user to signing in only from specific IP
addresses or CIDR ranges, set from the user's own form on Settings → Users.
NULL or empty = unrestricted, which is every existing account's behavior
today. Enforced in auth/service.py at login time against
core.utils.get_client_ip, the same way the existing deployment-wide,
env-var-driven core.middlewares.IPRestrictionMiddleware checks its own
allowlist -- this one is per account instead, and admin-configurable rather
than a deploy-time setting.

Also adds two AuthEvent types for the audit trail (login_blocked_ip,
ip_allowlist_changed). The ALTER TYPE has to commit on its own: env.py runs
every pending revision of one `alembic upgrade` inside a single outer
transaction, and Postgres refuses to use a new enum value added earlier in
the same transaction (same pattern as 8c2fd105e6b4 / 0f3989b60dda).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8556acb5b90d"
down_revision: Union[str, Sequence[str], None] = "f3b5d7e9a1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "allowed_ips", postgresql.ARRAY(sa.String(length=45)), nullable=True
        ),
    )
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'login_blocked_ip'")
        op.execute(
            "ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'ip_allowlist_changed'"
        )


def downgrade() -> None:
    op.drop_column("users", "allowed_ips")
    # The two eventtype values are left in place on purpose -- Postgres
    # cannot drop an enum value, and recreating the type to remove them would
    # mean rewriting the whole auth_events table for no benefit.
