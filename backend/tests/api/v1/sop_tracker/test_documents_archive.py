import uuid

from tests.api.v1.sop_tracker.conftest import chatter_messages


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


def _archive(client, headers, doc_id, reason="No longer needed"):
    return client.post(
        f"/sop_tracker/documents/{doc_id}/archive",
        json={"reason": reason},
        headers=headers,
    )


def _request_unarchive(client, headers, doc_id, reason="Need it back"):
    return client.post(
        f"/sop_tracker/documents/{doc_id}/unarchive",
        json={"reason": reason},
        headers=headers,
    )


def test_archivist_can_archive_and_owner_approves_unarchive(
    client, sop_admin_headers, sop_archivist_headers
):
    """sop_admin_headers creates the doc (so it owns it); sop_archivist_headers
    holds the `archive` verb but is neither owner nor platform admin — it can
    archive and file the unarchive request, but only the owner can approve it."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    archived = _archive(
        client, sop_archivist_headers, doc["id"], reason="Superseded by v2"
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["active"] is False
    assert archived.json()["pending_unarchive"] is False

    requested = _request_unarchive(
        client, sop_archivist_headers, doc["id"], reason="Need it back"
    )
    assert requested.status_code == 200, requested.text
    body = requested.json()
    assert body["active"] is False  # still archived — pending, not active
    assert body["pending_unarchive"] is True
    assert body["pending_unarchive_reason"] == "Need it back"

    approved = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_admin_headers,  # the owner
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["active"] is True
    assert approved.json()["pending_unarchive"] is False


def test_archivist_cannot_delete(client, sop_admin_headers, sop_archivist_headers):
    """The Archivist role has `archive` but not `delete` — DELETE stays gated."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    resp = client.delete(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_archivist_headers
    )
    assert resp.status_code == 403, resp.text


def test_unarchive_on_active_document_409s(
    client, sop_admin_headers, sop_archivist_headers
):
    """Behavior change: unarchive is now a request, not an idempotent no-op —
    requesting it on an already-active document is nonsensical and 409s."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    resp = _request_unarchive(client, sop_archivist_headers, doc["id"])
    assert resp.status_code == 409, resp.text


def test_unarchive_request_is_not_double_filed(
    client, sop_admin_headers, sop_archivist_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    _archive(client, sop_archivist_headers, doc["id"])

    first = _request_unarchive(client, sop_archivist_headers, doc["id"])
    assert first.status_code == 200, first.text

    second = _request_unarchive(client, sop_archivist_headers, doc["id"])
    assert second.status_code == 409, second.text


def test_archive_requires_a_reason(client, sop_admin_headers, sop_archivist_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/archive",
        json={"reason": ""},
        headers=sop_archivist_headers,
    )
    assert resp.status_code == 422, resp.text

    resp2 = client.post(
        f"/sop_tracker/documents/{doc['id']}/archive",
        json={},
        headers=sop_archivist_headers,
    )
    assert resp2.status_code == 422, resp2.text


def test_unarchive_request_requires_a_reason(
    client, sop_admin_headers, sop_archivist_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    _archive(client, sop_archivist_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive",
        json={"reason": ""},
        headers=sop_archivist_headers,
    )
    assert resp.status_code == 422, resp.text


def test_archive_409s_on_in_flight_version(
    client, sop_admin_headers, sop_archivist_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    create_resp = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={
            "content": "Step 1.",
            "definitions": "n/a",
            "safety": "n/a",
            "equipment_and_materials": "n/a",
            "references": "n/a",
            "attachments_appendices": "n/a",
        },
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text  # left as a draft

    resp = _archive(client, sop_archivist_headers, doc["id"])
    assert resp.status_code == 409, resp.text


def test_archive_notifies_and_emails_the_owner(
    client, db, sop_admin_headers, sop_archivist_headers, mock_send_email_fn
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    resp = _archive(client, sop_archivist_headers, doc["id"], reason="Retired process")
    assert resp.status_code == 200, resp.text

    msgs = chatter_messages(
        db,
        res_model="sop_documents",
        res_id=uuid.UUID(doc["id"]),
        body_contains="Retired process",
    )
    assert len(msgs) == 1

    assert mock_send_email_fn.called
    body = mock_send_email_fn.call_args.args[2]
    assert "Retired process" in body


def test_unarchive_lifecycle_emails_owner_then_requester(
    client, sop_admin_headers, sop_archivist_headers, mock_send_email_fn
):
    """Owner gets emailed when an unarchive is requested; the original
    requester gets emailed when it's approved (or rejected) — not the owner
    again, since the owner is the one making that decision."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    _archive(client, sop_archivist_headers, doc["id"])

    mock_send_email_fn.reset_mock()
    _request_unarchive(client, sop_archivist_headers, doc["id"], reason="Need it back")
    assert mock_send_email_fn.called
    requested_body = mock_send_email_fn.call_args.args[2]
    assert "Need it back" in requested_body

    mock_send_email_fn.reset_mock()
    approved = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_admin_headers,
    )
    assert approved.status_code == 200, approved.text
    assert mock_send_email_fn.called  # sent to the archivist who requested it


