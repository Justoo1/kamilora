import uuid


def _new_type_payload(prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


def _create_type(client, headers, prefix: str = "DT") -> dict:
    payload = _new_type_payload(prefix)
    response = client.post(
        "/sop_tracker/document_types/", json=payload, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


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
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, user, {"Authorization": f"Bearer {token}"}


def test_create_document_increments_type_count(client, db, sop_admin_headers):
    from api.v1.sop_tracker.models import DocumentType

    type_row = _create_type(client, sop_admin_headers)
    type_id = type_row["id"]

    counts = []
    for i in range(3):
        response = client.post(
            "/sop_tracker/documents/",
            json={"name": f"Doc {i}", "type_id": type_id},
            headers=sop_admin_headers,
        )
        assert response.status_code == 201, response.text
        counts.append(response.json()["type_count"])

    assert counts == [1, 2, 3]

    db.expire_all()
    persisted = (
        db.query(DocumentType).filter(DocumentType.id == uuid.UUID(type_id)).first()
    )
    assert persisted is not None
    assert persisted.last_type_count == 3


def test_create_document_returns_computed_code(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    prefix = type_row["code_prefix"]

    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "First Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["code"] == f"{prefix}:001:00"


def test_create_document_cross_tenant_type_422(client, db, sop_admin_headers):
    # Tenant A creates the type
    type_row = _create_type(client, sop_admin_headers)
    type_id = type_row["id"]

    # Tenant B sop_admin tries to use it
    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)

    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "Foreign Doc", "type_id": type_id},
        headers=other_headers,
    )
    assert response.status_code == 422, response.text
    assert "not found in this tenant" in response.json()["message"]


def test_create_document_invalid_owner_422(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)

    # Build a foreign tenant + user to act as a cross-tenant owner
    _other_company, other_user, _other_headers = _build_other_tenant_admin(client, db)

    response = client.post(
        "/sop_tracker/documents/",
        json={
            "name": "Bad Owner Doc",
            "type_id": type_row["id"],
            "owner_id": str(other_user.id),
        },
        headers=sop_admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "Owner user not found in this tenant" in response.json()["message"]


def test_create_document_defaults_owner_to_caller(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)

    me = client.get("/users/me", headers=sop_admin_headers)
    assert me.status_code == 200, me.text
    caller_id = me.json()["id"]

    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "Owned Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["owner_id"] == caller_id


def test_get_document_cross_tenant_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": "Tenant A Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)

    response = client.get(
        f"/sop_tracker/documents/{document_id}", headers=other_headers
    )
    assert response.status_code == 404, response.text


def test_update_document_partial(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": "Original Name", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    document_id = body["id"]
    original_owner = body["owner_id"]
    original_type_count = body["type_count"]
    original_can_modify = body["can_modify"]

    # Pre-capitalise the suffix so the title-case normaliser (SOP-103) is a no-op
    # on this rename and the equality assertion below stays meaningful.
    new_name = f"Renamed {uuid.uuid4().hex[:6].capitalize()}"
    response = client.put(
        f"/sop_tracker/documents/{document_id}",
        json={"name": new_name},
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == new_name
    assert updated["owner_id"] == original_owner
    assert updated["type_count"] == original_type_count
    assert updated["can_modify"] == original_can_modify
    assert updated["type_id"] == type_row["id"]


def test_update_owner_to_cross_tenant_user_422(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": "Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    _other_company, other_user, _other_headers = _build_other_tenant_admin(client, db)

    response = client.put(
        f"/sop_tracker/documents/{document_id}",
        json={"owner_id": str(other_user.id)},
        headers=sop_admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "Owner user not found in this tenant" in response.json()["message"]


def test_list_documents_returns_only_active_by_default(client, db, sop_admin_headers):
    from api.v1.sop_tracker.models import Document

    type_row = _create_type(client, sop_admin_headers)

    active_resp = client.post(
        "/sop_tracker/documents/",
        json={"name": "Active Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert active_resp.status_code == 201, active_resp.text
    active_id = active_resp.json()["id"]

    inactive_resp = client.post(
        "/sop_tracker/documents/",
        json={"name": "Inactive Doc", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert inactive_resp.status_code == 201, inactive_resp.text
    inactive_id = inactive_resp.json()["id"]

    # No DELETE endpoint yet — soft-delete via ORM
    doc = db.query(Document).filter(Document.id == uuid.UUID(inactive_id)).first()
    assert doc is not None
    doc.active = False
    db.commit()

    response = client.get("/sop_tracker/documents/", headers=sop_admin_headers)
    assert response.status_code == 200, response.text
    ids = {item["id"] for item in response.json()["items"]}
    assert active_id in ids
    assert inactive_id not in ids


def test_document_create_normalises_name(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)

    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "some lowercase title", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["name"] == "Some Lowercase Title"


def _create_doc(client, headers, type_id: str, name: str = "Versioned Doc") -> dict:
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_document_response_includes_latest_approved_version_id(
    client, db, sop_admin_headers
):
    from api.v1.sop_tracker.models import Document, SopVersion, SopVersionState

    type_row = _create_type(client, sop_admin_headers)
    doc_body = _create_doc(
        client, sop_admin_headers, type_row["id"], name=f"Doc {uuid.uuid4().hex[:6]}"
    )
    doc = db.query(Document).filter(Document.id == uuid.UUID(doc_body["id"])).one()

    version = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.approved,
        rev_number=3,
    )
    db.add(version)
    db.commit()
    db.refresh(version)

    response = client.get(f"/sop_tracker/documents/{doc.id}", headers=sop_admin_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["most_current_version_id"] == str(version.id)
    assert body["code"].endswith(":03")


def test_document_code_reflects_latest_approved_rev_number(
    client, db, sop_admin_headers
):
    from api.v1.sop_tracker.models import Document, SopVersion, SopVersionState

    type_row = _create_type(client, sop_admin_headers)
    doc_body = _create_doc(
        client, sop_admin_headers, type_row["id"], name=f"Doc {uuid.uuid4().hex[:6]}"
    )
    doc = db.query(Document).filter(Document.id == uuid.UUID(doc_body["id"])).one()

    older = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.approved,
        rev_number=1,
    )
    newer = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.approved,
        rev_number=5,
    )
    db.add_all([older, newer])
    db.commit()

    response = client.get(f"/sop_tracker/documents/{doc.id}", headers=sop_admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["code"].endswith(":05")

    draft = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.draft,
        rev_number=10,
    )
    db.add(draft)
    db.commit()

    response2 = client.get(
        f"/sop_tracker/documents/{doc.id}", headers=sop_admin_headers
    )
    assert response2.status_code == 200, response2.text
    assert response2.json()["code"].endswith(":05")
