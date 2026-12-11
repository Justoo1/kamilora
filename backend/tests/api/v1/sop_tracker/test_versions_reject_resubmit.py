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


def _create_submit_and_reject_version(
    client, admin_headers, approver_headers, type_id: str, reason: str = "Needs work"
) -> dict:
    doc = _create_doc(client, admin_headers, type_id)
    version = _create_and_submit_version(client, admin_headers, doc["id"])
    reject_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": reason},
        headers=approver_headers,
    )
    assert reject_resp.status_code == 200, reject_resp.text
    return reject_resp.json()


def _me_id(client, headers) -> str:
    resp = client.get("/users/me", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_reject_happy_path(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Needs better safety section"},
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "rejected"
    assert body["is_rejected"] is True
    assert body["reason_for_reject"] == "Needs better safety section"
    assert body["approver_id"] is None


def test_reject_from_wrong_state_409(client, sop_admin_headers, sop_super_user_headers):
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
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Too soon"},
        headers=sop_super_user_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'draft'" in response.json()["message"]


def test_reject_as_non_approver_403(client, sop_admin_headers, sop_user_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Nope"},
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text


def test_owner_without_the_approve_right_cannot_reject(client, sop_admin_headers):
    """Validation TS2-5: the author who owns the document submits it and must
    not be able to reject it. Rejecting is a decision, and deciding belongs to
    the approve right, as approving does."""
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Changed my mind"},
        headers=sop_admin_headers,
    )
    assert response.status_code == 403, response.text
    assert response.json()["message"] == "Only a SOP Approver may reject this version"


def test_reject_does_not_delete_signature(
    client, db, sop_admin_headers, sop_super_user_headers
):
    from api.v1.sop_tracker.models import Signature, SignatureKind

    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Try again"},
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    sigs = (
        db.query(Signature)
        .filter(
            Signature.version_id == uuid.UUID(version["id"]),
            Signature.kind == SignatureKind.submitter,
        )
        .all()
    )
    assert len(sigs) == 1


def test_reject_notifies_owner(client, db, sop_admin_headers, sop_super_user_headers):
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    _set_user_pin(client, sop_admin_headers)
    owner_id = _me_id(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    reason = "Please rewrite section 3"
    response = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": reason},
        headers=sop_super_user_headers,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    assert uuid.UUID(owner_id) in notified_users(
        db, res_model="sop_versions", res_id=version_uuid
    )
    # The rejection reason is carried in the chatter message body.
    msgs = chatter_messages(db, res_model="sop_versions", res_id=version_uuid)
    assert any(reason in (m.body or "") for m in msgs)


def test_resubmit_happy_path(client, sop_admin_headers, sop_super_user_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    rejected = _create_submit_and_reject_version(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    response = client.post(
        f"/sop_tracker/versions/{rejected['id']}/resubmit",
        json={},
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "inqueue"
    assert body["is_rejected"] is False
    assert body["reason_for_reject"] is None


def test_resubmit_as_non_owner_403(
    client, sop_admin_headers, sop_super_user_headers, sop_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    rejected = _create_submit_and_reject_version(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    response = client.post(
        f"/sop_tracker/versions/{rejected['id']}/resubmit",
        json={},
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text
    assert response.json()["message"] == "Only the version owner may resubmit it"


def test_resubmit_from_wrong_state_409(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/resubmit",
        json={},
        headers=sop_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "state 'inqueue'" in response.json()["message"]


def _make_isolated_tenant_user(client, db, company, role: str) -> dict:
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User
    from core.security import generate_otp

    slug = role.lower().replace(" ", "_")
    email = f"resub_{slug}_{uuid.uuid4().hex[:8]}@test.com"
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


def test_resubmit_notifies_document_owner(client, db):
    """Owner-based: resubmitting after a rejection notifies the DOCUMENT owner
    (not every approver). The owner creates the doc; a different author authors
    + submits; the owner rejects; the author resubmits -> the owner is notified."""
    from api.v1.company.models import Company
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    company = Company(
        id=uuid.uuid4(), company_name=f"Resub Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)

    owner = _make_isolated_tenant_user(client, db, company, "SOP Administrator")
    author = _make_isolated_tenant_user(client, db, company, "SOP Super User")

    _set_user_pin(client, author["headers"])
    type_row = _create_type(client, owner["headers"])
    doc = _create_doc(client, owner["headers"], type_row["id"])  # owner owns the doc
    version = _create_and_submit_version(client, author["headers"], doc["id"])

    # Owner rejects (owner-based reject).
    reject_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Revise"},
        headers=owner["headers"],
    )
    assert reject_resp.status_code == 200, reject_resp.text

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    before = len(chatter_messages(db, res_model="sop_versions", res_id=version_uuid))

    # The author (version owner) resubmits.
    resubmit_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/resubmit",
        json={},
        headers=author["headers"],
    )
    assert resubmit_resp.status_code == 200, resubmit_resp.text

    db.expire_all()
    after = len(chatter_messages(db, res_model="sop_versions", res_id=version_uuid))
    assert after > before
    # Resubmit notifies only the document owner.
    assert notified_users(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Version re-submitted, awaiting your signature",
    ) == {owner["user_id"]}
    # The earlier reject (authored by the owner) notified the author/version owner.
    assert author["user_id"] in notified_users(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Your version was rejected",
    )


def test_prior_rejector_not_notified_of_later_approval(client, db):
    """Regression guard for the auto-follow leak: an is_admin who rejects a
    version must not get subscribed to its thread, so a later approval doesn't
    leak to them. Owner authors + submits; a separate platform admin rejects;
    owner resubmits + approves their own -> the prior rejector is NOT notified."""
    from api.v1.company.models import Company
    from tests.api.v1.sop_tracker.conftest import chatter_messages, notified_users

    company = Company(
        id=uuid.uuid4(), company_name=f"Leak Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)

    owner = _make_isolated_tenant_user(client, db, company, "SOP Administrator")
    reviewer = _make_isolated_tenant_user(client, db, company, "SOP Super User")
    # The reviewer must be a PLATFORM admin to reject a doc they don't own
    # (owner-based reject = doc owner OR is_admin). is_admin is read live from
    # the DB at request time, so setting it after login takes effect.
    from api.v1.users.models import User

    db.query(User).filter(User.id == reviewer["user_id"]).update({"is_admin": True})
    # The owner approves their own version below: that takes the approve right.
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    approver_group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "sop_tracker",
            SecurityGroup.name == "SOP Approver",
        )
        .one()
    )
    db.add(
        UserGroup(
            user_id=owner["user_id"], group_id=approver_group.id, company_id=company.id
        )
    )
    db.commit()

    _set_user_pin(client, owner["headers"])
    type_row = _create_type(client, owner["headers"])
    doc = _create_doc(client, owner["headers"], type_row["id"])
    version = _create_and_submit_version(client, owner["headers"], doc["id"])

    # A platform admin (not the doc owner) rejects ...
    reject_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Revise"},
        headers=reviewer["headers"],
    )
    assert reject_resp.status_code == 200, reject_resp.text

    # ... the owner resubmits and approves their own version (owner self-approve).
    resubmit_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/resubmit",
        json={},
        headers=owner["headers"],
    )
    assert resubmit_resp.status_code == 200, resubmit_resp.text
    approve_resp = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=owner["headers"],
    )
    assert approve_resp.status_code == 200, approve_resp.text

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    [approve_msg] = chatter_messages(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Your version was approved",
    )
    assert approve_msg.author_id == owner["user_id"]
    # The prior rejector must NOT receive the approval note (no follower leak).
    assert reviewer["user_id"] not in notified_users(
        db,
        res_model="sop_versions",
        res_id=version_uuid,
        body_contains="Your version was approved",
    )
