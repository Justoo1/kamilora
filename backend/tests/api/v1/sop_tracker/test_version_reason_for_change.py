"""Validation TS3-3: a revision can't be started, or saved, without a Reason for
Change. The document's first version has nothing to explain a change from,
so it may go without one.
"""

import uuid

from api.v1.sop_tracker.models import Document, SopVersion

CONTENT = {
    "content": "Scope.",
    "definitions": "Defs.",
    "safety": "PPE.",
    "equipment_and_materials": "Gloves.",
    "references": "ISO.",
    "attachments_appendices": "None.",
}


def _doc_with_approved_version(client, db, headers) -> dict:
    suffix = uuid.uuid4().hex[:6]
    type_row = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Type {suffix}", "code_prefix": f"RC-{suffix}"},
        headers=headers,
    ).json()
    doc = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Doc {suffix}", "type_id": type_row["id"]},
        headers=headers,
    ).json()
    first = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/", json=CONTENT, headers=headers
    )
    assert first.status_code == 201, first.text
    # Straight to approved: the sign/approve flow isn't what is under test.
    db.query(SopVersion).filter(SopVersion.id == first.json()["id"]).update(
        {"state": "approved"}
    )
    db.query(Document).filter(Document.id == doc["id"]).update({"can_modify": True})
    db.commit()
    return doc


def test_revision_without_reason_is_refused(client, db, sop_admin_headers):
    doc = _doc_with_approved_version(client, db, sop_admin_headers)

    for reason in (None, "", "   "):
        body = dict(CONTENT)
        if reason is not None:
            body["reason_for_change"] = reason
        r = client.post(
            f"/sop_tracker/documents/{doc['id']}/versions/",
            json=body,
            headers=sop_admin_headers,
        )
        assert r.status_code == 422, r.text
        assert r.json()["details"]["fields"] == {
            "reason_for_change": "Reason for Change is required."
        }

    assert db.query(SopVersion).filter(SopVersion.document_id == doc["id"]).count() == 1


def test_revision_with_reason_is_created_trimmed(client, db, sop_admin_headers):
    doc = _doc_with_approved_version(client, db, sop_admin_headers)

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={**CONTENT, "reason_for_change": "  VAL - update scope  "},
        headers=sop_admin_headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["reason_for_change"] == "VAL - update scope"


def test_revision_reason_cannot_be_cleared(client, db, sop_admin_headers):
    doc = _doc_with_approved_version(client, db, sop_admin_headers)
    revision = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json={**CONTENT, "reason_for_change": "VAL - update scope"},
        headers=sop_admin_headers,
    ).json()

    r = client.put(
        f"/sop_tracker/versions/{revision['id']}",
        json={"reason_for_change": " "},
        headers=sop_admin_headers,
    )
    assert r.status_code == 422, r.text
    assert r.json()["details"]["fields"] == {
        "reason_for_change": "Reason for Change is required."
    }


def test_first_version_needs_no_reason(client, sop_admin_headers):
    suffix = uuid.uuid4().hex[:6]
    type_row = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Type {suffix}", "code_prefix": f"RF-{suffix}"},
        headers=sop_admin_headers,
    ).json()
    doc = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Doc {suffix}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    ).json()

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        json=CONTENT,
        headers=sop_admin_headers,
    )
    assert r.status_code == 201, r.text

    r = client.put(
        f"/sop_tracker/versions/{r.json()['id']}",
        json={"reason_for_change": ""},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
