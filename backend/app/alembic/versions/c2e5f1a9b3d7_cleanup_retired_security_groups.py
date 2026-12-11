"""cleanup retired security_groups (sop_tracker single-app + attachments)

One-shot data cleanup. Two recent changes retired whole permission
namespaces:

  * the SOP permission refactor split the single ``sop_tracker`` app into four
    sub-apps (``sop_documents`` / ``sop_versions`` / ``sop_readings`` /
    ``sop_configuration``), so every group ever created under app_name
    ``sop_tracker`` — across the snake_case era (``sop_user`` …), the
    Title-Case single-app era (``SOP Administrator`` …) and any intermediate
    experiments — is now an orphan;
  * the unused ``attachments`` module was removed (migration b1d4e0a7c2f9),
    orphaning its ``attachments_admin/editor/viewer`` groups.

``core/permissions.py::sync_security_groups`` LOGS orphans at boot but never
deletes them, so long-lived databases accumulate them. This migration deletes
the orphaned rows by their retired app_name. ``user_groups`` assignments
cascade-delete via the ``ON DELETE CASCADE`` FK on ``user_groups.group_id``.

NOTE — manual follow-up: any user previously assigned to an old single-app SOP
role (e.g. ``SOP Administrator`` under ``sop_tracker``) loses that assignment.
A single old role maps to several new sub-app groups, so there is no safe
automatic 1→N remap; re-assign affected users to the appropriate new groups
(Document / Version / Reading / SOP Configuration Admin·Manager·User,
Version Approver, …) or set ``user.is_admin`` — a per-tenant admin task.

Scope: this migration only removes namespaces retired on the SOP branch.
The partners branch retired its own snake_case ``partners_*`` groups (replaced
by ``Contact *`` + ``partner_tags``); those are cleaned by a separate
migration on that branch — NOT here.

On a fresh database this is a harmless no-op (boot-sync creates only current
groups; no orphans exist).

Revision ID: c2e5f1a9b3d7
Revises: b1d4e0a7c2f9
Create Date: 2026-06-02 17:05:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c2e5f1a9b3d7'
down_revision: Union[str, Sequence[str], None] = 'b1d4e0a7c2f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Delete orphaned security_groups under retired app_names.

    user_groups rows cascade-delete via the FK ON DELETE CASCADE.
    """
    op.execute(
        "DELETE FROM security_groups "
        "WHERE app_name IN ('sop_tracker', 'attachments')"
    )


def downgrade() -> None:
    """Irreversible: the deleted rows were dead data with no source of truth.

    boot-sync recreates the *current* groups from APP_PERMISSIONS, but the
    retired orphans are intentionally gone and cannot be meaningfully restored.
    """
    pass