def test_approve_unarchive_requires_owner_or_admin(
    client, sop_admin_headers, sop_archivist_headers, sop_super_user_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])  # owner = sop_admin
    _archive(client, sop_archivist_headers, doc["id"])
    _request_unarchive(client, sop_archivist_headers, doc["id"])

    # Archivist requested it but is neither owner nor platform admin -> 403.
    denied = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_archivist_headers,
    )
    assert denied.status_code == 403, denied.text

    # Platform admin bypass works even though they're not the owner.
    approved = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_super_user_headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["active"] is True


def test_reject_unarchive_requires_owner_or_admin_and_a_reason(
    client, sop_admin_headers, sop_archivist_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])  # owner = sop_admin
    _archive(client, sop_archivist_headers, doc["id"])
    _request_unarchive(client, sop_archivist_headers, doc["id"])

    denied = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/reject",
        json={"reason": "Not yet"},
        headers=sop_archivist_headers,
    )
    assert denied.status_code == 403, denied.text

    missing_reason = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/reject",
        json={"reason": ""},
        headers=sop_admin_headers,
    )
    assert missing_reason.status_code == 422, missing_reason.text

    rejected = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/reject",
        json={"reason": "Not yet"},
        headers=sop_admin_headers,
    )
    assert rejected.status_code == 200, rejected.text
    body = rejected.json()
    assert body["active"] is False
    assert body["pending_unarchive"] is False
    assert body["last_unarchive_rejection_reason"] == "Not yet"


def test_archive_history_orders_events_newest_first_with_reasons(
    client, sop_admin_headers, sop_archivist_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    _archive(client, sop_archivist_headers, doc["id"], reason="r1")
    _request_unarchive(client, sop_archivist_headers, doc["id"], reason="r2")
    client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/reject",
        json={"reason": "r3"},
        headers=sop_admin_headers,
    )
    _request_unarchive(client, sop_archivist_headers, doc["id"], reason="r4")
    client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_admin_headers,
    )

    resp = client.get(
        f"/sop_tracker/documents/{doc['id']}/archive-history",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 5
    actions = [it["action"] for it in items]
    assert actions == [
        "unarchive_approved",
        "unarchive_requested",
        "unarchive_rejected",
        "unarchive_requested",
        "archived",
    ]
    reasons = [it["reason"] for it in items]
    assert reasons == [None, "r4", "r3", "r2", "r1"]


def test_put_document_no_longer_accepts_active(client, sop_admin_headers):
    """Closing the loophole: PUT no longer has an `active` field on its
    schema, so sending it is silently ignored (Pydantic drops unknown
    fields here), not a validation error — and the document is unaffected."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    resp = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"active": False},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["active"] is True


def test_archive_cross_tenant_404(client, db, sop_admin_headers, sop_archivist_headers):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    # Move the doc to another tenant; the caller should no longer find it.
    from api.v1.sop_tracker.models import Document

    row = db.query(Document).filter(Document.id == uuid.UUID(doc["id"])).one()
    row.company_id = other.id
    db.commit()

    resp = _archive(client, sop_archivist_headers, doc["id"])
    assert resp.status_code == 404, resp.text
