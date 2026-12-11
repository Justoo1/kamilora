"""Chatter inherits the parent record's RBAC: access to a record's thread is gated by
the ``hr_employees`` app permissions, not a chatter-specific role."""

import uuid


def test_unknown_res_model_is_404(client, hr_admin):
    resp = client.get(
        f"/chatter/not_a_real_model/{uuid.uuid4()}/messages",
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 404


def test_viewer_can_read_thread(client, hr_viewer, seeded_employee):
    emp_id = seeded_employee["id"]
    resp = client.get(
        f"/chatter/employees/{emp_id}/messages", headers=hr_viewer["headers"]
    )
    assert resp.status_code == 200


def test_user_without_hr_access_is_forbidden(client, outsider, seeded_employee):
    emp_id = seeded_employee["id"]
    resp = client.get(
        f"/chatter/employees/{emp_id}/messages", headers=outsider["headers"]
    )
    assert resp.status_code == 403


def test_unauthenticated_request_is_rejected(client, seeded_employee):
    emp_id = seeded_employee["id"]
    resp = client.get(f"/chatter/employees/{emp_id}/messages")
    assert resp.status_code == 401


def test_outsider_cannot_post(client, outsider, seeded_employee):
    emp_id = seeded_employee["id"]
    resp = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "should be blocked"},
        headers=outsider["headers"],
    )
    assert resp.status_code == 403
