"""cleanup retired partners security_groups (snake_case era)

The partners permission refactor renamed the original snake_case groups
(``partners_admin`` / ``partners_editor`` / ``partners_viewer``) to the
Title-Case ``Contact Admin`` / ``Contact Manager`` / ``Contact User`` and split
tag management into its own ``partner_tags`` sub-app. The app_name ``partners``
was KEPT, so — unlike the SOP refactor, which retired a whole app_name — only
the three snake_case group *names* are orphaned.

``core/permissions.py::sync_security_groups`` logs orphans at boot but never
deletes them, so long-lived databases keep these dead rows. This migration
deletes them by their exact (app_name, name) so the current ``Contact *`` and
``partner_tags`` groups are untouched. ``user_groups`` assignments cascade via
the ON DELETE CASCADE FK on ``user_groups.group_id``.

NOTE — manual follow-up: any user still assigned to a snake_case partners role
loses that assignment. The mapping is 1:1 (partners_admin → Contact Admin,
partners_editor → Contact Manager, partners_viewer → Contact User), so
re-assignment is straightforward but still a per-tenant admin task.

On a fresh database this is a harmless no-op (boot-sync only creates the
current Contact * / Partner Tag * groups).

Revision ID: d3f6a2b8e1c4
Revises: 0a6d6811897e
Create Date: 2026-06-02 17:40:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd3f6a2b8e1c4'
down_revision: Union[str, Sequence[str], None] = '0a6d6811897e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Delete the orphaned snake_case partners groups by exact name.

    user_groups rows cascade-delete via the FK ON DELETE CASCADE.
    """
    op.execute(
        "DELETE FROM security_groups "
        "WHERE app_name = 'partners' "
        "AND name IN ('partners_admin', 'partners_editor', 'partners_viewer')"
    )


def downgrade() -> None:
    """Irreversible: these were dead rows with no source of truth.

    boot-sync recreates the *current* Contact * / Partner Tag * groups from
    APP_PERMISSIONS; the retired snake_case orphans are intentionally gone.
    """
    pass
