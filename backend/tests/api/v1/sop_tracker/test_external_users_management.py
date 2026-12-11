import uuid

from api.v1.sop_tracker.models import Document
from api.v1.users.models import User
from core.security import generate_otp
from tests.conftest import doc_type_sequence_id


def _create_type_via_api(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"ExtType {suffix}", "code_prefix": f"ET-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc_via_api(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"ExtDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _make_tenant_user(client, db, seeded_company):
    """Register + verify a new user in seeded_company. Returns the User row."""
    suffix = uuid.uuid4().hex[:8]
    email = f"ext_{suffix}@test.com"
    client.post(
        "/auth/register",
        json={"email": email, "password": "TestPassword123!"},
    )
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post(
        "/auth/verify-email",
        json={"email": email, "otp": otp},
    )
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()
    db.refresh(user)
    return user


def _build_foreign_tenant_user(db):
    """Build a separate Company + verified User in it. Returns the User row."""
    from api.v1.company.models import Company
    from core.security import hash_password

    other_company = Company(
        id=uuid.uuid4(), company_name=f"ExtForeign {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()

    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"extf_{suffix}@test.com",
        password=hash_password("TestPassword123!"),
        company_id=other_company.id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_set_external_users_replace_semantics(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    u1 = _make_tenant_user(client, db, seeded_company)
    u2 = _make_tenant_user(client, db, seeded_company)
    u3 = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u1.id), str(u2.id), str(u3.id)]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body) == 3
    assert {item["id"] for item in body} == {str(u1.id), str(u2.id), str(u3.id)}

    r2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u1.id), str(u2.id)]},
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert len(body2) == 2
    assert {item["id"] for item in body2} == {str(u1.id), str(u2.id)}


def test_set_external_users_empty_list_clears_all(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    u1 = _make_tenant_user(client, db, seeded_company)
    u2 = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u1.id), str(u2.id)]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text

    r2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": []},
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json() == []


def test_set_external_users_cross_tenant_422(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    u_local = _make_tenant_user(client, db, seeded_company)
    u_foreign = _build_foreign_tenant_user(db)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u_local.id), str(u_foreign.id)]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 422, r.text
    assert "do not belong to this tenant" in r.text

    # Atomic: no mutation should have occurred.
    db.expire_all()
    d = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()
    assert list(d.external_users) == []


def test_set_external_users_with_unknown_user_id_422(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(uuid.uuid4())]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 422, r.text


def test_set_external_users_cross_tenant_document_404(
    client, db, seeded_company, sop_super_user_headers
):
    """Build a foreign tenant + doc. seeded_company's super user gets 404."""
    from api.v1.company.models import Company
    from api.v1.sop_tracker.models import DocumentType

    other_company = Company(
        id=uuid.uuid4(), company_name=f"ExtForeignDoc {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()

    # Need some owner_id for the foreign Document. Re-use any seeded user via a
    # quick raw insert.
    from core.security import hash_password

    fowner = User(
        id=uuid.uuid4(),
        email=f"fowner_{uuid.uuid4().hex[:8]}@test.com",
        password=hash_password("TestPassword123!"),
        company_id=other_company.id,
    )
    db.add(fowner)
    db.commit()

    ftype = DocumentType(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name=f"FT {uuid.uuid4().hex[:6]}",
        code_prefix=f"FT-{uuid.uuid4().hex[:4]}",
        sequence_id=doc_type_sequence_id(
            db, other_company.id, f"FT-{uuid.uuid4().hex[:4]}"
        ),
    )
    db.add(ftype)
    db.commit()
    fdoc = Document(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name="Foreign Doc",
        type_id=ftype.id,
        owner_id=fowner.id,
        type_count=1,
    )
    db.add(fdoc)
    db.commit()

    u_local = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        f"/sop_tracker/documents/{fdoc.id}/external_users",
        json={"user_ids": [str(u_local.id)]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 404, r.text


def test_set_external_users_open_to_document_admin(
    client, db, seeded_company, sop_super_user_headers, sop_admin_headers
):
    # External-users management is gated by ``require_documents_update`` —
    # both Document Admin (sop_admin) and platform admins qualify. The old
    # super-user-only ``delete`` verb gate retired with the sub-app split.
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])
    u = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u.id)]},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    r2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u.id)]},
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 200, r2.text


def test_delete_external_user_happy_path(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])
    u1 = _make_tenant_user(client, db, seeded_company)
    u2 = _make_tenant_user(client, db, seeded_company)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u1.id), str(u2.id)]},
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text

    r2 = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{u1.id}",
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 204, r2.text

    db.expire_all()
    d = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()
    remaining = {u.id for u in d.external_users}
    assert remaining == {u2.id}


def test_delete_external_user_not_linked_404(
    client, db, seeded_company, sop_super_user_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])
    u = _make_tenant_user(client, db, seeded_company)

    r = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{u.id}",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 404, r.text


def test_delete_external_user_cross_tenant_document_404(
    client, db, seeded_company, sop_super_user_headers
):
    from api.v1.company.models import Company
    from api.v1.sop_tracker.models import DocumentType
    from core.security import hash_password

    other_company = Company(
        id=uuid.uuid4(), company_name=f"ExtDelForeign {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()

    fowner = User(
        id=uuid.uuid4(),
        email=f"fdowner_{uuid.uuid4().hex[:8]}@test.com",
        password=hash_password("TestPassword123!"),
        company_id=other_company.id,
    )
    db.add(fowner)
    db.commit()

    ftype = DocumentType(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name=f"FT {uuid.uuid4().hex[:6]}",
        code_prefix=f"FT-{uuid.uuid4().hex[:4]}",
        sequence_id=doc_type_sequence_id(
            db, other_company.id, f"FT-{uuid.uuid4().hex[:4]}"
        ),
    )
    db.add(ftype)
    db.commit()
    fdoc = Document(
        id=uuid.uuid4(),
        company_id=other_company.id,
        name="Foreign Doc",
        type_id=ftype.id,
        owner_id=fowner.id,
        type_count=1,
    )
    db.add(fdoc)
    db.commit()

    r = client.delete(
        f"/sop_tracker/documents/{fdoc.id}/external_users/{uuid.uuid4()}",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 404, r.text


def test_delete_external_user_open_to_document_admin(
    client, db, seeded_company, sop_super_user_headers, sop_admin_headers
):
    # Same gate as the set endpoint: ``require_documents_update``. Both
    # Document Admin and platform admins can unlink an external user.
    type_ = _create_type_via_api(client, sop_super_user_headers)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])
    u = _make_tenant_user(client, db, seeded_company)

    client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u.id)]},
        headers=sop_super_user_headers,
    )

    r = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{u.id}",
        headers=sop_admin_headers,
    )
    assert r.status_code == 204, r.text

    # Re-link, then verify the platform admin can also unlink.
    client.post(
        f"/sop_tracker/documents/{doc['id']}/external_users",
        json={"user_ids": [str(u.id)]},
        headers=sop_super_user_headers,
    )
    r2 = client.delete(
        f"/sop_tracker/documents/{doc['id']}/external_users/{u.id}",
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 204, r2.text
