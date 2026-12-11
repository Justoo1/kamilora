import uuid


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


def test_deactivate_soft_deletes(client, db, sop_admin_headers, sop_super_user_headers):
    from api.v1.sop_tracker.models import Document

    tag = uuid.uuid4().hex[:6]
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": f"SoftDel Doc {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    response = client.delete(
        f"/sop_tracker/documents/{document_id}",
        headers=sop_super_user_headers,
    )
    assert response.status_code == 204, response.text

    db.expire_all()
    doc = db.query(Document).filter(Document.id == uuid.UUID(document_id)).first()
    assert doc is not None
    assert doc.active is False


def test_reactivate_via_put_no_longer_works(
    client, sop_admin_headers, sop_super_user_headers
):
    """PUT no longer accepts `active` (that loophole bypassed the reason +
    approval requirements) — sending it is now silently ignored."""
    tag = uuid.uuid4().hex[:6]
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Reactivate Doc {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    delete_resp = client.delete(
        f"/sop_tracker/documents/{document_id}",
        headers=sop_super_user_headers,
    )
    assert delete_resp.status_code == 204, delete_resp.text

    put_resp = client.put(
        f"/sop_tracker/documents/{document_id}",
        json={"active": True},
        headers=sop_admin_headers,
    )
    assert put_resp.status_code == 200, put_resp.text
    assert put_resp.json()["active"] is False  # unchanged — `active` was ignored


def test_reactivate_after_soft_delete_via_unarchive_request_and_approval(
    client, sop_admin_headers, sop_super_user_headers
):
    """The real recovery path for a soft-deleted (active=False) document now:
    request unarchive with a reason, then the owner (or an admin) approves."""
    tag = uuid.uuid4().hex[:6]
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Reactivate Doc {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    delete_resp = client.delete(
        f"/sop_tracker/documents/{document_id}",
        headers=sop_super_user_headers,
    )
    assert delete_resp.status_code == 204, delete_resp.text

    requested = client.post(
        f"/sop_tracker/documents/{document_id}/unarchive",
        json={"reason": "restoring after accidental delete"},
        headers=sop_super_user_headers,
    )
    assert requested.status_code == 200, requested.text
    assert requested.json()["pending_unarchive"] is True

    approved = client.post(
        f"/sop_tracker/documents/{document_id}/unarchive/approve",
        headers=sop_admin_headers,  # the document owner
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["active"] is True


def test_delete_open_to_document_admin(
    client, sop_admin_headers, sop_super_user_headers
):
    # The Admin tier on sop_documents now carries the ``delete`` verb (the
    # old single-app SOP Admin lacked it; only SOP Super User did). Both
    # sop_admin and the platform-admin fixture can soft-delete a document.
    tag = uuid.uuid4().hex[:6]
    type_row = _create_type(client, sop_admin_headers)
    created = client.post(
        "/sop_tracker/documents/",
        json={"name": f"PermDel Doc {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    by_admin = client.delete(
        f"/sop_tracker/documents/{document_id}",
        headers=sop_admin_headers,
    )
    assert by_admin.status_code == 204, by_admin.text

    # Re-create to test that the platform admin can also delete.
    re_created = client.post(
        "/sop_tracker/documents/",
        json={"name": f"PermDel Doc2 {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert re_created.status_code == 201, re_created.text
    by_super = client.delete(
        f"/sop_tracker/documents/{re_created.json()['id']}",
        headers=sop_super_user_headers,
    )
    assert by_super.status_code == 204, by_super.text


def test_default_list_hides_deactivated(
    client, sop_admin_headers, sop_super_user_headers
):
    tag = uuid.uuid4().hex[:6]
    type_row = _create_type(client, sop_admin_headers)

    a_resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"ListHide A {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert a_resp.status_code == 201, a_resp.text
    a_id = a_resp.json()["id"]

    b_resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"ListHide B {tag}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert b_resp.status_code == 201, b_resp.text
    b_id = b_resp.json()["id"]

    delete_resp = client.delete(
        f"/sop_tracker/documents/{a_id}",
        headers=sop_super_user_headers,
    )
    assert delete_resp.status_code == 204, delete_resp.text

    # Filter by the unique per-test tag so the assertion is robust against
    # session-scoped seeded_company accumulation across the full suite (default
    # page size is 50 and the page-size param is capped at 100).
    default_list = client.get(
        f"/sop_tracker/documents/?q={tag}", headers=sop_admin_headers
    )
    assert default_list.status_code == 200, default_list.text
    default_ids = {item["id"] for item in default_list.json()["items"]}
    assert a_id not in default_ids
    assert b_id in default_ids

    inactive_list = client.get(
        f"/sop_tracker/documents/?active=false&q={tag}", headers=sop_admin_headers
    )
    assert inactive_list.status_code == 200, inactive_list.text
    inactive_ids = {item["id"] for item in inactive_list.json()["items"]}
    assert a_id in inactive_ids
    assert b_id not in inactive_ids


def _valid_content() -> dict:
    return {
        "content": "Step 1.",
        "definitions": "Defs.",
        "safety": "Safe.",
        "equipment_and_materials": "Stuff.",
        "references": "Refs.",
        "attachments_appendices": "App.",
        "reason_for_change": "Initial.",
    }


def test_deactivate_blocked_when_inflight_version_exists(
    client, sop_admin_headers, sop_super_user_headers
):
    """Cannot archive a document while a draft/inqueue/rejected/edit version is alive."""
    type_row = _create_type(client, sop_admin_headers)
    doc = client.post(
        "/sop_tracker/documents/",
        json={"name": f"InFlight {uuid.uuid4().hex[:6]}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    ).json()
    # Draft a version — flips can_modify=False and counts as in-flight.
    v = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=_valid_content(),
        headers=sop_admin_headers,
    )
    assert v.status_code == 201, v.text

    resp = client.delete(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_super_user_headers
    )
    assert resp.status_code == 409, resp.text
    assert "in flight" in resp.json()["message"]
