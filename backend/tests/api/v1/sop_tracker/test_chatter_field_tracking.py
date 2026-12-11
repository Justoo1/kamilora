"""Automatic Chatter field tracking on sop_documents / sop_versions.

__chatter_track__ was deliberately left empty on both models ("Odoo had no
tracking"). These tests cover the narrow set of fields now opted in — ones
with no existing sop_notify() at their mutation site, so tracking them adds
a real audit entry instead of duplicating an explicit message.
"""

import uuid


def _create_type(client, headers):
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"TrackType {suffix}", "code_prefix": f"TT-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id):
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"TrackDoc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _tracking_messages(client, headers, res_model, res_id):
    resp = client.get(f"/chatter/{res_model}/{res_id}/messages", headers=headers)
    assert resp.status_code == 200, resp.text
    return [m for m in resp.json() if m["message_type"] == "tracking"]


def _has_tracked_change(tracking, field_name, new_value):
    return any(
        tv["field_name"] == field_name and tv["new_value"] == new_value
        for m in tracking
        for tv in m["tracking_values"]
    )


def test_document_rename_is_tracked(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    new_name = f"Renamed {uuid.uuid4().hex[:6].capitalize()}"

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"name": new_name},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    tracking = _tracking_messages(client, sop_admin_headers, "sop_documents", doc["id"])
    assert _has_tracked_change(tracking, "name", new_name)


def test_document_archive_and_unarchive_are_tracked(
    client, sop_admin_headers, sop_archivist_headers
):
    """active flips No on archive, then Yes only once the owner approves the
    unarchive request (the request itself leaves active=False)."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/archive",
        json={"reason": "no longer needed"},
        headers=sop_archivist_headers,
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive",
        json={"reason": "need it back"},
        headers=sop_archivist_headers,
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/sop_tracker/documents/{doc['id']}/unarchive/approve",
        headers=sop_admin_headers,  # the document owner
    )
    assert r.status_code == 200, r.text

    tracking = _tracking_messages(client, sop_admin_headers, "sop_documents", doc["id"])
    assert _has_tracked_change(tracking, "active", "No")
    assert _has_tracked_change(tracking, "active", "Yes")


def test_document_owner_change_is_not_double_tracked(client, sop_admin_headers):
    """owner_id already gets its own explicit sop_notify() in update_document;
    it must stay out of __chatter_track__ or every transfer would post twice."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])

    tracking = _tracking_messages(client, sop_admin_headers, "sop_documents", doc["id"])
    assert not any(
        tv["field_name"] == "owner_id" for m in tracking for tv in m["tracking_values"]
    )


def test_version_reason_for_change_edit_is_tracked(client, sop_admin_headers):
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
            "reason_for_change": "Initial draft",
        },
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    new_reason = "Clarified step ordering"
    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"reason_for_change": new_reason},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    tracking = _tracking_messages(
        client, sop_admin_headers, "sop_versions", version["id"]
    )
    assert _has_tracked_change(tracking, "reason_for_change", new_reason)


def test_version_content_edit_is_not_tracked(client, sop_admin_headers):
    """The 6 rich-text sections stay out of __chatter_track__ — they're huge
    HTML blobs and already covered by the dedicated revision diff view."""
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
            "reason_for_change": "Initial draft",
        },
        headers=sop_admin_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    version = create_resp.json()

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Step 1. Updated."},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text

    tracking = _tracking_messages(
        client, sop_admin_headers, "sop_versions", version["id"]
    )
    assert not any(
        tv["field_name"] == "content" for m in tracking for tv in m["tracking_values"]
    )
