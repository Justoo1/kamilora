import uuid

import pytest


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


def _approve_payload(pin: str = "1234") -> dict:
    return {
        "signature_image": "data:image/png;base64,BBBB",
        "pin": pin,
    }


def _create_draft_version(client, headers, document_id: str) -> dict:
    create_resp = client.post(
        f"/sop_tracker/documents/{document_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    return create_resp.json()


def _create_and_submit_version(
    client, headers, document_id: str, pin: str = "1234"
) -> dict:
    version = _create_draft_version(client, headers, document_id)
    submit_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_submit_payload(pin),
        headers=headers,
    )
    assert submit_resp.status_code in (200, 201), submit_resp.text
    return submit_resp.json()


def _create_approved_version(
    client, admin_headers, super_headers, type_id: str
) -> dict:
    doc = _create_doc(client, admin_headers, type_id)
    version = _create_and_submit_version(client, admin_headers, doc["id"])
    approve_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_approve_payload(),
        headers=super_headers,
    )
    assert approve_resp.status_code == 200, approve_resp.text
    return approve_resp.json()


def _create_rejected_version(
    client, admin_headers, super_headers, type_id: str
) -> dict:
    doc = _create_doc(client, admin_headers, type_id)
    version = _create_and_submit_version(client, admin_headers, doc["id"])
    reject_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Needs work"},
        headers=super_headers,
    )
    assert reject_resp.status_code == 200, reject_resp.text
    return reject_resp.json()


def _unlock(client, headers, version_id: str) -> dict:
    """Clear the lock approval sets. Does not make a revision edit-enterable."""
    resp = client.post(f"/sop_tracker/versions/{version_id}/unlock", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _lock(client, headers, version_id: str) -> dict:
    resp = client.post(f"/sop_tracker/versions/{version_id}/lock", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _db_prior_state(db, version_id: str):
    from api.v1.sop_tracker.models import SopVersion

    db.expire_all()
    row = db.query(SopVersion).filter(SopVersion.id == uuid.UUID(version_id)).first()
    return row.prior_state.value if row.prior_state is not None else None


def test_enter_edit_from_draft(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_draft_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "edit"
    assert _db_prior_state(db, version["id"]) == "draft"


def test_enter_edit_from_approved_409(
    client, db, sop_admin_headers, sop_super_user_headers
):
    """Approval is terminal — a correction is a new revision, not a reopened one."""
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved_version(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    response = client.post(
        f"/sop_tracker/versions/{approved['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'approved'" in response.json()["message"]

    # Clearing the lock must not reopen it either: the state check is what makes
    # approval final, not the lock (NAP-147).
    _unlock(client, sop_admin_headers, approved["id"])

    after_unlock = client.post(
        f"/sop_tracker/versions/{approved['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert after_unlock.status_code == 409, after_unlock.text
    assert "state 'approved'" in after_unlock.json()["message"]
    assert _db_prior_state(db, approved["id"]) is None


def test_enter_edit_from_deliberately_locked_draft_409(client, sop_admin_headers):
    """The lock gate is retained for revisions frozen on purpose via POST /lock."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_draft_version(client, sop_admin_headers, doc["id"])

    _lock(client, sop_admin_headers, version["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "locked" in response.json()["message"].lower()

    # ...and unlocking is the way back out.
    _unlock(client, sop_admin_headers, version["id"])
    reopened = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["state"] == "edit"


def test_enter_edit_from_rejected(
    client, db, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    rejected = _create_rejected_version(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    response = client.post(
        f"/sop_tracker/versions/{rejected['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "edit"
    assert _db_prior_state(db, rejected["id"]) == "rejected"


def test_enter_edit_from_inqueue_409(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'inqueue'" in response.json()["message"]


# "approved" is absent by design — it is no longer edit-enterable (NAP-147).
@pytest.mark.parametrize("origin", ["draft", "rejected"])
def test_exit_edit_returns_to_prior_state(
    client, db, sop_admin_headers, sop_super_user_headers, origin
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)

    if origin == "draft":
        doc = _create_doc(client, sop_admin_headers, type_row["id"])
        version = _create_draft_version(client, sop_admin_headers, doc["id"])
    else:
        version = _create_rejected_version(
            client, sop_admin_headers, sop_super_user_headers, type_row["id"]
        )

    enter_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=sop_admin_headers,
    )
    assert enter_resp.status_code == 200, enter_resp.text

    exit_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/exit_edit",
        headers=sop_admin_headers,
    )
    assert exit_resp.status_code == 200, exit_resp.text
    assert exit_resp.json()["state"] == origin
    assert _db_prior_state(db, version["id"]) is None


def test_exit_edit_from_wrong_state_409(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_draft_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/exit_edit",
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'draft'" in response.json()["message"]


def test_enter_edit_as_admin_non_owner_succeeds(client, db):
    """Admin bypass: a sop_admin who is NOT the owner can still enter edit mode."""
    from api.v1.company.models import Company
    from api.v1.users.models import User
    from core.security import generate_otp

    company = Company(
        id=uuid.uuid4(), company_name=f"EditMode Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)

    def _make(_role: str = "admin") -> dict:
        email = f"editmode_admin_{uuid.uuid4().hex[:8]}@test.com"
        password = "TestPassword123!"
        client.post("/auth/register", json={"email": email, "password": password})
        user = db.query(User).filter(User.email == email).first()
        otp = generate_otp(user.secret)
        client.post("/auth/verify-email", json={"email": email, "otp": otp})
        db.refresh(user)
        user.company_id = company.id
        user.is_admin = True
        db.commit()
        db.refresh(user)
        token = client.post(
            "/auth/token", data={"username": email, "password": password}
        ).json()["access_token"]
        return {
            "user_id": user.id,
            "headers": {"Authorization": f"Bearer {token}"},
        }

    owner = _make()
    other_admin = _make()

    type_row = _create_type(client, owner["headers"])
    doc = _create_doc(client, owner["headers"], type_row["id"])
    version = _create_draft_version(client, owner["headers"], doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit",
        headers=other_admin["headers"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "edit"


def test_exit_edit_role_matrix(client, sop_admin_headers, sop_archivist_headers):
    """A user with no authoring (submit) permission is rejected by the route
    guard (edit actions are unified under `submit`).

    The subject is the Archivist, which holds read+archive and no `submit`. The
    scoped readers used to serve here and no longer can: they hold `submit` now
    so they clear the route guard, and the service answers on state/ownership
    instead — see test_reader_revisions_and_chatter.py.
    """
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_draft_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/exit_edit",
        headers=sop_archivist_headers,
    )
    assert response.status_code == 403, response.text
