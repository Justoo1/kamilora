import uuid
from datetime import UTC, datetime, timedelta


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


def _set_user_pin(
    client, headers, pin: str = "1234", current_password: str = "TestPassword123!"
):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": current_password, "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _submit_payload(pin: str = "1234") -> dict:
    return {
        "signature_image": "data:image/png;base64,AAAA",
        "pin": pin,
    }


def _create_and_submit_version(
    client,
    headers,
    document_id: str,
    pin: str = "1234",
    content_overrides: dict | None = None,
) -> dict:
    content = _valid_content()
    if content_overrides is not None:
        content.update(content_overrides)
    create_resp = client.post(
        f"/sop_tracker/documents/{document_id}/versions/",
        json=content,
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    submit_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(pin),
        headers=headers,
    )
    assert submit_resp.status_code in (200, 201), submit_resp.text
    return submit_resp.json()


def _me_id(client, headers) -> str:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_approve_happy_path(client, db, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    approver_id = _me_id(client, sop_super_user_headers)

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "approved"
    assert body["datetime_approved"] is not None
    assert body["date_effective"] is not None
    eff = datetime.fromisoformat(body["date_effective"].replace("Z", "+00:00"))
    expected = datetime.now(UTC) + timedelta(days=14)
    assert abs((eff - expected).total_seconds()) < 5
    assert body["revision_count"] == 1
    assert body["rev_number"] == 1
    assert body["duration"] == "new"
    assert body["approver_id"] == approver_id

    doc_resp = client.get(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_admin_headers
    )
    assert doc_resp.status_code == 200, doc_resp.text
    assert doc_resp.json()["can_modify"] is True


def test_approve_blocked_without_submitter_signature(
    client, db, sop_admin_headers, sop_super_user_headers
):
    from api.v1.sop_tracker.models import SopVersion, SopVersionState

    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    db_version = db.query(SopVersion).filter(SopVersion.id == version["id"]).one()
    db_version.state = SopVersionState.inqueue
    db.commit()

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 422, response.text
    assert (
        response.json()["message"]
        == "Cannot approve a version that has not been signed by its submitter"
    )


def test_owner_without_the_approve_right_cannot_approve(client, sop_admin_headers):
    """Owning the document is not enough to approve it: the owner signs as
    author, and approval belongs to the approve right."""
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert response.status_code == 403, response.text
    assert response.json()["message"] == "Only a SOP Approver may approve this version"


def test_owner_can_approve_own_version(client, sop_admin_approver_headers):
    """A document owner who also holds the approve right may approve a
    version they signed as author. The owner creates the doc, authors and
    submits, then approves their own."""
    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_approver_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_admin_approver_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "approved"


def test_approve_by_non_owner_403(client, sop_admin_headers, sop_user_headers):
    """A module participant who does NOT hold the SOP Approver add-on is
    rejected (403). sop_admin owns the doc; sop_user is a plain Document User.

    See test_sop_addon_roles.py for the approver who IS allowed through."""
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text
    # The message names the add-on so the refusal says what would grant it.
    assert response.json()["message"] == "Only a SOP Approver may approve this version"


def test_approve_pin_failure_401(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers, "1234")
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload("9999"),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 401, response.text
    assert response.json()["message"] == "Invalid signature PIN"


def test_approve_wrong_state_409(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'draft'" in response.json()["message"]


def test_approve_increments_rev_number_across_two_versions(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    v1 = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    r1 = client.post(
        f"/sop_tracker/versions/{v1['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["rev_number"] == 1

    v2 = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    r2 = client.post(
        f"/sop_tracker/versions/{v2['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["rev_number"] == 2


def test_first_approval_writes_original_to_reason_for_change(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(
        client,
        sop_admin_headers,
        doc["id"],
        content_overrides={"reason_for_change": None},
    )

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["reason_for_change"] == "Original"


def test_approve_does_not_overwrite_existing_reason_for_change(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(
        client,
        sop_admin_headers,
        doc["id"],
        content_overrides={"reason_for_change": "Fixing the type-O"},
    )

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["reason_for_change"] == "Fixing the type-O"


def test_approve_marks_previous_version_old(
    client, db, sop_admin_headers, sop_super_user_headers
):
    from api.v1.sop_tracker.models import SopVersion

    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    v1 = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    r1 = client.post(
        f"/sop_tracker/versions/{v1['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["duration"] == "new"

    v2 = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    r2 = client.post(
        f"/sop_tracker/versions/{v2['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert r2.status_code == 200, r2.text

    db.expire_all()
    db_v1 = db.query(SopVersion).filter(SopVersion.id == v1["id"]).one()
    db_v2 = db.query(SopVersion).filter(SopVersion.id == v2["id"]).one()
    assert db_v2.duration.value == "new"
    assert db_v1.duration.value == "old"


def test_approve_role_sop_user_403(client, sop_admin_headers, sop_user_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text


def test_approve_notifies_owner(client, db, sop_admin_headers, sop_super_user_headers):
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    owner_id = _me_id(client, sop_admin_headers)
    approver_id = _me_id(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    assert uuid.UUID(owner_id) in notified_users(
        db, res_model="sop_versions", res_id=version_uuid
    )
    # The approval note is authored by the approver, so the owner's inbox
    # shows WHO approved it (not "System").
    [approve_msg] = chatter_messages(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Your version was approved",
    )
    assert approve_msg.author_id == uuid.UUID(approver_id)
