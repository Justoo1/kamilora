"""cleanup retired 'purchasing' security_groups

The purchase module declared its permissions under app_name ``purchasing``
while the module directory, the ``require_permission`` calls and every
frontend ``PermissionGate appId`` use ``purchase``. Since ``appId`` IS the
backend ``app_name``, the mismatch meant non-admin users matched no group at
all in this module — admins were unaffected because
``require_permission`` short-circuits on ``user.is_admin``.

``permissions.py`` now declares ``purchase``; boot-sync creates those groups
but LOGS orphans rather than deleting them, so this migration removes the
retired ``purchasing`` rows.

``user_groups`` assignments cascade-delete via the ON DELETE CASCADE FK on
``user_groups.group_id``. Any user assigned to an old ``purchasing`` role
must be re-assigned to the identically-named ``purchase`` group — the names
map 1:1 (Purchase Admin / Manager / User), so this is a straightforward
re-assignment rather than an ambiguous remap.

On a fresh database this is a harmless no-op.

Revision ID: 6e7f8a9b0c1d
Revises: 5d6e7f8a9b0c
Create Date: 2026-09-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "6e7f8a9b0c1d"
down_revision = "5d6e7f8a9b0c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Delete orphaned security_groups under the retired 'purchasing' app_name."""
    op.execute("DELETE FROM security_groups WHERE app_name = 'purchasing'")


def downgrade() -> None:
    """Irreversible: boot-sync recreates the current 'purchase' groups only."""
    pass
