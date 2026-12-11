import uuid

from tests.api.v1.sop_tracker.conftest import grant_sop_group


def _new_payload(prefix: str = "RG") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {"name": f"{prefix} Group {suffix}"}


def _build_other_tenant_admin(client, db):
    """Build a fresh tenant Company + sop_admin user for cross-tenant tests."""
    from api.v1.company.models import Company
    from api.v1.users.models import User
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_sop_admin_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = other_company.id

    user.is_admin = True
    db.commit()

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, {"Authorization": f"Bearer {token}"}


def test_create_reading_group_happy_path(client, sop_admin_headers):
    payload = {"name": f"QC Lab {uuid.uuid4().hex[:6]}"}
    response = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == payload["name"]
    assert body["employee_count"] == 0
    assert body["document_count"] == 0
    assert "id" in body


def test_create_duplicate_name_409(client, sop_admin_headers):
    payload = _new_payload()
    first = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert first.status_code == 201, first.text

    response = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert response.status_code == 409, response.text
    assert payload["name"] in response.json()["message"]


def test_list_returns_only_caller_tenant(client, db, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    a_rg_id = created.json()["id"]

    _other_company, other_headers = _build_other_tenant_admin(client, db)

    response = client.get("/sop_tracker/reading_groups/", headers=other_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "items" in body
    ids = {item["id"] for item in body["items"]}
    assert a_rg_id not in ids


def test_get_cross_tenant_404(client, db, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    _other_company, other_headers = _build_other_tenant_admin(client, db)

    response = client.get(f"/sop_tracker/reading_groups/{rg_id}", headers=other_headers)
    assert response.status_code == 404, response.text


def test_update_partial(client, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    new_name = f"Renamed {uuid.uuid4().hex[:6]}"
    response = client.put(
        f"/sop_tracker/reading_groups/{rg_id}",
        json={"name": new_name},
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == new_name


def test_update_name_collision_409(client, sop_admin_headers):
    x_payload = _new_payload("X")
    y_payload = _new_payload("Y")
    x_resp = client.post(
        "/sop_tracker/reading_groups/", json=x_payload, headers=sop_admin_headers
    )
    assert x_resp.status_code == 201, x_resp.text
    y_resp = client.post(
        "/sop_tracker/reading_groups/", json=y_payload, headers=sop_admin_headers
    )
    assert y_resp.status_code == 201, y_resp.text
    y_id = y_resp.json()["id"]

    response = client.put(
        f"/sop_tracker/reading_groups/{y_id}",
        json={"name": x_payload["name"]},
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text


def test_delete_admin_succeeds(client, db, sop_admin_headers):
    from api.v1.sop_tracker.models import ReadingGroup

    payload = _new_payload()
    created = client.post(
        "/sop_tracker/reading_groups/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    response = client.delete(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_admin_headers
    )
    assert response.status_code == 204, response.text

    db.expire_all()
    assert (
        db.query(ReadingGroup).filter(ReadingGroup.id == uuid.UUID(rg_id)).first()
        is None
    )


def _make_employee(db, seeded_company, *, with_user=True):
    """An HR Employee, optionally backed by a User so readings can fan out."""
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.users.models import User
    from core.security import hash_password

    suffix = uuid.uuid4().hex[:8]
    user_id = None
    if with_user:
        user = User(
            id=uuid.uuid4(),
            email=f"rg_del_{suffix}@test.com",
            password=hash_password("test-password"),
            company_id=seeded_company.id,
        )
        db.add(user)
        db.flush()
        user_id = user.id
        # A reader with no sop_tracker role can read nothing, and reading
        # creation now refuses to assign to them. See conftest.grant_sop_group.
        grant_sop_group(db, user_id)
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Del{suffix[:3]}",
        last_name="Tester",
        employment_type=EmploymentType.full_time,
        user_id=user_id,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_group_with_doc(client, headers):
    """Create a reading group plus a document that can be assigned to it."""
    suffix = uuid.uuid4().hex[:6]
    type_resp = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"DelType {suffix}", "code_prefix": f"DL-{suffix}"},
        headers=headers,
    )
    assert type_resp.status_code == 201, type_resp.text
    doc_resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"DelDoc {suffix}", "type_id": type_resp.json()["id"]},
        headers=headers,
    )
    assert doc_resp.status_code == 201, doc_resp.text
    group_resp = client.post(
        "/sop_tracker/reading_groups/", json=_new_payload(), headers=headers
    )
    assert group_resp.status_code == 201, group_resp.text
    return group_resp.json(), doc_resp.json()


def test_delete_blocked_when_employees_assigned(
    client, db, seeded_company, sop_admin_headers
):
    """A group with readers on it refuses to delete, naming what is in the way."""
    created = client.post(
        "/sop_tracker/reading_groups/", json=_new_payload(), headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    emp = _make_employee(db, seeded_company)
    assign = client.post(
        f"/sop_tracker/reading_groups/{rg_id}/employees",
        json={"employee_ids": [str(emp.id)]},
        headers=sop_admin_headers,
    )
    assert assign.status_code == 200, assign.text

    response = client.delete(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_admin_headers
    )
    assert response.status_code == 409, response.text
    msg = response.json()["message"]
    assert "1 reader(s)" in msg
    assert "document(s)" not in msg


def test_delete_blocked_when_documents_assigned(client, sop_admin_headers):
    group, doc = _make_group_with_doc(client, sop_admin_headers)

    assign = client.post(
        f"/sop_tracker/reading_groups/{group['id']}/documents",
        json={"document_ids": [doc["id"]]},
        headers=sop_admin_headers,
    )
    assert assign.status_code == 200, assign.text

    response = client.delete(
        f"/sop_tracker/reading_groups/{group['id']}", headers=sop_admin_headers
    )
    assert response.status_code == 409, response.text
    msg = response.json()["message"]
    assert "1 document(s)" in msg
    assert "reader(s)" not in msg


def test_delete_allowed_after_clearing_assignments(
    client, db, seeded_company, sop_admin_headers
):
    """The guard is a sequencing rule, not a permanent block — and it holds even
    once the group has spawned real reading records."""
    from datetime import UTC, datetime

    from api.v1.sop_tracker.models import (
        Reading,
        ReadingGroup,
        SopVersion,
        SopVersionState,
    )

    group, doc = _make_group_with_doc(client, sop_admin_headers)
    emp = _make_employee(db, seeded_company)

    # An approved version is what makes assignment fan out into readings.
    db.add(
        SopVersion(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            document_id=uuid.UUID(doc["id"]),
            state=SopVersionState.approved,
            owner_id=uuid.UUID(doc["owner_id"]),
            rev_number=1,
            revision_count=1,
            datetime_approved=datetime.now(UTC),
        )
    )
    db.commit()

    assert (
        client.post(
            f"/sop_tracker/reading_groups/{group['id']}/documents",
            json={"document_ids": [doc["id"]]},
            headers=sop_admin_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/sop_tracker/reading_groups/{group['id']}/employees",
            json={"employee_ids": [str(emp.id)]},
            headers=sop_admin_headers,
        ).status_code
        == 200
    )

    db.expire_all()
    assert (
        db.query(Reading)
        .filter(
            Reading.user_id == emp.user_id,
            Reading.document_id == uuid.UUID(doc["id"]),
        )
        .count()
        == 1
    ), "expected the assignment to have created a reading record"

    blocked = client.delete(
        f"/sop_tracker/reading_groups/{group['id']}", headers=sop_admin_headers
    )
    assert blocked.status_code == 409, blocked.text
    assert "reader(s) and 1 document(s)" in blocked.json()["message"]

    for path, key in (("employees", "employee_ids"), ("documents", "document_ids")):
        cleared = client.post(
            f"/sop_tracker/reading_groups/{group['id']}/{path}",
            json={key: []},
            headers=sop_admin_headers,
        )
        assert cleared.status_code == 200, cleared.text

    response = client.delete(
        f"/sop_tracker/reading_groups/{group['id']}", headers=sop_admin_headers
    )
    assert response.status_code == 204, response.text

    db.expire_all()
    assert (
        db.query(ReadingGroup).filter(ReadingGroup.id == uuid.UUID(group["id"])).first()
        is None
    )


def test_role_matrix_sop_user_cannot_manage(
    client, sop_admin_headers, sop_user_headers
):
    # Create one via admin so we have a row to PUT/DELETE
    created = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    post_resp = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_user_headers,
    )
    assert post_resp.status_code == 403, post_resp.text

    put_resp = client.put(
        f"/sop_tracker/reading_groups/{rg_id}",
        json={"name": f"Nope {uuid.uuid4().hex[:6]}"},
        headers=sop_user_headers,
    )
    assert put_resp.status_code == 403, put_resp.text

    del_resp = client.delete(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_user_headers
    )
    assert del_resp.status_code == 403, del_resp.text


def test_role_matrix_sop_admin_can_manage(client, sop_admin_headers):
    post_resp = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_admin_headers,
    )
    assert post_resp.status_code == 201, post_resp.text
    rg_id = post_resp.json()["id"]

    put_resp = client.put(
        f"/sop_tracker/reading_groups/{rg_id}",
        json={"name": f"Renamed {uuid.uuid4().hex[:6]}"},
        headers=sop_admin_headers,
    )
    assert put_resp.status_code == 200, put_resp.text

    del_resp = client.delete(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_admin_headers
    )
    assert del_resp.status_code == 204, del_resp.text


def test_role_matrix_reading_groups_need_manage_readings(
    client, sop_admin_headers, sop_user_headers, sop_reading_admin_headers
):
    """Reading groups are an administration surface, not an everyday one.

    A plain Document User is refused outright — there is no read-only tier for
    them any more. The Reading Admin ADD-ON is what opens it, which also proves
    verbs union across a caller's groups: this user's `read`/`submit` come from
    Document User and `manage_readings` from Reading Admin.
    """
    created = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    rg_id = created.json()["id"]

    # Document User: no manage_readings, so not even a read.
    get_resp = client.get(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_user_headers
    )
    assert get_resp.status_code == 403, get_resp.text

    post_resp = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_user_headers,
    )
    assert post_resp.status_code == 403, post_resp.text

    # Document User + Reading Admin add-on: full reading-group administration.
    addon_get = client.get(
        f"/sop_tracker/reading_groups/{rg_id}", headers=sop_reading_admin_headers
    )
    assert addon_get.status_code == 200, addon_get.text

    addon_post = client.post(
        "/sop_tracker/reading_groups/",
        json=_new_payload(),
        headers=sop_reading_admin_headers,
    )
    assert addon_post.status_code == 201, addon_post.text
