"""Migration `0f6c2d9e4b71`: Odoo's three groups replace User / Manager /
Admin, and nobody loses a right they held.

The users are made through the fixtures; the old Admin group is planted on a
connection of the test's own, the migration's `regroup` runs there, and the
whole thing is rolled back.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa

from .conftest import role

MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "app"
    / "alembic"
    / "versions"
    / "0f6c2d9e4b71_document_management_odoo_groups.py"
)

# What each group held before this migration.
OLD_RIGHTS = {
    "Document Management User": {"read", "export_formulation", "export_deviation"},
    "Document Management Manager": {
        "read",
        "export_formulation",
        "export_deviation",
        "export_change_order",
        "configure",
        "word_demo",
    },
    "Document Management Admin": {
        "read",
        "export_formulation",
        "export_deviation",
        "export_change_order",
        "configure",
        "word_demo",
        "delete",
    },
}


def _migration():
    spec = importlib.util.spec_from_file_location("dm_odoo_groups", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _groups(conn, user_id) -> dict[str, set[str]]:
    rows = conn.execute(
        sa.text(
            "SELECT g.name, g.permissions FROM user_groups ug "
            "JOIN security_groups g ON g.id = ug.group_id "
            "WHERE ug.user_id = :u AND g.app_name = 'document_management'"
        ),
        {"u": user_id},
    )
    return {name: set(permissions.split(",")) for name, permissions in rows}


def test_every_member_moves_across_and_keeps_every_right(client, db, dm_company):
    from core.db import engine

    mig = _migration()
    ada = role(client, db, dm_company, "Document Management User")  # Admin below
    mia = role(client, db, dm_company, "Document Management Manager")
    uma = role(client, db, dm_company, "Document Management User")
    before = {
        ada["user_id"]: "Document Management Admin",
        mia["user_id"]: "Document Management Manager",
        uma["user_id"]: "Document Management User",
    }
    db.rollback()

    conn = engine.connect()
    trans = conn.begin()
    try:
        conn.execute(sa.text("SET LOCAL lock_timeout = '15s'"))
        # The Admin group, as a database migrated before this one holds it.
        admin_id = conn.execute(
            sa.text(
                "INSERT INTO security_groups (id, name, app_name, permissions, is_default) "
                "VALUES (gen_random_uuid(), :n, 'document_management', :p, false) "
                "RETURNING id"
            ),
            {
                "n": mig.ADMIN,
                "p": ",".join(sorted(OLD_RIGHTS["Document Management Admin"])),
            },
        ).scalar()
        conn.execute(
            sa.text("DELETE FROM user_groups WHERE user_id = :u"), {"u": ada["user_id"]}
        )
        conn.execute(
            sa.text(
                "INSERT INTO user_groups (id, user_id, group_id, company_id) "
                "VALUES (gen_random_uuid(), :u, :g, :c)"
            ),
            {"u": ada["user_id"], "g": admin_id, "c": dm_company.id},
        )

        mig.regroup(conn)
        mig.regroup(conn)  # a second run changes nothing

        assert set(_groups(conn, ada["user_id"])) == {mig.MANAGER, mig.VERIFIER}
        assert set(_groups(conn, mia["user_id"])) == {mig.MANAGER, mig.VERIFIER}
        assert set(_groups(conn, uma["user_id"])) == {mig.USER, mig.VERIFIER}
        for user_id, old_group in before.items():
            rights = set().union(*_groups(conn, user_id).values())
            assert OLD_RIGHTS[old_group] <= rights, old_group
        assert (
            conn.execute(
                sa.text(
                    "SELECT count(*) FROM security_groups "
                    "WHERE app_name = 'document_management' AND name = :n"
                ),
                {"n": mig.ADMIN},
            ).scalar()
            == 0
        )
    finally:
        trans.rollback()
        conn.close()


def test_the_migration_writes_what_the_app_declares():
    """Its placeholder permissions are the ones boot-sync writes, less the
    `word_demo` verb that left with Word Demo (7ba9a21c19db, 2026-10-16)."""
    from api.v1.document_management.permissions import APP_PERMISSIONS

    declared = {
        name: ",".join(sorted(verbs))
        for name, verbs in APP_PERMISSIONS["document_management"].items()
    }
    written = {
        name: ",".join(sorted(set(verbs.split(",")) - {"word_demo"}))
        for name, verbs in _migration()._PERMISSIONS.items()
    }
    assert declared == written
