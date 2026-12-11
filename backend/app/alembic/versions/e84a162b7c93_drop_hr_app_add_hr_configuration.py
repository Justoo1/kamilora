"""drop_hr_app_add_hr_configuration

Revision ID: e84a162b7c93
Revises: d7e3c91a5b42
Create Date: 2026-05-28 13:30:00.000000

Final HR permission restructure: drops the top-level ``hr`` app entirely and
introduces ``hr_configuration`` as the home for job-positions, job-titles,
work-locations, activity-types, and onboarding templates. After this migration:

- Employee directory + org chart fall under ``hr_employees`` (no schema change,
  just where the route authorization lives — see hr/controllers.py).
- Configuration menus fall under the new ``hr_configuration`` sub-app.

Membership migration:
1. Insert ``hr_configuration`` groups (Configuration Admin/Manager/User).
2. For every user previously in ``"HR Admin"`` / ``"HR Manager"`` / ``"HR User"``,
   also grant the equivalent Configuration tier (Employee/Department/Payroll/
   Time Off memberships were already granted by d7e3c91a5b42).
3. Delete the ``"HR Admin"`` / ``"HR Manager"`` / ``"HR User"`` security_groups
   rows — their user_groups cascade-delete via FK ondelete=CASCADE, but the
   sub-app memberships granted in step 2 (and by the prior migration) preserve
   the user's effective access.
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e84a162b7c93"
down_revision: str | Sequence[str] | None = "d7e3c91a5b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CONFIGURATION_GROUPS = [
    ("Configuration Admin", "read,create,update,delete"),
    ("Configuration Manager", "read,create,update"),
    ("Configuration User", "read"),
]

# (legacy hr-level group name, configuration group to also grant at same tier).
_HR_TO_CONFIGURATION = [
    ("HR Admin", "Configuration Admin"),
    ("HR Manager", "Configuration Manager"),
    ("HR User", "Configuration User"),
]


def upgrade() -> None:
    # 1. Insert hr_configuration groups (idempotent against sync_security_groups).
    for group_name, permissions in _CONFIGURATION_GROUPS:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{group_name}', 'hr_configuration', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    # 2. Copy memberships from the HR-level groups to the matching Configuration
    #    tier. Employee/Department/Payroll/Time Off were already done by the
    #    previous migration (d7e3c91a5b42).
    for hr_name, config_name in _HR_TO_CONFIGURATION:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, new_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups old_g ON old_g.id = ug.group_id
            JOIN security_groups new_g ON new_g.name = '{config_name}'
            WHERE old_g.name = '{hr_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = new_g.id
              )
            """
        )

    # 3. Delete the HR-level groups. user_groups rows cascade-delete via FK.
    op.execute(
        "DELETE FROM security_groups WHERE app_name = 'hr' "
        "AND name IN ('HR Admin', 'HR Manager', 'HR User')"
    )


def downgrade() -> None:
    # Recreate HR-level groups and copy memberships back from the Configuration
    # tier (which is closest in scope to the legacy umbrella).
    hr_rows = [
        ("HR Admin", "read,create,update,delete,seepersonaldata"),
        ("HR Manager", "read,create,update,seepersonaldata"),
        ("HR User", "read"),
    ]
    for name, permissions in hr_rows:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{name}', 'hr', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    for hr_name, config_name in _HR_TO_CONFIGURATION:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, hr_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups config_g ON config_g.id = ug.group_id
            JOIN security_groups hr_g ON hr_g.name = '{hr_name}'
            WHERE config_g.name = '{config_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = hr_g.id
              )
            """
        )

    # Drop Configuration sub-app memberships and the groups themselves.
    op.execute(
        """
        DELETE FROM user_groups
        WHERE group_id IN (
            SELECT id FROM security_groups WHERE app_name = 'hr_configuration'
        )
        """
    )
    op.execute("DELETE FROM security_groups WHERE app_name = 'hr_configuration'")
