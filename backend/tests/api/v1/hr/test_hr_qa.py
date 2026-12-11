"""Adversarial QA pass for the Employee (HR) module.

Covers tenant isolation, RBAC on the hr_employees sub-app, the seepersonaldata
field-visibility gate, the company directory's non-leakage, uniqueness, validation,
and lifecycle.

Findings that represent *current behaviour we believe is wrong* are encoded as
``xfail`` tests (strict=False): they document the expected-secure behaviour as an
executable spec without turning the suite red. When the owner fixes the module the
xfail flips to xpass and the marker is removed. See qa/reports for the writeup.
"""

import uuid

import pytest

from core.security import generate_otp

PERSONAL_FIELDS = [
    "date_of_birth",
    "personal_email",
    "personal_phone",
    "gender",
    "nationality",
    "notes",
]


def _user(client, db, company_id, *, hr_group=None):
    """Register + verify a user, attach to a company, optionally assign an
    hr_employees group, log in. Returns {id, email, headers}."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"hrqa_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company_id
    if hr_group:
        g = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "hr_employees", SecurityGroup.name == hr_group
            )
            .first()
        )
        assert g is not None, f"{hr_group} should be synced from APP_PERMISSIONS"
        db.add(UserGroup(user_id=user.id, group_id=g.id, company_id=company_id))
    db.commit()
    db.refresh(user)
    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {
        "id": user.id,
        "email": email,
        "headers": {"Authorization": f"Bearer {resp.json()['access_token']}"},
    }


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    c = Company(id=uuid.uuid4(), company_name="QA HR Other Tenant")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _create_employee(client, headers, **fields):
    body = {"first_name": "Test", "last_name": "Person", **fields}
    r = client.post("/hr/employees", json=body, headers=headers)
    assert r.status_code in (200, 201), r.text
    return r.json()


# ── Tenant isolation ──────────────────────────────────────────────────────────


def test_other_tenant_cannot_read_employee(client, db, seeded_company, other_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    emp = _create_employee(client, admin["headers"], first_name="Alice")
    other_admin = _user(client, db, other_company.id, hr_group="Employee Admin")
    r = client.get(f"/hr/employees/{emp['id']}", headers=other_admin["headers"])
    assert r.status_code == 404


def test_other_tenant_employee_not_in_list(client, db, seeded_company, other_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    emp = _create_employee(client, admin["headers"], first_name="Bob")
    other_admin = _user(client, db, other_company.id, hr_group="Employee Admin")
    listed = client.get("/hr/employees", headers=other_admin["headers"]).json()
    ids = [
        e["id"] for e in listed.get("items", listed if isinstance(listed, list) else [])
    ]
    assert emp["id"] not in ids


# ── RBAC ──────────────────────────────────────────────────────────────────────


def test_unauthenticated_blocked(client):
    assert client.get("/hr/employees").status_code == 401


def test_companyless_user_forbidden(client, companyless_user_headers):
    assert (
        client.get("/hr/employees", headers=companyless_user_headers).status_code == 403
    )


def test_viewer_can_read_but_not_create_or_delete(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(client, admin["headers"], first_name="Carol")
    assert client.get("/hr/employees", headers=viewer["headers"]).status_code == 200
    assert (
        client.post(
            "/hr/employees",
            json={"first_name": "X", "last_name": "Y"},
            headers=viewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/hr/employees/{emp['id']}", headers=viewer["headers"]
        ).status_code
        == 403
    )


# ── Personal-data visibility gate (seepersonaldata) ───────────────────────────


def test_viewer_does_not_see_personal_data_of_others(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client,
        admin["headers"],
        first_name="Dana",
        date_of_birth="1990-01-01",
        personal_email="dana.personal@x.com",
        personal_phone="+1-555-1212",
    )
    got = client.get(f"/hr/employees/{emp['id']}", headers=viewer["headers"]).json()
    for f in PERSONAL_FIELDS:
        assert got.get(f) is None, f"viewer leaked personal field {f}={got.get(f)!r}"


def test_admin_sees_personal_data(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    emp = _create_employee(
        client,
        admin["headers"],
        first_name="Erin",
        date_of_birth="1988-05-05",
        personal_email="erin.personal@x.com",
    )
    got = client.get(f"/hr/employees/{emp['id']}", headers=admin["headers"]).json()
    assert got["personal_email"] == "erin.personal@x.com"
    assert got["date_of_birth"] == "1988-05-05"


def test_user_sees_own_personal_data_even_as_viewer(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client,
        admin["headers"],
        first_name="Frank",
        personal_email="frank.personal@x.com",
        user_id=str(viewer["id"]),
    )
    # Viewing their own linked record → personal data visible.
    got = client.get(f"/hr/employees/{emp['id']}", headers=viewer["headers"]).json()
    assert got["personal_email"] == "frank.personal@x.com"
    # /employees/me too
    me = client.get("/hr/employees/me", headers=viewer["headers"]).json()
    assert me["personal_email"] == "frank.personal@x.com"


# ── Directory must never leak personal fields ─────────────────────────────────


def test_directory_excludes_personal_fields(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    _create_employee(
        client,
        admin["headers"],
        first_name="Gina",
        personal_email="gina.personal@x.com",
        date_of_birth="1991-02-02",
    )
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    res = client.get("/hr/directory", headers=viewer["headers"]).json()
    items = res.get("items", res if isinstance(res, list) else [])
    for item in items:
        for f in PERSONAL_FIELDS:
            assert f not in item, f"directory exposes personal field {f}"


# ── Uniqueness & validation ───────────────────────────────────────────────────


def test_duplicate_employee_number_rejected(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    _create_employee(client, admin["headers"], first_name="H1", employee_number="EQA-1")
    r = client.post(
        "/hr/employees",
        json={"first_name": "H2", "last_name": "P", "employee_number": "EQA-1"},
        headers=admin["headers"],
    )
    assert r.status_code == 409


def test_missing_required_field_rejected(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    r = client.post(
        "/hr/employees", json={"first_name": "NoLast"}, headers=admin["headers"]
    )
    assert r.status_code == 422


# ── Lifecycle ─────────────────────────────────────────────────────────────────


def test_deactivate_then_activate(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    emp = _create_employee(client, admin["headers"], first_name="Ivy")
    de = client.delete(f"/hr/employees/{emp['id']}", headers=admin["headers"]).json()
    assert de["status"] == "inactive"
    re = client.post(
        f"/hr/employees/{emp['id']}/activate", headers=admin["headers"]
    ).json()
    assert re["status"] == "active"


# ── HR-1 / HR-2 regression tests (was xfail; FIXED 2026-06-04) ────────────────
# A user editing their OWN record without hr_employees:update may only change
# benign personal fields; privileged fields are rejected with 403.


def test_self_update_cannot_change_status(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client, admin["headers"], first_name="Jay", user_id=str(viewer["id"])
    )
    r = client.put(
        f"/hr/employees/{emp['id']}",
        json={"status": "on_leave"},
        headers=viewer["headers"],
    )
    # Secure expectation: a read-only user can't put themselves on leave.
    assert r.status_code == 403 or r.json().get("status") == "active"


def test_self_update_cannot_change_job_title(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client,
        admin["headers"],
        first_name="Kim",
        job_title="Analyst",
        user_id=str(viewer["id"]),
    )
    r = client.put(
        f"/hr/employees/{emp['id']}",
        json={"job_title": "Chief Executive Officer"},
        headers=viewer["headers"],
    )
    assert r.status_code == 403 or r.json().get("job_title") == "Analyst"


def test_self_update_cannot_relink_user(client, db, seeded_company):
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    other = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client, admin["headers"], first_name="Lee", user_id=str(viewer["id"])
    )
    r = client.put(
        f"/hr/employees/{emp['id']}",
        json={"user_id": str(other["id"])},
        headers=viewer["headers"],
    )
    assert r.status_code == 403 or r.json().get("user_id") == str(viewer["id"])


def test_self_update_allows_personal_fields(client, db, seeded_company):
    """The fix must not over-restrict: an owner can still edit benign personal info."""
    admin = _user(client, db, seeded_company.id, hr_group="Employee Admin")
    viewer = _user(client, db, seeded_company.id, hr_group="Employee User")
    emp = _create_employee(
        client, admin["headers"], first_name="Mia", user_id=str(viewer["id"])
    )
    r = client.put(
        f"/hr/employees/{emp['id']}",
        json={"personal_phone": "+1-555-9000", "personal_email": "mia@home.com"},
        headers=viewer["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["personal_phone"] == "+1-555-9000"
