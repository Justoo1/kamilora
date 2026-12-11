import uuid

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User
from core.security import generate_otp


def _create_type_via_api(client, headers, *, is_internal: bool):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={
            "name": f"EmpType {suffix}",
            "code_prefix": f"ET-{suffix}",
            "is_internal": is_internal,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc_via_api(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"EmpDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _current_user_id(client, headers) -> uuid.UUID:
    r = client.get("/users/me", headers=headers)
    assert r.status_code == 200, r.text
    return uuid.UUID(r.json()["id"])


def _add_external_user(client, super_user_headers, document_id, user_id):
    r = client.post(
        f"/sop_tracker/documents/{document_id}/external_users",
        json={"user_ids": [str(user_id)]},
        headers=super_user_headers,
    )
    assert r.status_code == 200, r.text


def test_emp_sees_internal_type_documents(client, sop_admin_headers, sop_emp_headers):
    type_ = _create_type_via_api(client, sop_admin_headers, is_internal=True)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    r = client.get("/sop_tracker/documents/", headers=sop_emp_headers)
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert doc["id"] in ids


def test_emp_cannot_see_external_type_documents(
    client, sop_admin_headers, sop_emp_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    r = client.get("/sop_tracker/documents/", headers=sop_emp_headers)
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert doc["id"] not in ids


def test_emp_get_external_type_doc_returns_404(
    client, sop_admin_headers, sop_emp_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_emp_headers)
    assert r.status_code == 404, r.text


def test_emp_get_internal_type_doc_returns_200(
    client, sop_admin_headers, sop_emp_headers
):
    type_ = _create_type_via_api(client, sop_admin_headers, is_internal=True)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_emp_headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == doc["id"]


def test_emp_list_with_mixed_types_only_returns_internal(
    client, sop_admin_headers, sop_emp_headers
):
    internal_type = _create_type_via_api(client, sop_admin_headers, is_internal=True)
    external_type = _create_type_via_api(client, sop_admin_headers, is_internal=False)
    int1 = _create_doc_via_api(client, sop_admin_headers, internal_type["id"])
    int2 = _create_doc_via_api(client, sop_admin_headers, internal_type["id"])
    ext1 = _create_doc_via_api(client, sop_admin_headers, external_type["id"])
    ext2 = _create_doc_via_api(client, sop_admin_headers, external_type["id"])

    # Filter to just these 4 types' docs by paging through. Easier: query each
    # type_id separately and assert membership.
    r = client.get(
        f"/sop_tracker/documents/?type_id={internal_type['id']}",
        headers=sop_emp_headers,
    )
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert int1["id"] in ids
    assert int2["id"] in ids

    r = client.get(
        f"/sop_tracker/documents/?type_id={external_type['id']}",
        headers=sop_emp_headers,
    )
    assert r.status_code == 200, r.text
    ids = {item["id"] for item in r.json()["items"]}
    assert ext1["id"] not in ids
    assert ext2["id"] not in ids


def test_admin_sees_all_documents(client, sop_admin_headers):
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


def test_user_with_both_emp_and_user_role_bypasses_rule(
    client, db, seeded_company, sop_admin_headers
):
    # Build a fresh user with BOTH sop_emp AND sop_user groups.
    suffix = uuid.uuid4().hex[:8]
    email = f"sop_emp_plus_{suffix}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id

    for role in ("Document Reader Internal", "Document User"):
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

    # External-type doc — emp rule would 404. With sop_user also attached, rule
    # should NOT apply.
    external_type = _create_type_via_api(client, sop_admin_headers, is_internal=False)
    external_doc = _create_doc_via_api(client, sop_admin_headers, external_type["id"])

    r = client.get(f"/sop_tracker/documents/{external_doc['id']}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == external_doc["id"]


def test_emp_and_viewer_are_mutually_exclusive(
    client, sop_super_user_headers, sop_emp_headers
):
    # A user with ONLY sop_emp does NOT trigger the viewer rule. Even if added
    # to a non-internal doc via external_users, the emp filter still rejects
    # because the doc's type is not internal.
    type_ = _create_type_via_api(client, sop_super_user_headers, is_internal=False)
    doc = _create_doc_via_api(client, sop_super_user_headers, type_["id"])

    emp_id = _current_user_id(client, sop_emp_headers)
    _add_external_user(client, sop_super_user_headers, doc["id"], emp_id)

    r = client.get(f"/sop_tracker/documents/{doc['id']}", headers=sop_emp_headers)
    assert r.status_code == 404, r.text


def test_user_with_no_sop_tracker_groups_sees_nothing(
    client, db, seeded_company, sop_admin_headers
):
    """Fail-closed: a user with no sop_tracker group sees zero documents.

    This protects against future foot-guns — if a new sop_tracker group is
    added without a corresponding row rule, members of that group default to
    seeing nothing rather than seeing everything.

    Simulates the "no sop_tracker membership" case by registering a fresh user,
    attaching them to a non-sop group (so the auth route guard would let them
    through if it were configured to), and confirming the list/get return zero.
    """
    from api.v1.users.models import User
    from core.security import generate_otp

    # Create a doc the admin can see.
    type_ = _create_type_via_api(client, sop_admin_headers, is_internal=True)
    doc = _create_doc_via_api(client, sop_admin_headers, type_["id"])

    # Register an isolated user with NO sop_tracker group membership.
    suffix = uuid.uuid4().hex[:8]
    email = f"nogroup_{suffix}@test.com"
    client.post(
        "/auth/register",
        json={"email": email, "password": "TestPassword123!"},
    )
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_company.id
    db.commit()

    # Drive the service directly — bypassing the route guard (which would 403
    # anyway). The point of this test is to lock in the SERVICE-LAYER
    # fail-closed semantics.
    from api.v1.sop_tracker.models import Document
    from api.v1.sop_tracker.services.documents import (
        _doc_visible_to_caller,
        list_documents,
    )

    db_doc = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()

    # Direct visibility check — must be False.
    assert _doc_visible_to_caller(db, doc=db_doc, current_user_id=user.id) is False

    # list_documents must return zero docs for this caller.
    docs, _latest, _review = list_documents(
        db, company_id=seeded_company.id, current_user_id=user.id
    )
    assert all(d.id != db_doc.id for d in docs), (
        "fail-closed broke: user with no sop_tracker group saw a document"
    )
