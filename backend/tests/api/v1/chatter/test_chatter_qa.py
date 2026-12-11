"""Adversarial QA pass for Chatter — tenant isolation, RBAC inheritance, the
field-tracking edge cases, and the tracking → notification → inbox path.
"""

import uuid

import pytest

from core.security import generate_otp


def _hr_user_in_company(client, db, company_id, group="Employee Admin"):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"qa_chatter_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company_id
    if group:
        g = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "hr_employees", SecurityGroup.name == group
            )
            .first()
        )
        db.add(UserGroup(user_id=user.id, group_id=g.id, company_id=company_id))
    db.commit()
    db.refresh(user)
    resp = client.post("/auth/token", data={"username": email, "password": password})
    return {
        "id": user.id,
        "headers": {"Authorization": f"Bearer {resp.json()['access_token']}"},
    }


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    c = Company(id=uuid.uuid4(), company_name="QA Chatter Other Tenant")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _tracking(client, headers, emp_id):
    r = client.get(f"/chatter/employees/{emp_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    return [m for m in r.json() if m["message_type"] == "tracking"]


# ── Tenant isolation ──────────────────────────────────────────────────────────


def test_other_tenant_hr_user_cannot_read_record_thread(
    client, db, hr_admin, seeded_employee, other_company
):
    """Even with hr_employees rights in *their own* company, a user can't reach
    another tenant's employee thread (record is company-scoped → 404)."""
    other = _hr_user_in_company(client, db, other_company.id)
    r = client.get(
        f"/chatter/employees/{seeded_employee['id']}/messages",
        headers=other["headers"],
    )
    assert r.status_code == 404


def test_other_tenant_cannot_post_to_record(client, db, seeded_employee, other_company):
    other = _hr_user_in_company(client, db, other_company.id)
    r = client.post(
        f"/chatter/employees/{seeded_employee['id']}/messages",
        json={"body": "leak attempt"},
        headers=other["headers"],
    )
    assert r.status_code == 404


# ── RBAC inheritance ──────────────────────────────────────────────────────────


def test_outsider_without_hr_access_forbidden(client, outsider, seeded_employee):
    assert (
        client.get(
            f"/chatter/employees/{seeded_employee['id']}/messages",
            headers=outsider["headers"],
        ).status_code
        == 403
    )


def test_unknown_res_model_404_before_anything(client, hr_admin):
    assert (
        client.get(
            f"/chatter/widgets/{uuid.uuid4()}/messages", headers=hr_admin["headers"]
        ).status_code
        == 404
    )


def test_cannot_delete_tracking_message(client, hr_admin, seeded_employee):
    emp = seeded_employee["id"]
    client.put(
        f"/hr/employees/{emp}",
        json={"job_title": "Lead"},
        headers=hr_admin["headers"],
    )
    tracking = _tracking(client, hr_admin["headers"], emp)
    assert tracking
    r = client.delete(
        f"/chatter/messages/{tracking[0]['id']}", headers=hr_admin["headers"]
    )
    assert r.status_code == 422


def test_non_author_non_admin_cannot_delete_comment(
    client, hr_admin, hr_viewer, seeded_employee
):
    emp = seeded_employee["id"]
    msg = client.post(
        f"/chatter/employees/{emp}/messages",
        json={"body": "admin's comment"},
        headers=hr_admin["headers"],
    ).json()
    r = client.delete(f"/chatter/messages/{msg['id']}", headers=hr_viewer["headers"])
    assert r.status_code == 403


# ── Field-tracking edge cases ─────────────────────────────────────────────────


def test_no_op_update_creates_no_tracking(client, hr_admin, seeded_employee):
    emp = seeded_employee["id"]
    # seeded_employee was created with job_title "Engineer"; set it to the same value.
    r = client.put(
        f"/hr/employees/{emp}",
        json={"job_title": "Engineer"},
        headers=hr_admin["headers"],
    )
    assert r.status_code == 200
    assert _tracking(client, hr_admin["headers"], emp) == []


def test_multi_field_change_is_one_message_many_values(
    client, hr_admin, seeded_employee
):
    emp = seeded_employee["id"]
    r = client.put(
        f"/hr/employees/{emp}",
        json={"job_title": "Staff Eng", "status": "on_leave"},
        headers=hr_admin["headers"],
    )
    assert r.status_code == 200
    tracking = _tracking(client, hr_admin["headers"], emp)
    assert len(tracking) == 1, "one update → one tracking message"
    fields = {tv["field_name"] for tv in tracking[0]["tracking_values"]}
    assert {"job_title", "status"} <= fields


def test_mention_of_nonexistent_user_is_ignored(client, hr_admin, seeded_employee):
    emp = seeded_employee["id"]
    r = client.post(
        f"/chatter/employees/{emp}/messages",
        json={"body": "hi ghost", "mentioned_user_ids": [str(uuid.uuid4())]},
        headers=hr_admin["headers"],
    )
    assert r.status_code == 201  # silently ignores the unknown mention


# ── Tracking → notification → inbox (end to end) ──────────────────────────────


def test_follower_gets_inbox_notification_on_tracked_change(
    client, hr_admin, hr_viewer, seeded_employee
):
    emp = seeded_employee["id"]
    # hr_viewer follows the employee record
    client.post(
        f"/chatter/employees/{emp}/followers",
        json={"user_id": str(hr_viewer["id"])},
        headers=hr_admin["headers"],
    )
    # hr_admin changes a tracked field
    client.put(
        f"/hr/employees/{emp}",
        json={"status": "on_leave"},
        headers=hr_admin["headers"],
    )
    inbox = client.get("/synapse/inbox", headers=hr_viewer["headers"]).json()
    matching = [n for n in inbox.get("notifications", []) if n["res_id"] == str(emp)]
    assert matching, f"follower should be notified of the tracked change, got {inbox}"
    # The actor is not notified of their own change.
    inbox_admin = client.get("/synapse/inbox", headers=hr_admin["headers"]).json()
    assert not [
        n for n in inbox_admin.get("notifications", []) if n["res_id"] == str(emp)
    ]
