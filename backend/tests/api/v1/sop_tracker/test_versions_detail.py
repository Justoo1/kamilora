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


def _approve_version(client, headers, version_id, pin="1234"):
    resp = client.post(
        f"/sop_tracker/versions/{version_id}/approve",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _make_isolated_tenant_user(client, db, company, role: str) -> dict:
    """Register + verify a user, link to `company`, attach sop_tracker role group."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User
    from core.security import generate_otp

    slug = role.lower().replace(" ", "_")
    email = f"detail_{slug}_{uuid.uuid4().hex[:8]}@test.com"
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


def _make_tenant_b(client, db):
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"Detail Tenant B {uuid.uuid4().hex[:6]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def test_version_detail_returns_signatures_when_signed(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    _approve_version(client, sop_super_user_headers, version["id"])

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["state"] == "approved"
    assert body["submitter_signature_id"] is not None
    assert body["approver_signature_id"] is not None
    # rev_number 1 reflected in code
    assert body["rev_number"] == 1
    assert ".01" in body["code"] or body["code"].endswith(".01") or "01" in body["code"]


def test_version_detail_diff_null_for_first_version(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["diff"] is None


def test_version_detail_diff_populated_when_previous_exists(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    v1 = _create_and_submit_version(
        client,
        sop_admin_headers,
        doc["id"],
        content_overrides={"content": "Step 1: old version"},
    )
    _approve_version(client, sop_super_user_headers, v1["id"])

    create2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={**_valid_content(), "content": "Step 1: new version"},
        headers=sop_admin_headers,
    )
    assert create2.status_code == 201, create2.text
    v2 = create2.json()

    submit2 = client.post(
        f"/sop_tracker/versions/{v2['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert submit2.status_code in (200, 201), submit2.text

    resp = client.get(
        f"/sop_tracker/versions/{v2['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["diff"] is not None
    assert "sop-diff-cell-add" in body["diff"]
    assert "sop-diff-cell-del" in body["diff"]


def test_version_detail_cross_tenant_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    company_b = _make_tenant_b(client, db)
    user_b = _make_isolated_tenant_user(client, db, company_b, "SOP Administrator")

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}",
        headers=user_b["headers"],
    )
    assert resp.status_code == 404, resp.text


def test_document_versions_list_ordering(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    # v1: approve to get an approved state
    v1 = _create_and_submit_version(client, sop_admin_headers, doc["id"])
    _approve_version(client, sop_super_user_headers, v1["id"])

    # v2: create draft (sits as inqueue once submitted) — submit so it's inqueue
    _create_and_submit_version(client, sop_admin_headers, doc["id"])

    resp = client.get(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    items = body["items"]
    assert len(items) == 2

    # SQL ASC over the native PG enum follows the enum's declared order,
    # which is: draft, inqueue, approved, rejected, edit. So inqueue precedes
    # approved here. The spec said to assert the actual returned order.
    states = [it["state"] for it in items]
    assert states == ["inqueue", "approved"], (
        f"Expected state ASC by enum order, got {states}"
    )


def test_document_versions_list_pagination(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    # Create + submit + approve 5 versions sequentially.
    for _ in range(5):
        v = _create_and_submit_version(client, sop_admin_headers, doc["id"])
        _approve_version(client, sop_super_user_headers, v["id"])

    resp = client.get(
        f"/sop_tracker/documents/{doc['id']}/versions/?size=2&page=1",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] == 5
    assert body["pages"] == 3


def test_document_versions_list_cross_tenant_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    company_b = _make_tenant_b(client, db)
    user_b = _make_isolated_tenant_user(client, db, company_b, "SOP Administrator")

    resp = client.get(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        headers=user_b["headers"],
    )
    assert resp.status_code == 404, resp.text


def test_document_versions_list_only_returns_caller_tenant(
    client, db, sop_admin_headers
):
    # Build a tenant-A version
    type_row_a = _create_type(client, sop_admin_headers)
    doc_a = _create_doc(client, sop_admin_headers, type_row_a["id"])
    create_a = client.post(
        f"/sop_tracker/documents/{doc_a['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_a.status_code == 201, create_a.text
    version_a_id = create_a.json()["id"]

    # Build tenant B with its own doc + version
    company_b = _make_tenant_b(client, db)
    user_b = _make_isolated_tenant_user(client, db, company_b, "SOP Administrator")
    type_row_b = _create_type(client, user_b["headers"])
    doc_b = _create_doc(client, user_b["headers"], type_row_b["id"])
    create_b = client.post(
        f"/sop_tracker/documents/{doc_b['id']}/versions/",
        json=_valid_content(),
        headers=user_b["headers"],
    )
    assert create_b.status_code == 201, create_b.text
    version_b_id = create_b.json()["id"]

    # Listing tenant A's doc returns only tenant-A versions.
    resp = client.get(
        f"/sop_tracker/documents/{doc_a['id']}/versions/",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {it["id"] for it in resp.json()["items"]}
    assert version_a_id in ids
    assert version_b_id not in ids


# ── Compare any two versions ─────────────────────────────────────────────────


def _approved_versions_with_diff(client, sop_admin_headers, sop_super_user_headers):
    """A document with two approved versions whose content differs."""
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    v1 = _create_and_submit_version(
        client,
        sop_admin_headers,
        doc["id"],
        content_overrides={"content": "Step 1: old version"},
    )
    v1 = _approve_version(client, sop_super_user_headers, v1["id"])

    create2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={**_valid_content(), "content": "Step 1: new version"},
        headers=sop_admin_headers,
    )
    assert create2.status_code == 201, create2.text
    v2 = create2.json()
    submit2 = client.post(
        f"/sop_tracker/versions/{v2['id']}/submit",
        json=_submit_payload(),
        headers=sop_admin_headers,
    )
    assert submit2.status_code in (200, 201), submit2.text
    v2 = _approve_version(client, sop_super_user_headers, v2["id"])

    return doc, v1, v2


def test_compare_versions_diff_between_two_arbitrary_versions(
    client, sop_admin_headers, sop_super_user_headers
):
    _doc, v1, v2 = _approved_versions_with_diff(
        client, sop_admin_headers, sop_super_user_headers
    )

    resp = client.get(
        f"/sop_tracker/versions/{v1['id']}/compare/{v2['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    diff = resp.json()["diff"]
    assert "sop-diff-cell-add" in diff
    assert "sop-diff-cell-del" in diff


def test_compare_versions_order_independence(
    client, sop_admin_headers, sop_super_user_headers
):
    """Red/removed-left, green/added-right is a time-based convention (older
    -> newer) — it must hold no matter which order a user's two picks arrive
    in, or the diff would render backwards whenever someone puts the newer
    version into the "Version A" slot on the compare page."""
    _doc, v1, v2 = _approved_versions_with_diff(
        client, sop_admin_headers, sop_super_user_headers
    )

    forward = client.get(
        f"/sop_tracker/versions/{v1['id']}/compare/{v2['id']}",
        headers=sop_admin_headers,
    )
    backward = client.get(
        f"/sop_tracker/versions/{v2['id']}/compare/{v1['id']}",
        headers=sop_admin_headers,
    )
    assert forward.status_code == 200, forward.text
    assert backward.status_code == 200, backward.text
    assert forward.json()["diff"] == backward.json()["diff"]

    # v1 (old) -> v2 (new) regardless of request order: "old" removed, "new" added.
    diff = forward.json()["diff"]
    assert '<span class="sop-diff-word-del">old</span>' in diff
    assert '<span class="sop-diff-word-add">new</span>' in diff


def test_compare_versions_identical_is_no_changes(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version_id = create_resp.json()["id"]

    resp = client.get(
        f"/sop_tracker/versions/{version_id}/compare/{version_id}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "No changes detected in this revision." in resp.json()["diff"]


def test_compare_versions_cross_document_422(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)

    doc_a = _create_doc(client, sop_admin_headers, type_row["id"])
    create_a = client.post(
        f"/sop_tracker/documents/{doc_a['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_a.status_code == 201, create_a.text

    doc_b = _create_doc(client, sop_admin_headers, type_row["id"])
    create_b = client.post(
        f"/sop_tracker/documents/{doc_b['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_b.status_code == 201, create_b.text

    resp = client.get(
        f"/sop_tracker/versions/{create_a.json()['id']}/compare/{create_b.json()['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_compare_versions_cross_tenant_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version_id = create_resp.json()["id"]

    company_b = _make_tenant_b(client, db)
    user_b = _make_isolated_tenant_user(client, db, company_b, "SOP Administrator")
    type_row_b = _create_type(client, user_b["headers"])
    doc_b = _create_doc(client, user_b["headers"], type_row_b["id"])
    create_b = client.post(
        f"/sop_tracker/documents/{doc_b['id']}/versions/",
        json=_valid_content(),
        headers=user_b["headers"],
    )
    assert create_b.status_code == 201, create_b.text
    version_b_id = create_b.json()["id"]

    resp = client.get(
        f"/sop_tracker/versions/{version_id}/compare/{version_b_id}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 404, resp.text
