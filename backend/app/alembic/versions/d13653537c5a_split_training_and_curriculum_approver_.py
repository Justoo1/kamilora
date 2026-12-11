"""split_training_and_curriculum_approver_groups

Revision ID: d13653537c5a
Revises: 60a0398aaab6
Create Date: 2026-09-17 18:08:00.472604

Splits the combined "Training Approver" (hr_training) and "Curriculum
Approver" (hr_curriculum) groups — each of which held both approve_perform
and approve_train — into two independent groups per app: a Perform-track
approver and a Train-track approver. A person cleared to sign off that
someone can *perform* a skill is not automatically qualified to sign off
that they can *train others* in it, and in practice these are often
different people.

Follows the same pattern as d7e3c91a5b42 (migrate_hr_groups_to_subapps):

1. Insert the new split groups (idempotent — ON CONFLICT DO NOTHING).
2. Copy every existing member of the old combined group into BOTH new
   groups, so nobody silently loses perform or train approval rights on
   deploy — an admin can then narrow specific people from Security Groups
   afterward.
3. Delete the old combined group row. user_groups rows pointing at it are
   cascade-deleted by FK ondelete=CASCADE — memberships were already copied
   to the new groups in step 2.

approve_session and sign_approver aren't perform/train-specific, so both
new hr_training groups carry them unchanged (either track's approver can
clear a session or apply the combined e-signature).
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d13653537c5a"
down_revision: str | Sequence[str] | None = "60a0398aaab6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# (app_name, old_group_name, [(new_group_name, permissions), ...]) — must
# mirror APP_PERMISSIONS in backend/app/api/v1/hr/permissions.py. Kept here so
# the migration is self-contained and doesn't depend on application code state.
_SPLITS = [
    (
        "hr_training",
        "Training Approver",
        [
            ("Training Approver - Perform", "approve_perform,approve_session,sign_approver"),
            ("Training Approver - Train", "approve_session,approve_train,sign_approver"),
        ],
    ),
    (
        "hr_curriculum",
        "Curriculum Approver",
        [
            ("Curriculum Approver - Perform", "approve_perform,sign_approver"),
            ("Curriculum Approver - Train", "approve_train,sign_approver"),
        ],
    ),
]


def upgrade() -> None:
    # 1. Ensure the new split groups exist. sync_security_groups() likely
    #    already created these at boot, but the migration is idempotent and
    #    self-contained.
    for app_name, _old_name, new_groups in _SPLITS:
        for new_name, permissions in new_groups:
            op.execute(
                f"""
                INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
                VALUES (gen_random_uuid(), '{new_name}', '{app_name}', '{permissions}', NOW(), NOW())
                ON CONFLICT (name, app_name) DO NOTHING
                """
            )

    # 2. Copy every member of the old combined group into both new groups.
    for app_name, old_name, new_groups in _SPLITS:
        for new_name, _permissions in new_groups:
            op.execute(
                f"""
                INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
                SELECT gen_random_uuid(), ug.user_id, new_g.id, ug.company_id, NOW(), NOW()
                FROM user_groups ug
                JOIN security_groups old_g ON old_g.id = ug.group_id
                JOIN security_groups new_g ON new_g.name = '{new_name}' AND new_g.app_name = '{app_name}'
                WHERE old_g.name = '{old_name}' AND old_g.app_name = '{app_name}'
                  AND NOT EXISTS (
                      SELECT 1 FROM user_groups ug2
                      WHERE ug2.user_id = ug.user_id AND ug2.group_id = new_g.id
                  )
                """
            )

    # 3. Delete the old combined group. Its user_groups rows are
    #    cascade-deleted by FK ondelete=CASCADE — memberships were already
    #    copied to both new groups above.
    for app_name, old_name, _new_groups in _SPLITS:
        op.execute(
            f"DELETE FROM security_groups WHERE app_name = '{app_name}' AND name = '{old_name}'"
        )


def downgrade() -> None:
    # Drop the split groups' memberships first.
    all_new_names = [name for _a, _o, groups in _SPLITS for name, _p in groups]
    placeholder_list = ", ".join(f"'{n}'" for n in all_new_names)
    op.execute(
        f"""
        DELETE FROM user_groups
        WHERE group_id IN (SELECT id FROM security_groups WHERE name IN ({placeholder_list}))
        """
    )

    # Recreate the old combined groups (best-effort — permissions revert to
    # the full combined set). ON CONFLICT so this doesn't clash with anything.
    _OLD_PERMISSIONS = {
        "Training Approver": "approve_perform,approve_session,approve_train,sign_approver",
        "Curriculum Approver": "approve_perform,approve_train,sign_approver",
    }
    for app_name, old_name, _new_groups in _SPLITS:
        permissions = _OLD_PERMISSIONS[old_name]
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{old_name}', '{app_name}', '{permissions}', NOW(), NOW())
            ON CONFLICT (name, app_name) DO NOTHING
            """
        )

    # Copy memberships back from either split group into the old combined one.
    for app_name, old_name, new_groups in _SPLITS:
        for new_name, _permissions in new_groups:
            op.execute(
                f"""
                INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
                SELECT gen_random_uuid(), ug.user_id, old_g.id, ug.company_id, NOW(), NOW()
                FROM user_groups ug
                JOIN security_groups new_g ON new_g.id = ug.group_id
                JOIN security_groups old_g ON old_g.name = '{old_name}' AND old_g.app_name = '{app_name}'
                WHERE new_g.name = '{new_name}' AND new_g.app_name = '{app_name}'
                  AND NOT EXISTS (
                      SELECT 1 FROM user_groups ug2
                      WHERE ug2.user_id = ug.user_id AND ug2.group_id = old_g.id
                  )
                """
            )

    # Leave the split group rows in place — sync_security_groups() would
    # re-create them on next boot anyway if the code hasn't reverted too.
