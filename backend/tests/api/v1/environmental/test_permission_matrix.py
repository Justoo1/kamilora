"""Who can do what.

Two verbs here exist specifically because the legacy got them wrong:

``manage_thresholds``
    The Odoo ACL granted ``base.group_user`` — every internal user — full CRUD
    on ``temperature.range``, the table holding the alarm limits. Anyone with a
    login could silence environmental monitoring for the whole facility.

``alarm_receive``
    Replaces a group that was looked up by its **display name**
    (``search([('name', '=', 'Alarm Mail User')])``), so renaming it in the UI
    would have silently disabled every alarm.
"""

from __future__ import annotations

BASE = "/environmental"


def test_viewer_can_read_but_not_configure(client, env_viewer_headers):
    assert client.get(f"{BASE}/devices", headers=env_viewer_headers).status_code == 200
    assert (
        client.get(f"{BASE}/dashboard", headers=env_viewer_headers).status_code == 200
    )
    assert client.get(f"{BASE}/alarms", headers=env_viewer_headers).status_code == 200

    created = client.post(
        f"{BASE}/devices",
        headers=env_viewer_headers,
        json={"serial_number": "VIEWER-SHOULD-NOT"},
    )
    assert created.status_code == 403


def test_a_viewer_cannot_touch_the_alarm_limits(client, env_viewer_headers):
    """The specific legacy hole: read access must not imply editing thresholds."""
    assert (
        client.get(f"{BASE}/thresholds", headers=env_viewer_headers).status_code == 200
    )

    response = client.post(
        f"{BASE}/thresholds",
        headers=env_viewer_headers,
        json={
            "name": "Silenced",
            "metric": "temperature",
            "scope": "company",
            "min_value": -100,
            "max_value": 100,
        },
    )
    assert response.status_code == 403


def test_technician_can_acknowledge_but_not_edit_thresholds(
    client, env_technician_headers
):
    """A technician fields alarms; changing what counts as an alarm is a
    different job."""
    response = client.post(
        f"{BASE}/thresholds",
        headers=env_technician_headers,
        json={
            "name": "Nope",
            "metric": "temperature",
            "scope": "company",
            "min_value": 0,
            "max_value": 50,
        },
    )
    assert response.status_code == 403

    # But the acknowledge route is reachable — 404 on a made-up id proves the
    # guard let us through to the handler.
    ack = client.post(
        f"{BASE}/alarms/00000000-0000-0000-0000-000000000000/acknowledge",
        headers=env_technician_headers,
        json={"note": "seen"},
    )
    assert ack.status_code == 404


def test_technician_cannot_configure_devices(client, env_technician_headers):
    response = client.post(
        f"{BASE}/devices",
        headers=env_technician_headers,
        json={"serial_number": "TECH-SHOULD-NOT"},
    )
    assert response.status_code == 403


def test_manager_can_configure_devices_and_thresholds(client, env_manager_headers):
    device = client.post(
        f"{BASE}/devices",
        headers=env_manager_headers,
        json={"serial_number": "MGR-OK-0001", "label": "Manager test"},
    )
    assert device.status_code == 201, device.text

    threshold = client.post(
        f"{BASE}/thresholds",
        headers=env_manager_headers,
        json={
            "name": "Manager band",
            "metric": "air_velocity",
            "scope": "company",
            "min_value": 0.0,
            "max_value": 1.0,
        },
    )
    assert threshold.status_code == 201, threshold.text


def test_manager_cannot_bulk_delete_devices(client, env_manager_headers):
    """``delete`` is Admin-only — the manager ladder stops short of it.

    Deleting a device cascades its readings, which is the only action in this
    module that destroys monitoring history.
    """
    response = client.post(
        f"{BASE}/devices/bulk-delete",
        headers=env_manager_headers,
        json={"ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 403


def test_manager_can_bulk_delete_thresholds(client, env_manager_headers):
    """Threshold deletion rides on ``manage_thresholds``, NOT on ``delete``.

    The two verbs are deliberately split this way and the comment block in
    ``permissions.py`` once claimed the opposite, so this pins which half is
    real. Two reasons it sits here:

    * bulk-delete is the only route that removes a threshold — there is no
      single-row DELETE — so requiring ``delete`` would leave a Manager able to
      create and edit limits but never retire one, i.e. "threshold CRUD" minus
      the D;
    * it would not buy a security boundary anyway. What ``manage_thresholds``
      guards is somebody silencing the facility's alarms, and anyone who can
      PATCH ``is_active = false`` has already achieved exactly that.

    Deleting a threshold destroys no readings, which is what separates it from
    deleting a device.
    """
    response = client.post(
        f"{BASE}/thresholds/bulk-delete",
        headers=env_manager_headers,
        json={"ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == 0


def test_technician_cannot_bulk_delete_thresholds(client, env_technician_headers):
    """The boundary that does matter: no ``manage_thresholds``, no removal."""
    response = client.post(
        f"{BASE}/thresholds/bulk-delete",
        headers=env_technician_headers,
        json={"ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 403


def test_admin_can_bulk_delete(client, env_admin_headers):
    response = client.post(
        f"{BASE}/devices/bulk-delete",
        headers=env_admin_headers,
        json={"ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 200
    assert response.json()["deleted"] == 0


def test_alarm_recipient_addon_grants_read_and_nothing_more(
    client, env_alarm_recipient_headers
):
    """The add-on must be usable on its own and must not smuggle in a ladder
    verb — it exists so the facility vet hears about an excursion without
    gaining the ability to reconfigure monitoring."""
    assert (
        client.get(f"{BASE}/alarms", headers=env_alarm_recipient_headers).status_code
        == 200
    )

    assert (
        client.post(
            f"{BASE}/devices",
            headers=env_alarm_recipient_headers,
            json={"serial_number": "RECIPIENT-NO"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/thresholds",
            headers=env_alarm_recipient_headers,
            json={
                "name": "No",
                "metric": "temperature",
                "scope": "company",
                "max_value": 30,
            },
        ).status_code
        == 403
    )
    # And it cannot acknowledge: receiving an alarm is not the same as
    # answering for it.
    assert (
        client.post(
            f"{BASE}/alarms/00000000-0000-0000-0000-000000000000/acknowledge",
            headers=env_alarm_recipient_headers,
            json={},
        ).status_code
        == 403
    )


def test_unauthenticated_requests_are_rejected(client):
    assert client.get(f"{BASE}/devices").status_code in (401, 403)
    assert client.get(f"{BASE}/dashboard").status_code in (401, 403)


def test_every_guard_verb_exists_in_the_registry():
    """``_guard`` raises at import on an unknown verb; this proves the guards
    and APP_PERMISSIONS have not drifted."""
    from api.v1.environmental.dependencies import ENVIRONMENTAL_VERBS
    from api.v1.environmental.permissions import APP_PERMISSIONS

    declared = {
        verb for verbs in APP_PERMISSIONS["environmental"].values() for verb in verbs
    }
    assert declared == set(ENVIRONMENTAL_VERBS)
    # alarm_receive is a recipient marker, not a route guard — but it must be
    # declared so the group editor offers it and _guard would accept it.
    assert "alarm_receive" in declared
