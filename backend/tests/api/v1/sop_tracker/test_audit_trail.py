"""A document's Audit Trail shows what happened to its revisions.

Submit, signing and approval are posted on the revision's own thread, which no
page shows, so the document's Audit Trail looked empty for a version signed and
approved in Kamilora. The document thread now includes its revisions' threads, each
entry labelled with its revision; every SOP entry is a system entry nobody can
delete (CB-26); a revision event is recorded even when nobody is notified; and
resetting the revision count is recorded with the numbers it replaced.
"""

import uuid

from api.v1.chatter.models import Message
from tests.api.v1.sop_tracker.test_versions_approve import (
    _create_and_submit_version,
    _create_doc,
    _create_type,
    _set_user_pin,
    _submit_payload,
)


def _approved(client, owner_headers, approver_headers):
    _set_user_pin(client, owner_headers)
    _set_user_pin(client, approver_headers)
    type_row = _create_type(client, owner_headers)
    doc = _create_doc(client, owner_headers, type_row["id"])
    version = _create_and_submit_version(client, owner_headers, doc["id"])
    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_submit_payload(),
        headers=approver_headers,
    )
    assert approve.status_code == 200, approve.text
    return doc, approve.json()


def _audit_trail(client, headers, doc_id):
    r = client.get(f"/chatter/sop_documents/{doc_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_document_audit_trail_shows_revision_events(
    client, sop_admin_headers, sop_super_user_headers
):
    doc, version = _approved(client, sop_admin_headers, sop_super_user_headers)

    trail = _audit_trail(client, sop_admin_headers, doc["id"])
    from_revision = [m for m in trail if m["res_model"] == "sop_versions"]
    bodies = " | ".join(m["body"] or "" for m in from_revision)

    assert "submitted for approval" in bodies
    assert "signed as author by" in bodies
    assert "Approved and signed as Rev 1 by" in bodies
    assert "Effective " in bodies
    assert {m["thread_label"] for m in from_revision} == {"Rev 1"}
    assert all(m["res_id"] == version["id"] for m in from_revision)

    count = client.get(
        f"/chatter/sop_documents/{doc['id']}/messages/count",
        headers=sop_admin_headers,
    )
    assert count.status_code == 200, count.text
    assert count.json()["total"] == len(trail)


def test_sop_audit_entries_cannot_be_deleted(
    client, sop_admin_headers, sop_super_user_headers
):
    """Even by the approver who wrote them, an administrator in this module."""
    doc, _ = _approved(client, sop_admin_headers, sop_super_user_headers)
    approved = next(
        m
        for m in _audit_trail(client, sop_admin_headers, doc["id"])
        if "Approved and signed" in (m["body"] or "")
    )
    assert approved["is_system"] is True

    r = client.delete(
        f"/chatter/messages/{approved['id']}", headers=sop_super_user_headers
    )
    assert r.status_code == 422, r.text


def test_revision_event_recorded_when_nobody_is_notified(
    client, db, monkeypatch, sop_admin_headers
):
    """A submit in a company with no SOP Approver still leaves its entry."""
    from api.v1.sop_tracker.services import versions

    monkeypatch.setattr(versions, "_deciders_for", lambda *a, **k: [])
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_and_submit_version(client, sop_admin_headers, doc["id"])

    submitted = (
        db.query(Message)
        .filter(
            Message.res_model == "sop_versions",
            Message.res_id == uuid.UUID(version["id"]),
            Message.body.like("%submitted for approval%"),
        )
        .all()
    )
    assert len(submitted) == 1


def test_reset_revision_count_is_recorded(
    client, sop_admin_headers, sop_super_user_headers
):
    doc, _ = _approved(client, sop_admin_headers, sop_super_user_headers)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/reset-revision-count",
        headers=sop_super_user_headers,
    )
    assert r.status_code == 200, r.text

    reset = [
        m
        for m in _audit_trail(client, sop_admin_headers, doc["id"])
        if (m["body"] or "").startswith("Revision count reset")
    ]
    assert len(reset) == 1
    assert "Before: Rev 1 (Approved, revision count 1)" in reset[0]["body"]
    assert reset[0]["thread_label"] is None
