import uuid


def _new_payload(prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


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


def test_create_document_type_happy_path(client, sop_admin_headers):
    payload = _new_payload()
    response = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == payload["name"]
    assert body["code_prefix"] == payload["code_prefix"]
    assert body["excluded_index"] is False
    assert body["is_internal"] is False
    assert body["last_type_count"] == 0
    assert "id" in body


def test_create_duplicate_code_prefix_409(client, sop_admin_headers):
    payload = _new_payload()
    first = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert first.status_code == 201, first.text

    dup = {
        "name": f"Different Name {uuid.uuid4().hex[:6]}",
        "code_prefix": payload["code_prefix"],
    }
    response = client.post(
        "/sop_tracker/document_types/", json=dup, headers=sop_admin_headers
    )
    assert response.status_code == 409, response.text
    assert payload["code_prefix"] in response.json()["message"]


def test_create_duplicate_name_409(client, sop_admin_headers):
    payload = _new_payload()
    first = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert first.status_code == 201, first.text

    dup = {"name": payload["name"], "code_prefix": f"OTHER-{uuid.uuid4().hex[:6]}"}
    response = client.post(
        "/sop_tracker/document_types/", json=dup, headers=sop_admin_headers
    )
    assert response.status_code == 409, response.text


def test_list_returns_only_caller_tenant(client, db, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    a_type_id = created.json()["id"]

    _other_company, other_headers = _build_other_tenant_admin(client, db)

    response = client.get("/sop_tracker/document_types/", headers=other_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "items" in body
    ids = {item["id"] for item in body["items"]}
    assert a_type_id not in ids


def test_update_happy_path(client, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]

    new_name = f"Renamed {uuid.uuid4().hex[:6]}"
    response = client.put(
        f"/sop_tracker/document_types/{type_id}",
        json={"name": new_name},
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == new_name
    # Unchanged fields preserved
    assert body["code_prefix"] == payload["code_prefix"]
    assert body["excluded_index"] is False
    assert body["is_internal"] is False


def test_get_cross_tenant_404(client, db, sop_admin_headers):
    payload = _new_payload()
    created = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_admin_headers
    )
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]

    _other_company, other_headers = _build_other_tenant_admin(client, db)

    response = client.get(
        f"/sop_tracker/document_types/{type_id}", headers=other_headers
    )
    assert response.status_code == 404, response.text


def test_delete_admin_succeeds(client, db, sop_super_user_headers):
    from api.v1.sop_tracker.models import DocumentType

    payload = _new_payload()
    created = client.post(
        "/sop_tracker/document_types/", json=payload, headers=sop_super_user_headers
    )
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]

    response = client.delete(
        f"/sop_tracker/document_types/{type_id}", headers=sop_super_user_headers
    )
    assert response.status_code == 204, response.text

    db.expire_all()
    assert (
        db.query(DocumentType).filter(DocumentType.id == uuid.UUID(type_id)).first()
        is None
    )


def test_delete_document_type_blocked_when_documents_reference_it(
    client, sop_admin_headers, sop_super_user_headers
):
    """Cannot delete a type while documents reference it — returns 409 with a clean message."""
    type_row = client.post(
        "/sop_tracker/document_types/",
        json=_new_payload(),
        headers=sop_admin_headers,
    ).json()

    doc = client.post(
        "/sop_tracker/documents/",
        json={
            "name": f"Refs Doc {uuid.uuid4().hex[:6]}",
            "type_id": type_row["id"],
        },
        headers=sop_admin_headers,
    )
    assert doc.status_code == 201, doc.text

    resp = client.delete(
        f"/sop_tracker/document_types/{type_row['id']}", headers=sop_super_user_headers
    )
    assert resp.status_code == 409, resp.text
    msg = resp.json()["message"]
    assert "document(s) reference it" in msg
