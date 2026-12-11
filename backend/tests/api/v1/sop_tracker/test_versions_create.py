import uuid

import pytest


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


def _create_doc(client, headers, type_id: str, name: str | None = None) -> dict:
    name = name or f"Versioned Doc {uuid.uuid4().hex[:6]}"
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1: do the thing.",
        "definitions": "Acronym definitions go here.",
        "safety": "PPE required.",
        "equipment_and_materials": "Pipette, gloves.",
        "references": "ISO 9001.",
        "attachments_appendices": "See Appendix A.",
        "reason_for_change": "Initial draft.",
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
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, user, {"Authorization": f"Bearer {token}"}


def test_create_version_happy_path(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "draft"
    assert body["rev_number"] == 0
    assert body["revision_count"] == 0

    doc_resp = client.get(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_admin_headers
    )
    assert doc_resp.status_code == 200, doc_resp.text
    assert doc_resp.json()["can_modify"] is False


def test_create_version_blocked_when_can_modify_false(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    first = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert second.status_code == 422, second.text
    assert "in flight" in second.json()["message"]


@pytest.mark.parametrize(
    "section",
    [
        "content",
        "definitions",
        "safety",
        "equipment_and_materials",
        "references",
        "attachments_appendices",
    ],
)
def test_create_version_empty_content_section_422(client, sop_admin_headers, section):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    payload = _valid_content()
    payload[section] = ""

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=payload,
        headers=sop_admin_headers,
    )
    assert response.status_code == 422, response.text


def test_create_version_by_other_user_notifies_doc_owner(
    client, db, sop_admin_headers, sop_user_headers
):
    """sop_user drafts a version on the admin-owned document: the document
    owner is notified, and the note is authored by the drafter (their name —
    not "System" — shows in the owner's inbox)."""
    from api.v1.sop_tracker.models import Document, SopVersion
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_user_headers,
    )
    assert response.status_code == 201, response.text
    version_id = uuid.UUID(response.json()["id"])

    db.expire_all()
    doc_row = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()
    version_row = db.query(SopVersion).filter(SopVersion.id == version_id).one()

    assert doc_row.owner_id in notified_users(
        db, res_model="sop_versions", res_id=version_id
    )
    [msg] = chatter_messages(
        db,
        res_model="sop_versions",
        res_id=version_id,
        body_contains="New version drafted",
    )
    assert msg.author_id == version_row.owner_id  # the drafter


def test_create_version_by_owner_not_self_notified(client, db, sop_admin_headers):
    """The drafter IS the document owner: the note still lands on the thread,
    but chatter's author exclusion suppresses the redundant self-notification
    (you are not told about your own draft — Odoo parity)."""
    from api.v1.sop_tracker.models import Document
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    version_id = uuid.UUID(response.json()["id"])

    db.expire_all()
    doc_row = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()

    assert chatter_messages(
        db,
        res_model="sop_versions",
        res_id=version_id,
        body_contains="New version drafted",
    )
    assert doc_row.owner_id not in notified_users(
        db, res_model="sop_versions", res_id=version_id
    )


def test_create_version_cross_tenant_document_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=other_headers,
    )
    assert response.status_code == 404, response.text


def test_create_version_role_matrix_sop_user_201(
    client, sop_admin_headers, sop_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_user_headers,
    )
    assert response.status_code == 201, response.text


def test_create_version_on_an_invisible_document_404(
    client, sop_admin_headers, sop_emp_headers
):
    """An internal reader holds `submit`, so the route guard lets them in —
    the ROW rule is what stops them. This document is not internal-facing, so
    it does not exist as far as they are concerned.

    create_version used to be tenant-scoped only: an id was enough to revise
    anything in the tenant.
    """
    type_row = _create_type(client, sop_admin_headers)
    assert type_row["is_internal"] is False
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_emp_headers,
    )
    assert response.status_code == 404, response.text


def test_create_version_refused_to_an_external_reader_403(
    client, sop_admin_headers, sop_viewer_headers
):
    """The external reader is read-only (2026-11-24): no `submit`, so the route
    guard refuses before any row is looked at."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_viewer_headers,
    )
    assert response.status_code == 403, response.text


def test_create_version_archived_document_422(
    client, sop_admin_headers, sop_super_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    delete_resp = client.delete(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_super_user_headers
    )
    assert delete_resp.status_code == 204, delete_resp.text

    response = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "archived" in response.json()["message"]
