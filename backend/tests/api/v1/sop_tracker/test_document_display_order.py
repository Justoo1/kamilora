"""Display order (``sequence``) is the SOP administrator's to set — the
Document Admin tier, not only a platform admin (validation TS1-2 / TS3-16:
KamiloraSOPValAdm1 holds Document Admin and could neither see nor set it).
"""

import uuid


def _create_type(client, headers) -> dict:
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Order Type {suffix}", "code_prefix": f"DO-{suffix}"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_document_admin_sets_display_order_on_create_and_edit(
    client, sop_admin_headers
):
    type_row = _create_type(client, sop_admin_headers)

    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Ordered {uuid.uuid4().hex[:6]}", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert r.status_code == 201, r.text
    doc = r.json()

    r = client.post(
        "/sop_tracker/documents/",
        json={
            "name": f"Ordered {uuid.uuid4().hex[:6]}",
            "type_id": type_row["id"],
            "sequence": 3,
        },
        headers=sop_admin_headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["sequence"] == 3

    r = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"sequence": 1},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["sequence"] == 1


def test_document_user_cannot_set_display_order(
    client, sop_admin_headers, sop_user_headers
):
    type_row = _create_type(client, sop_admin_headers)

    r = client.post(
        "/sop_tracker/documents/",
        json={
            "name": f"Ordered {uuid.uuid4().hex[:6]}",
            "type_id": type_row["id"],
            "sequence": 1,
        },
        headers=sop_user_headers,
    )
    assert r.status_code == 403, r.text
