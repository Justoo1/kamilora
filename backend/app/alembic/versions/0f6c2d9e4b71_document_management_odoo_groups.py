"""document_management: roles match Odoo's three groups (2026-10-12)

The original port shipped Document Management User / Manager / Admin. Odoo had User,
Formulation Sheet Verifier and Manager (Nii: "we drifted a little bit and
need to make the alignment"). Boot-sync creates the Verifier from
APP_PERMISSIONS and never deletes a group, so this creates it, moves every
member across and drops the Admin.

Nobody loses a right they held:

* Document Management Admin   -> Manager + Formulation Sheet Verifier (the
  Manager now deletes, as Odoo's did; the Verifier keeps the Formulation
  Sheet, which a Manager no longer prints on its own)
* Document Management Manager -> Manager + Formulation Sheet Verifier
* Document Management User    -> User + Formulation Sheet Verifier (the old
  User printed the Formulation Sheet; the new one does not)

An admin takes the Verifier group off anyone who should not print
Formulation Sheets.

The permissions written here are placeholders until the next boot-sync;
they mirror APP_PERMISSIONS in api/v1/document_management/permissions.py.

Revision ID: 0f6c2d9e4b71
Revises: a1693ea725b8
Create Date: 2026-10-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0f6c2d9e4b71"
down_revision = "a1693ea725b8"
branch_labels = None
depends_on = None

APP = "document_management"
USER = "Document Management User"
VERIFIER = "Document Management Formulation Sheet Verifier"
MANAGER = "Document Management Manager"
ADMIN = "Document Management Admin"

_PERMISSIONS = {
    USER: "export_deviation,read",
    VERIFIER: "export_deviation,export_formulation,read",
    MANAGER: "configure,delete,export_change_order,export_deviation,read,word_demo",
}

_MOVES = {
    ADMIN: [MANAGER, VERIFIER],
    MANAGER: [VERIFIER],
    USER: [VERIFIER],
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
    admin_id = _group_id(conn, ADMIN)
    if admin_id is not None:
        conn.execute(
            sa.text("DELETE FROM security_groups WHERE id = :g"), {"g": admin_id}
        )


def upgrade() -> None:
    regroup(op.get_bind())


def downgrade() -> None:
    """Not reversed: the old Admins cannot be told apart from the Managers
    they were folded into. Boot-sync of an older build recreates the Admin
    group, empty, and puts the Formulation Sheet back on User and Manager."""
