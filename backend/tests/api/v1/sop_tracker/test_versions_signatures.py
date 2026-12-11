import uuid


def _create_type(client, headers) -> dict:
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Doc Type {suffix}", "code_prefix": f"DT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id: str) -> dict:
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Doc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1.",
        "definitions": "Defs.",
        "safety": "PPE.",
        "equipment_and_materials": "Gloves.",
        "references": "ISO.",
        "attachments_appendices": "None.",
        "reason_for_change": "Initial draft.",
    }


def _set_pin(client, headers, pin="1234"):
    r = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert r.status_code in (200, 204), r.text


def _sig(pin="1234") -> dict:
    return {"signature_image": "data:image/png;base64,SIGN", "pin": pin}


def test_get_version_signatures_after_approval(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_pin(client, sop_admin_headers)
    _set_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    create = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create.status_code == 201, create.text
    version_id = create.json()["id"]

    submit = client.post(
        f"/sop_tracker/versions/{version_id}/submit",
        json=_sig(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    approve = client.post(
        f"/sop_tracker/versions/{version_id}/approve",
        json=_sig(),
        headers=sop_super_user_headers,
    )
    assert approve.status_code == 200, approve.text

    resp = client.get(
        f"/sop_tracker/versions/{version_id}/signatures", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    sigs = resp.json()
    kinds = {s["kind"] for s in sigs}
    assert kinds == {"submitter", "approver"}
    for s in sigs:
        assert s["image_base64"]  # the actual image bytes are retrievable
        assert s["version_id"] == version_id


def test_get_version_signatures_empty_for_draft(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    create = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert create.status_code == 201, create.text
    version_id = create.json()["id"]

    resp = client.get(
        f"/sop_tracker/versions/{version_id}/signatures", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_get_version_signatures_cross_tenant_404(client, db, sop_admin_headers):
    from api.v1.company.models import Company
    from api.v1.sop_tracker.models import SopVersion

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    create = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    version_id = create.json()["id"]

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    row = db.query(SopVersion).filter(SopVersion.id == uuid.UUID(version_id)).one()
    row.company_id = other.id
    db.commit()

    resp = client.get(
        f"/sop_tracker/versions/{version_id}/signatures", headers=sop_admin_headers
    )
    assert resp.status_code == 404, resp.text
