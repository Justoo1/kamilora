"""Facility RBAC — group sync and permission-wiring smoke test (ERP-503).

Full CRUD/transition permission matrices live in each Sprint 2 ticket's own
test file (test_reservations_crud.py, test_admin_crud.py, etc.) — this file
only proves the RBAC plumbing itself is wired correctly end-to-end.
"""

from api.v1.facility.permissions import APP_PERMISSIONS


def test_facility_groups_synced_at_startup(db):
    from api.v1.security_groups.models import SecurityGroup

    for group_name, perms in APP_PERMISSIONS["facility"].items():
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "facility",
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, f"{group_name} should be auto-synced"
        assert set(group.permissions.split(",")) == set(perms)


def test_facility_user_gets_403_on_write(client, facility_user_headers):
    resp = client.post(
        "/facility/floors",
        json={"name": "Smoke Test Floor"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_facility_manager_can_manage_config(client, facility_manager_headers):
    resp = client.post(
        "/facility/floors",
        json={"name": "Smoke Test Floor"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text


def test_facility_coordinator_cannot_manage_config(
    client, facility_coordinator_headers
):
    resp = client.post(
        "/facility/floors",
        json={"name": "Smoke Test Floor"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 403, resp.text


def test_anonymous_access_is_rejected(client):
    resp = client.post("/facility/floors", json={"name": "Smoke Test Floor"})
    assert resp.status_code in (401, 403), resp.text
