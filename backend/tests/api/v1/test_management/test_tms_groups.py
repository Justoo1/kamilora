"""Odoo's Test System Groups, by Odoo's names (QA round, decision 25).

Each group alone, so a right is proved to come from the group meant to carry
it; and migration `8b4e1d7c3a95`, which moves the old tiers' members across
without anyone losing a right they held.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

from .conftest import (
    ARCHIVIST,
    BASE,
    PAIN_REPORTING,
    SUPER_USER,
    USER,
    VACCINATION_MANAGER,
    VACCINATION_REPORT,
    VIEWER,
    _login,
    _make_role_user,
)

MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "app"
    / "alembic"
    / "versions"
    / "8b4e1d7c3a95_tms_odoo_groups.py"
)


@pytest.fixture
def headers_for(client, db, tms_company):
    def make(*groups):
        return _login(
            client, _make_role_user(client, db, tms_company, groups=list(groups))
        )

    return make


def _status(client, method, path, headers, **kwargs):
    return client.request(
        method, f"{BASE}{path}", headers=headers, **kwargs
    ).status_code


# ── Each group alone ────────────────────────────────────────────────────────


def test_the_super_user_deletes_configures_and_amends_identity(
    client, headers_for, species, test_system
):
    headers = headers_for(SUPER_USER)
    renamed = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=headers,
        json={"name": "TS77777"},
    )
    assert renamed.status_code == 200, renamed.text
    strain = client.post(
        f"{BASE}/strains",
        headers=headers,
        json={"species_id": str(species.id), "name": "Sprague-Dawley"},
    )
    assert strain.status_code == 201, strain.text
    assert (
        _status(client, "DELETE", f"/test-systems/{test_system['id']}", headers) == 204
    )


def test_the_super_user_does_not_archive(client, headers_for, test_system):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=headers_for(SUPER_USER),
        json={"is_active": False},
    )
    assert response.status_code == 403, response.text


def test_the_archivist_archives_and_restores_but_does_not_delete(
    client, headers_for, test_system
):
    """With Test System User, as every Odoo user was one: the Archive field is
    on the Edit form."""
    headers = headers_for(USER, ARCHIVIST)
    url = f"{BASE}/test-systems/{test_system['id']}"
    for active in (False, True):
        response = client.patch(url, headers=headers, json={"is_active": active})
        assert response.status_code == 200, response.text
        assert response.json()["is_active"] is active
    assert (
        _status(client, "DELETE", f"/test-systems/{test_system['id']}", headers) == 403
    )


def test_the_archivist_alone_only_reads(client, headers_for, test_system):
    headers = headers_for(ARCHIVIST)
    assert _status(client, "GET", f"/test-systems/{test_system['id']}", headers) == 200
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert response.status_code == 403, response.text


@pytest.mark.parametrize(
    ("path", "group"),
    [
        ("/reports/due-dates", VACCINATION_REPORT),
        ("/reports/pain-category", PAIN_REPORTING),
    ],
)
def test_each_odoo_report_is_its_own_group_s(client, headers_for, path, group):
    assert _status(client, "GET", path, headers_for(group)) == 200
    for others in ([USER], [SUPER_USER, ARCHIVIST], [VIEWER], [VACCINATION_MANAGER]):
        assert _status(client, "GET", path, headers_for(*others)) == 403, others


def test_every_group_reads_the_colony(client, headers_for, test_system):
    for group in (
        USER,
        SUPER_USER,
        ARCHIVIST,
        VACCINATION_MANAGER,
        VACCINATION_REPORT,
        PAIN_REPORTING,
        VIEWER,
    ):
        assert _status(client, "GET", "/test-systems", headers_for(group)) == 200, group


def test_the_user_records_and_imports_but_does_not_configure(
    client, headers_for, species, test_system
):
    headers = headers_for(USER)
    weight = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=headers,
        json={"value": "12.5", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    assert weight.status_code == 201, weight.text
    template = client.get(f"{BASE}/weights/import/template", headers=headers)
    assert template.status_code == 200, template.text
    strain = client.post(
        f"{BASE}/strains",
        headers=headers,
        json={"species_id": str(species.id), "name": "Sprague-Dawley"},
    )
    assert strain.status_code == 403, strain.text


# ── The migration ───────────────────────────────────────────────────────────

OLD_RIGHTS = {
    "Test System Admin": {
        "read",
        "create",
        "update",
        "delete",
        "configure",
        "review_exam",
        "intake",
        "import_weights",
        "archive",
        "amend_identity",
    },
    "Test System Manager": {
        "read",
        "create",
        "update",
        "configure",
        "review_exam",
        "intake",
        "import_weights",
        "archive",
    },
    "Test System User": {"read", "create", "update", "import_weights"},
    "Test System Viewer": {"read"},
}


def _migration():
    spec = importlib.util.spec_from_file_location("tms_odoo_groups", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _groups(conn, user_id) -> dict[str, set[str]]:
    rows = conn.execute(
        sa.text(
            "SELECT g.name, g.permissions FROM user_groups ug "
            "JOIN security_groups g ON g.id = ug.group_id "
            "WHERE ug.user_id = :u AND g.app_name = 'test_management' "
            # Granted, not come-along: a Test System User is a Veterinary User
            # since 2026-11-18, and Veterinary Care's companions include the
            # Test System Viewer.
            "AND (ug.granted_via IS NULL OR ug.granted_via NOT LIKE 'companion:%')"
        ),
        {"u": user_id},
    )
    return {name: set(permissions.split(",")) for name, permissions in rows}


def test_every_member_moves_across_and_keeps_every_right(client, db, tms_company):
    from core.db import engine

    mig = _migration()
    # Planted below in the old Admin and Manager groups.
    ada = _make_role_user(client, db, tms_company, groups=[VIEWER])
    mia = _make_role_user(client, db, tms_company, groups=[VIEWER])
    uma = _make_role_user(client, db, tms_company, groups=[USER])
    vic = _make_role_user(client, db, tms_company, groups=[VIEWER])
    before = {
        ada["user_id"]: "Test System Admin",
        mia["user_id"]: "Test System Manager",
        uma["user_id"]: "Test System User",
        vic["user_id"]: "Test System Viewer",
    }
    db.rollback()

    conn = engine.connect()
    trans = conn.begin()
    try:
        conn.execute(sa.text("SET LOCAL lock_timeout = '15s'"))
        # Boot-sync never deletes a group, so a test database synced by an
        # older build may still hold them: start from none.
        conn.execute(
            sa.text(
                "DELETE FROM security_groups WHERE app_name = 'test_management' "
                "AND name IN (:a, :m)"
            ),
            {"a": mig.ADMIN, "m": mig.MANAGER},
        )
        # The two old groups, as a database migrated before this one holds them.
        for creds, name in ((ada, mig.ADMIN), (mia, mig.MANAGER)):
            group_id = conn.execute(
                sa.text(
                    "INSERT INTO security_groups (id, name, app_name, permissions, is_default) "
                    "VALUES (gen_random_uuid(), :n, 'test_management', :p, false) "
                    "RETURNING id"
                ),
                {"n": name, "p": ",".join(sorted(OLD_RIGHTS[name]))},
            ).scalar()
            conn.execute(
                sa.text("DELETE FROM user_groups WHERE user_id = :u"),
                {"u": creds["user_id"]},
            )
            conn.execute(
                sa.text(
                    "INSERT INTO user_groups (id, user_id, group_id, company_id) "
                    "VALUES (gen_random_uuid(), :u, :g, :c)"
                ),
                {"u": creds["user_id"], "g": group_id, "c": tms_company.id},
            )

        mig.regroup(conn)
        mig.regroup(conn)  # a second run changes nothing

        assert set(_groups(conn, ada["user_id"])) == {
            mig.USER,
            mig.SUPER_USER,
            mig.ARCHIVIST,
            mig.VACCINATION_MANAGER,
            mig.VACCINATION_REPORT,
            mig.PAIN_REPORTING,
        }
        assert set(_groups(conn, mia["user_id"])) == {
            mig.USER,
            mig.SUPER_USER,
            mig.ARCHIVIST,
        }
        assert set(_groups(conn, uma["user_id"])) == {mig.USER}
        assert set(_groups(conn, vic["user_id"])) == {mig.VIEWER}
        for user_id, old_group in before.items():
            rights = set().union(*_groups(conn, user_id).values())
            assert OLD_RIGHTS[old_group] <= rights, old_group
        for gone in (mig.ADMIN, mig.MANAGER):
            assert (
                conn.execute(
                    sa.text(
                        "SELECT count(*) FROM security_groups "
                        "WHERE app_name = 'test_management' AND name = :n"
                    ),
                    {"n": gone},
                ).scalar()
                == 0
            )
    finally:
        trans.rollback()
        conn.close()


def test_the_migration_writes_what_the_app_declares():
    """Its placeholder permissions are the ones boot-sync will write."""
    from api.v1.test_management.permissions import APP_PERMISSIONS

    declared = {
        name: ",".join(sorted(verbs))
        for name, verbs in APP_PERMISSIONS["test_management"].items()
    }
    assert declared == _migration()._PERMISSIONS
