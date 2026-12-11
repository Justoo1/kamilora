"""Lock / unlock and DMR owner reassignment on SOP versions.

Both flows are governed the same way approve/reject are — by the document
owner rather than a permission verb — because both undo or hand off a decision
that owner is accountable for.
"""

import uuid

from .conftest import notified_users


def _new_type_payload(prefix: str = "LK") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {"name": f"Lock Type {suffix}", "code_prefix": f"{prefix}-{suffix}"}


def _create_type(client, headers) -> dict:
    resp = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_doc(client, headers, type_id: str) -> dict:
    resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Lock Doc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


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


def _set_user_pin(client, headers, pin: str = "1234"):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _me_id(client, headers) -> str:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def _create_draft(client, headers, document_id: str) -> dict:
    resp = client.post(
        f"/sop_tracker/documents/{document_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_approved(client, admin_headers, super_headers, type_id: str) -> dict:
    """Draft -> submit -> approve. Document owner is the admin_headers user."""
    doc = _create_doc(client, admin_headers, type_id)
    version = _create_draft(client, admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text
    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,BBBB", "pin": "1234"},
        headers=super_headers,
    )
    assert approve.status_code == 200, approve.text
    return approve.json()


# ── Lock / unlock ───────────────────────────────────────────────────────────


def test_draft_is_unlocked_and_approval_locks_it(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    draft = _create_draft(client, sop_admin_headers, doc["id"])
    assert draft["locked"] is False

    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )
    assert approved["locked"] is True
    assert approved["can_edit"] is False


def test_unlock_then_lock_round_trip(
    client, db, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    unlocked = client.post(
        f"/sop_tracker/versions/{approved['id']}/unlock", headers=sop_admin_headers
    )
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json()["locked"] is False
    assert unlocked.json()["can_edit"] is True

    relocked = client.post(
        f"/sop_tracker/versions/{approved['id']}/lock", headers=sop_admin_headers
    )
    assert relocked.status_code == 200, relocked.text
    assert relocked.json()["locked"] is True
    assert relocked.json()["can_edit"] is False


def test_unlock_is_recorded_on_the_audit_trail(
    client, db, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/unlock",
        headers=sop_super_user_headers,
    )
    assert resp.status_code == 200, resp.text

    recipients = notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(approved["id"]),
        body_contains="unlocked",
    )
    assert recipients, "expected the version owner to be notified of the unlock"


def test_unlock_already_unlocked_409(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/unlock", headers=sop_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "already unlocked" in resp.json()["message"]


def test_lock_already_locked_409(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/lock", headers=sop_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "already locked" in resp.json()["message"]


def test_lock_refused_while_in_edit_mode(client, sop_admin_headers):
    # Reached from a draft: an approved revision is no longer edit-enterable, so
    # it can never be in edit mode to begin with (NAP-147).
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_draft(client, sop_admin_headers, doc["id"])
    assert (
        client.post(
            f"/sop_tracker/versions/{version['id']}/enter_edit",
            headers=sop_admin_headers,
        ).status_code
        == 200
    )

    resp = client.post(
        f"/sop_tracker/versions/{version['id']}/lock", headers=sop_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "edit mode" in resp.json()["message"]


def test_unlock_by_non_owner_403(
    client, sop_admin_headers, sop_super_user_headers, sop_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/unlock", headers=sop_user_headers
    )
    assert resp.status_code == 403, resp.text
    assert "unlock this version" in resp.json()["message"]


def test_unlock_unknown_version_404(client, sop_admin_headers):
    resp = client.post(
        f"/sop_tracker/versions/{uuid.uuid4()}/unlock", headers=sop_admin_headers
    )
    assert resp.status_code == 404, resp.text


# ── DMR owner reassignment ──────────────────────────────────────────────────


def test_reassign_owner_hands_the_request_to_someone_else(
    client, db, sop_admin_headers, sop_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])
    new_owner_id = _me_id(client, sop_user_headers)

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/owner",
        json={"owner_id": new_owner_id},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["owner_id"] == new_owner_id

    recipients = notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(draft["id"]),
        body_contains="transferred to you",
    )
    assert uuid.UUID(new_owner_id) in recipients


def test_reassigned_owner_can_submit(client, sop_admin_headers, sop_user_headers):
    _set_user_pin(client, sop_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])
    new_owner_id = _me_id(client, sop_user_headers)

    # Before the handover the new owner cannot move the request along.
    blocked = client.post(
        f"/sop_tracker/versions/{draft['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=sop_user_headers,
    )
    assert blocked.status_code == 403, blocked.text

    assert (
        client.post(
            f"/sop_tracker/versions/{draft['id']}/owner",
            json={"owner_id": new_owner_id},
            headers=sop_admin_headers,
        ).status_code
        == 200
    )

    submitted = client.post(
        f"/sop_tracker/versions/{draft['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=sop_user_headers,
    )
    assert submitted.status_code in (200, 201), submitted.text


def test_reassign_owner_on_approved_version_409(
    client, sop_admin_headers, sop_super_user_headers, sop_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/owner",
        json={"owner_id": _me_id(client, sop_user_headers)},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "signed record" in resp.json()["message"]


def test_reassign_owner_outside_tenant_422(client, db, sop_admin_headers):
    from api.v1.company.models import Company
    from api.v1.users.models import User
    from core.security import hash_password

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.flush()
    outsider = User(
        id=uuid.uuid4(),
        email=f"outsider_{uuid.uuid4().hex[:8]}@test.com",
        password=hash_password("test-password"),
        company_id=other_company.id,
    )
    db.add(outsider)
    db.commit()

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/owner",
        json={"owner_id": str(outsider.id)},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "not found in this tenant" in resp.json()["message"]


def test_reassign_owner_by_unrelated_user_403(
    client, sop_admin_headers, sop_user_headers
):
    """Neither the version owner nor the document owner may not hand it off."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/owner",
        json={"owner_id": _me_id(client, sop_user_headers)},
        headers=sop_user_headers,
    )
    assert resp.status_code == 403, resp.text
    assert "may reassign this version" in resp.json()["message"]


def test_reassign_owner_to_current_owner_is_a_noop(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/owner",
        json={"owner_id": draft["owner_id"]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["owner_id"] == draft["owner_id"]
