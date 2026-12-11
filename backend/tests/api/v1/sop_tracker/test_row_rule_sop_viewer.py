import uuid

from api.v1.users.models import User
from core.security import generate_otp


def _create_type_via_api(client, headers, *, is_internal: bool):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={
            "name": f"ViewerType {suffix}",
            "code_prefix": f"VT-{suffix}",
            "is_internal": is_internal,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc_via_api(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"ViewerDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _add_external_user(client, super_user_headers, document_id, user_id):
    r = client.post(
        f"/sop_tracker/documents/{document_id}/external_users",
        json={"user_ids": [str(user_id)]},
        headers=super_user_headers,
    )
    assert r.status_code == 200, r.text


def _current_user_id(client, headers) -> uuid.UUID:
    r = client.get("/users/me", headers=headers)
    assert r.status_code == 200, r.text
    return uuid.UUID(r.json()["id"])


def test_viewer_sees_invited_external_type_documents(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    viewer_id = _current_user_id(client, sop_viewer_headers)
    _add_external_user(client, sop_super_user_headers, doc["id"], viewer_id)

    r = client.get("/sop_tracker/documents/", headers=sop_viewer_headers)
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert doc["id"] in ids


def test_viewer_cannot_see_uninvited_document_in_list(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    r = client.get("/sop_tracker/documents/", headers=sop_viewer_headers)
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert doc["id"] not in ids


def test_viewer_cannot_see_internal_type_document_even_if_invited(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    viewer_id = _current_user_id(client, sop_viewer_headers)
    _add_external_user(client, sop_super_user_headers, doc["id"], viewer_id)

    r = client.get("/sop_tracker/documents/", headers=sop_viewer_headers)
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert doc["id"] not in ids


def test_viewer_get_uninvited_document_returns_404(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers)
    assert r.status_code == 404, r.text


def test_viewer_get_invited_internal_doc_returns_404(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=True)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    viewer_id = _current_user_id(client, sop_viewer_headers)
    _add_external_user(client, sop_super_user_headers, doc["id"], viewer_id)

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers)
    assert r.status_code == 404, r.text


def test_viewer_get_invited_external_doc_returns_200(
    client, sop_super_user_headers, sop_viewer_headers
):
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    viewer_id = _current_user_id(client, sop_viewer_headers)
    _add_external_user(client, sop_super_user_headers, doc["id"], viewer_id)

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_viewer_headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == doc["id"]


def test_admin_sees_all_documents_regardless_of_invitation(client, sop_admin_headers):
    internal_type = _create_type_via_api(client, sop_admin_headers, is_internal=True)
    external_type = _create_type_via_api(client, sop_admin_headers, is_internal=False)
    internal_doc = _create_doc_via_api(client, sop_admin_headers, internal_type["id"])
    external_doc = _create_doc_via_api(client, sop_admin_headers, external_type["id"])

    r = client.get(
        f"/sop_tracker/documents/?type_id={internal_type['id']}",
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    assert internal_doc["id"] in {item["id"] for item in r.json()["items"]}

    r = client.get(
        f"/sop_tracker/documents/?type_id={external_type['id']}",
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    assert external_doc["id"] in {item["id"] for item in r.json()["items"]}


def test_super_user_sees_internal_docs_without_invitation(
    client, sop_super_user_headers
):
    internal_type = _create_type_via_api(
        client, sop_super_user_headers, is_internal=True
    )
    external_type = _create_type_via_api(
        client, sop_super_user_headers, is_internal=False
    )
    internal_doc = _create_doc_via_api(
        client, sop_super_user_headers, internal_type["id"]
    )
    external_doc = _create_doc_via_api(
        client, sop_super_user_headers, external_type["id"]
    )

    r = client.get(
        f"/sop_tracker/documents/?type_id={internal_type['id']}",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text
    assert internal_doc["id"] in {item["id"] for item in r.json()["items"]}

    r = client.get(
        f"/sop_tracker/documents/?type_id={external_type['id']}",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text
    assert external_doc["id"] in {item["id"] for item in r.json()["items"]}


def test_user_with_both_viewer_and_user_role_bypasses_rule(
    client, db, seeded_company, sop_super_user_headers
):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    # Build a fresh user with BOTH sop_viewer AND sop_user groups.
    suffix = uuid.uuid4().hex[:8]
    email = f"sop_viewer_plus_{suffix}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id

    for role in ("Document Reader External", "Document User"):
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "sop_tracker",
                SecurityGroup.name == role,
            )
            .first()
        )
        assert group is not None
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )
    db.commit()

    token_resp = client.post(
        "/auth/token",
        data={"username": email, "password": password},
    )
    assert token_resp.status_code == 200, token_resp.text
    headers = {"Authorization": f"Bearer {token_resp.json()['access_token']}"}

    # Internal-type doc, NOT invited — viewer-only rule would 404. Since this
    # user has sop_user as well, the rule should NOT apply.
    internal_type = _create_type_via_api(
        client, sop_super_user_headers, is_internal=True
    )
    internal_doc = _create_doc_via_api(
        client, sop_super_user_headers, internal_type["id"]
    )

    r = client.get(f"/sop_tracker/documents/{internal_doc['id']}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == internal_doc["id"]
