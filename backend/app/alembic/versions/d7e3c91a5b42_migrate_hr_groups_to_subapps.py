"""migrate_hr_groups_to_subapps

Revision ID: d7e3c91a5b42
Revises: 0a6d6811897e
Create Date: 2026-05-28 12:00:00.000000

Splits the monolithic ``hr`` security app into sub-apps (hr_employees,
hr_departments, hr_payroll, hr_time_off) and migrates existing memberships:

1. Rename legacy snake_case rows in ``security_groups`` (hr_admin, hr_manager,
   hr_viewer) to the new Title Case names ("HR Admin", "HR Manager", "HR User")
   in-place so ``sync_security_groups()`` finds them on next boot.
2. Insert the new sub-app groups (idempotent — ``ON CONFLICT DO NOTHING``).
3. For every user in the renamed HR-level group, grant the equivalent
   membership in each sub-app group at the same role tier.

The renamed HR-level groups stay in place — they continue to grant access to
the residual ``hr`` app (directory, configuration menus, org chart).
"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7e3c91a5b42"
# Merges the two pre-existing heads on this branch (invoice-description widen +
# accounting taxes) and adds the HR sub-app permission migration on top.
down_revision: str | Sequence[str] | None = ("0a6d6811897e", "f1e2d3c4b5a6")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# (app_name, group_name, permissions) — must mirror APP_PERMISSIONS in
# backend/app/api/v1/hr/permissions.py. Kept here so the migration is
# self-contained and doesn't depend on application code state.
_SUBAPP_GROUPS = [
    ("hr_employees", "Employee Admin", "read,create,update,delete,seepersonaldata"),
    ("hr_employees", "Employee Manager", "read,create,update,seepersonaldata"),
    ("hr_employees", "Employee User", "read"),
    ("hr_departments", "Department Admin", "read,create,update,delete"),
    ("hr_departments", "Department Manager", "read,create,update"),
    ("hr_departments", "Department User", "read"),
    ("hr_payroll", "Payroll Admin", "read,create,update,delete"),
    ("hr_payroll", "Payroll Manager", "read,create,update"),
    ("hr_payroll", "Payroll User", "read"),
    ("hr_time_off", "Time Off Admin", "read,create,update,delete"),
    ("hr_time_off", "Time Off Manager", "read,create,update"),
    ("hr_time_off", "Time Off User", "read"),
]

# Role tier mapping: (old hr-level group name, list of sub-app group names to also grant).
_ROLE_TIER_PROPAGATION = {
    "HR Admin": [
        "Employee Admin",
        "Department Admin",
        "Payroll Admin",
        "Time Off Admin",
    ],
    "HR Manager": [
        "Employee Manager",
        "Department Manager",
        "Payroll Manager",
        "Time Off Manager",
    ],
    "HR User": [
        "Employee User",
        "Department User",
        "Payroll User",
        "Time Off User",
    ],
}


_LEGACY_TO_NEW_HR = [
    ("hr_admin", "HR Admin"),
    ("hr_manager", "HR Manager"),
    ("hr_viewer", "HR User"),
]


def upgrade() -> None:
    # 1. Ensure the new HR-level and sub-app groups exist. sync_security_groups()
    #    likely already created these at boot, but the migration is idempotent
    #    and self-contained.
    hr_level_groups = [
        ("hr", "HR Admin", "read,create,update,delete,seepersonaldata"),
        ("hr", "HR Manager", "read,create,update,seepersonaldata"),
        ("hr", "HR User", "read"),
    ]
    for app_name, group_name, permissions in hr_level_groups + _SUBAPP_GROUPS:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{group_name}', '{app_name}', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    # 2. Migrate user_groups rows from legacy snake_case HR groups to the new
    #    Title Case ones. Two cases handled together: if the new group is the
    #    same row (sync hadn't run), no rows match the legacy group and the
    #    INSERT is a no-op; if both exist, this re-points memberships.
    for legacy_name, new_name in _LEGACY_TO_NEW_HR:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, new_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups old_g ON old_g.id = ug.group_id
            JOIN security_groups new_g ON new_g.name = '{new_name}'
            WHERE old_g.name = '{legacy_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = new_g.id
              )
            """
        )

    # 3. Delete legacy snake_case security_groups rows. user_groups rows that
    #    pointed at them are cascade-deleted by FK ondelete=CASCADE — and we
    #    already copied those memberships to the new groups above.
    op.execute(
        "DELETE FROM security_groups WHERE app_name = 'hr' "
        "AND name IN ('hr_admin', 'hr_manager', 'hr_viewer')"
    )

    # 4. Propagate memberships from the canonical HR-level groups to the
    #    sub-app groups in the matching tier.
    for old_group_name, new_group_names in _ROLE_TIER_PROPAGATION.items():
        for new_group_name in new_group_names:
            op.execute(
                f"""
                INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
                SELECT gen_random_uuid(), ug.user_id, new_g.id, ug.company_id, NOW(), NOW()
                FROM user_groups ug
                JOIN security_groups old_g ON old_g.id = ug.group_id
                JOIN security_groups new_g ON new_g.name = '{new_group_name}'
                WHERE old_g.name = '{old_group_name}'
                  AND NOT EXISTS (
                      SELECT 1 FROM user_groups ug2
                      WHERE ug2.user_id = ug.user_id AND ug2.group_id = new_g.id
                  )
                """
            )


def downgrade() -> None:
    # Drop sub-app memberships first.
    sub_app_names = {n for names in _ROLE_TIER_PROPAGATION.values() for n in names}
    placeholder_list = ", ".join(f"'{n}'" for n in sub_app_names)
    op.execute(
        f"""
        DELETE FROM user_groups
        WHERE group_id IN (SELECT id FROM security_groups WHERE name IN ({placeholder_list}))
        """
    )

    # Recreate legacy snake_case rows (best-effort — permissions revert to the
    # widest tier). Use ON CONFLICT so we don't conflict with anything else.
    legacy_rows = [
        ("hr_admin", "read,create,update,delete,seepersonaldata"),
        ("hr_manager", "read,create,update,seepersonaldata"),
        ("hr_viewer", "read"),
    ]
    for legacy_name, permissions in legacy_rows:
        op.execute(
            f"""
            INSERT INTO security_groups (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), '{legacy_name}', 'hr', '{permissions}', NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """
        )

    # Copy memberships back from Title Case → snake_case.
    for legacy_name, new_name in _LEGACY_TO_NEW_HR:
        op.execute(
            f"""
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, old_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups new_g ON new_g.id = ug.group_id
            JOIN security_groups old_g ON old_g.name = '{legacy_name}'
            WHERE new_g.name = '{new_name}'
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug2
                  WHERE ug2.user_id = ug.user_id AND ug2.group_id = old_g.id
              )
            """
        )

    # Leave the Title Case HR and sub-app rows in place — sync_security_groups()
    # would re-create them on next boot anyway.
