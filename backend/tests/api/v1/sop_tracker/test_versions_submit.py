import uuid


def _new_type_payload(prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


def _create_type(client, headers) -> dict:
    response = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_doc(client, headers, type_id: str) -> dict:
    name = f"Versioned Doc {uuid.uuid4().hex[:6]}"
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


def _create_version(client, headers, doc_id: str) -> dict:
    response = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_user_pin(client, headers, pin: str = "1234"):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _submit_payload(pin: str = "1234") -> dict:
    return {
        "signature_image": "data:image/png;base64,AAAA",
        "pin": pin,
    }


def test_submit_happy_path(client, db, sop_admin_headers):
    """sop_admin owns a doc + version, sets a PIN, and submits successfully."""
    from api.v1.sop_tracker.models import Signature, SignatureKind
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["state"] == "inqueue"

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    sigs = db.query(Signature).filter(Signature.version_id == version_uuid).all()
    assert len(sigs) == 1
    assert sigs[0].kind == SignatureKind.submitter

    # The submit note lands on the version's chatter thread, authored by the
    # submitter — so the inbox shows WHO submitted. Being the author, the
    # submitter is excluded from their own fan-out (and may be the only
    # approver-capable user in a fresh tenant), so assert on the message
    # itself rather than a recipient count.
    [submit_msg] = chatter_messages(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Version submitted for approval",
    )
    assert submit_msg.author_id == sigs[0].signed_by_user_id
    assert sigs[0].signed_by_user_id not in notified_users(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Version submitted for approval",
    )


def test_submit_pin_not_set_412(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert response.status_code == 412, response.text
    assert response.json()["message"] == "User has no signature PIN set"


def test_submit_wrong_pin_401(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers, "1234")
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload("9999"),
        headers=sop_admin_headers,
    )
    assert response.status_code == 401, response.text
    assert response.json()["message"] == "Invalid signature PIN"


def test_submit_wrong_state_409(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    first = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert first.status_code in (200, 201), first.text

    second = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert second.status_code == 409, second.text
    assert "Cannot submit version in state 'inqueue'" in second.json()["message"]


def test_submit_non_owner_403(client, sop_admin_headers, sop_user_headers):
    """sop_admin owns the version; sop_user (with submit perm + PIN) tries to submit."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    _set_user_pin(client, sop_user_headers)

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text
    assert response.json()["message"] == "Only the version owner may submit it"


def test_submit_role_matrix_sop_viewer_403(
    client, sop_admin_headers, sop_viewer_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=sop_viewer_headers,
    )
    assert response.status_code == 403, response.text


def _make_isolated_tenant_user(client, db, company, role: str) -> dict:
    """Register + verify a user, link to `company`, attach sop_tracker role group."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User
    from core.security import generate_otp

    slug = role.lower().replace(" ", "_")
    email = f"fanout_{slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company.id

    role_groups = {
        "SOP Administrator": [
            ("sop_tracker", "Document Admin"),
        ],
        "SOP Super User": [
            ("sop_tracker", "Document Admin"),
        ],
    }[role]
    for app_name, group_name in role_groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return {
        "user_id": user.id,
        "headers": {"Authorization": f"Bearer {token}"},
        "password": password,
    }


def test_submit_notifies_document_owner(client, db):
    """Owner-based notification: submitting a version notifies the DOCUMENT
    owner — not every approver in the tenant. The owner (admin) creates the
    doc; a different author (superuser) authors + submits a version on it, so
    the owner is the one notified (and the author is self-excluded)."""
    from api.v1.company.models import Company
    from tests.api.v1.sop_tracker.conftest import notified_users

    company = Company(
        id=uuid.uuid4(), company_name=f"OwnerNotify Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)

    # A 3rd version-capable user exists but must NOT be notified (owner-based).
    other = _make_isolated_tenant_user(client, db, company, "SOP Administrator")
    owner = _make_isolated_tenant_user(client, db, company, "SOP Administrator")
    author = _make_isolated_tenant_user(client, db, company, "SOP Super User")

    _set_user_pin(client, author["headers"])
    type_row = _create_type(client, owner["headers"])
    doc = _create_doc(client, owner["headers"], type_row["id"])  # owner owns the doc
    version = _create_version(client, author["headers"], doc["id"])  # author drafts

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(),
        headers=author["headers"],
    )
    assert response.status_code in (200, 201), response.text
    # Not the document's owner: it waits for the owner's author signature.
    assert response.json()["state"] == "awaiting_owner"

    db.expire_all()
    recipients = notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(version["id"]),
        body_contains="Version submitted, awaiting your signature",
    )
    # Only the document owner is notified — not the author, not other admins.
    assert recipients == {owner["user_id"]}
    assert author["user_id"] not in recipients
    assert other["user_id"] not in recipients
