"""test_management: groups match Odoo's Test System Groups (2026-10-12)

The original port shipped Test System User / Manager / Admin / Viewer. Odoo had Test
system Super User, Test System Archivist, Vaccination Manager, Vaccination
Report Group and Pain Reporting, with every other user able to record (QA
round, decision 25; Documents aligned the same way in 0f6c2d9e4b71).
Boot-sync creates groups from APP_PERMISSIONS and never deletes one, so this
creates the new ones, moves every member across and drops Manager and Admin.

Nobody loses a right they held:

* Test System Admin   -> all six (User, Super User, Archivist, Vaccination
  Manager, Vaccination Report Group, Pain Reporting)
* Test System Manager -> User + Super User + Archivist. Odoo's Settings were
  the Super User's, so a Manager who configured now also deletes and amends
  identity, as Odoo's Super User did.
* Test System User and Test System Viewer stay as they are.

The nightly due digest went to every holder of a test management group; it
now goes to Vaccination Manager, which the old Admins join. An admin adds
whoever else should get it.

The permissions written here are placeholders until the next boot-sync;
they mirror APP_PERMISSIONS in api/v1/test_management/permissions.py.

Revision ID: 8b4e1d7c3a95
Revises: 6d1f3b8a2c47
Create Date: 2026-10-12
"""

import sqlalchemy as sa
from alembic import op

revision = "8b4e1d7c3a95"
down_revision = "6d1f3b8a2c47"
branch_labels = None
depends_on = None

APP = "test_management"
USER = "Test System User"
SUPER_USER = "Test System Super User"
ARCHIVIST = "Test System Archivist"
VACCINATION_MANAGER = "Vaccination Manager"
VACCINATION_REPORT = "Vaccination Report Group"
PAIN_REPORTING = "Pain Reporting"
VIEWER = "Test System Viewer"
MANAGER = "Test System Manager"
ADMIN = "Test System Admin"

_PERMISSIONS = {
    USER: "create,import_weights,read,update",
    SUPER_USER: (
        "amend_identity,configure,create,delete,import_weights,intake,read,"
        "review_exam,update"
    ),
    ARCHIVIST: "archive,read",
    VACCINATION_MANAGER: "due_digest,read",
    VACCINATION_REPORT: "read,report_due_dates",
    PAIN_REPORTING: "read,report_pain",
    VIEWER: "read",
}

_MOVES = {
    ADMIN: [
        USER,
        SUPER_USER,
        ARCHIVIST,
        VACCINATION_MANAGER,
        VACCINATION_REPORT,
        PAIN_REPORTING,
    ],
    MANAGER: [USER, SUPER_USER, ARCHIVIST],
}


def _group_id(conn, name):
    return conn.execute(
        sa.text("SELECT id FROM security_groups WHERE app_name = :a AND name = :n"),
        {"a": APP, "n": name},
    ).scalar()


def regroup(conn) -> None:
    """The whole move. Running it twice changes nothing."""
    for name, permissions in _PERMISSIONS.items():
        conn.execute(
            sa.text(
                "INSERT INTO security_groups (id, name, app_name, permissions, is_default) "
                "SELECT gen_random_uuid(), CAST(:n AS varchar), CAST(:a AS varchar), "
                "CAST(:p AS varchar), false "
                "WHERE NOT EXISTS (SELECT 1 FROM security_groups "
                "WHERE app_name = :a AND name = :n)"
            ),
            {"n": name, "a": APP, "p": permissions},
        )
    for old, targets in _MOVES.items():
        old_id = _group_id(conn, old)
        if old_id is None:
            continue
        for target in targets:
            # user_groups' key includes its own id, so (user, group) is not
            # unique by constraint: guard against a second copy by hand.
            conn.execute(
                sa.text(
                    "INSERT INTO user_groups (id, user_id, group_id, company_id) "
                    "SELECT gen_random_uuid(), ug.user_id, CAST(:new AS uuid), ug.company_id "
                    "FROM user_groups ug WHERE ug.group_id = :old "
                    "AND NOT EXISTS (SELECT 1 FROM user_groups x "
                    "WHERE x.user_id = ug.user_id AND x.group_id = :new)"
                ),
                {"new": _group_id(conn, target), "old": old_id},
            )
    for name, permissions in _PERMISSIONS.items():
        conn.execute(
            sa.text(
                "UPDATE security_groups SET permissions = :p "
                "WHERE app_name = :a AND name = :n"
            ),
            {"p": permissions, "a": APP, "n": name},
        )
    # user_groups rows cascade with the group.
    for old in _MOVES:
        old_id = _group_id(conn, old)
        if old_id is not None:
            conn.execute(
                sa.text("DELETE FROM security_groups WHERE id = :g"), {"g": old_id}
            )


def upgrade() -> None:
    regroup(op.get_bind())


def downgrade() -> None:
    """Not reversed: the old Admins and Managers cannot be told apart from
    the members of the groups they were folded into. Boot-sync of an older
    build recreates Manager and Admin, empty."""
