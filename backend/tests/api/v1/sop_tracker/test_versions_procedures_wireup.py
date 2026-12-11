"""Test that create_version copies the previous version's procedure tree."""

import uuid


def _create_type(client, headers):
    suffix = uuid.uuid4().hex[:6]
    resp = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"WireType {suffix}", "code_prefix": f"WT-{suffix}"},
        headers=headers,
    )
    assert resp.status_code == 201
    return resp.json()


def _create_doc(client, headers, type_id):
    resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Wire Doc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert resp.status_code == 201
    return resp.json()


def _valid_content():
    return {
        "content": "Step 1.",
        "definitions": "Defs.",
        "safety": "Safe.",
        "equipment_and_materials": "Stuff.",
        "references": "Refs.",
        "attachments_appendices": "App.",
        "reason_for_change": "Initial.",
    }


def _create_version(client, headers, doc_id):
    resp = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_procedure(
    client, headers, version_id, *, name, parent_id=None, content=None
):
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    if content is not None:
        body["content"] = content
    resp = client.post(
        f"/sop_tracker/versions/{version_id}/procedures/",
        json=body,
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _set_user_pin(client, headers, pin="1234"):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _submit_version(client, headers, version_id, pin="1234"):
    resp = client.post(
        f"/sop_tracker/versions/{version_id}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": pin},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _approve_version(client, headers, version_id, pin="1234"):
    resp = client.post(
        f"/sop_tracker/versions/{version_id}/approve",
        json={"signature_image": "data:image/png;base64,BBBB", "pin": pin},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_create_version_copies_procedure_tree(
    client, sop_admin_headers, sop_super_user_headers
):
    """v1 has a 3-level tree; v2 (created after v1 is approved) inherits the same shape."""
    _set_user_pin(client, sop_admin_headers, pin="1234")
    _set_user_pin(client, sop_super_user_headers, pin="2345")

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    v1 = _create_version(client, sop_admin_headers, doc["id"])

    # Build a tree on v1:
    # root1
    #   ├─ a
    #   │    └─ aa
    #   └─ b
    # root2
    root1 = _create_procedure(
        client, sop_admin_headers, v1["id"], name="root1", content="r1 content"
    )
    _create_procedure(client, sop_admin_headers, v1["id"], name="root2")
    a = _create_procedure(
        client, sop_admin_headers, v1["id"], name="a", parent_id=root1["id"]
    )
    _create_procedure(
        client,
        sop_admin_headers,
        v1["id"],
        name="aa",
        parent_id=a["id"],
        content="leaf content",
    )
    _create_procedure(
        client, sop_admin_headers, v1["id"], name="b", parent_id=root1["id"]
    )

    # Approve v1 so doc.can_modify flips back to True
    _submit_version(client, sop_admin_headers, v1["id"], pin="1234")
    _approve_version(client, sop_super_user_headers, v1["id"], pin="2345")

    # Now create v2 — the wire-up should clone v1's tree.
    v2 = _create_version(client, sop_admin_headers, doc["id"])

    v2_tree = client.get(
        f"/sop_tracker/versions/{v2['id']}/procedures/",
        headers=sop_admin_headers,
    ).json()

    # Assert shape: 2 roots
    assert len(v2_tree) == 2
    names_at_root = sorted(node["name"] for node in v2_tree)
    assert names_at_root == ["root1", "root2"]

    v2_root1 = next(n for n in v2_tree if n["name"] == "root1")
    assert sorted(child["name"] for child in v2_root1["children"]) == ["a", "b"]

    v2_a = next(c for c in v2_root1["children"] if c["name"] == "a")
    assert len(v2_a["children"]) == 1
    assert v2_a["children"][0]["name"] == "aa"
    assert v2_a["children"][0]["content"] == "leaf content"
    assert v2_a["children"][0]["depth"] == 2

    # Distinct ids — these are clones, not the originals.
    v1_tree = client.get(
        f"/sop_tracker/versions/{v1['id']}/procedures/",
        headers=sop_admin_headers,
    ).json()
    v1_ids = (
        {n["id"] for n in v1_tree}
        | {c["id"] for n in v1_tree for c in n["children"]}
        | {gc["id"] for n in v1_tree for c in n["children"] for gc in c["children"]}
    )
    v2_ids = (
        {n["id"] for n in v2_tree}
        | {c["id"] for n in v2_tree for c in n["children"]}
        | {gc["id"] for n in v2_tree for c in n["children"] for gc in c["children"]}
    )
    assert v1_ids.isdisjoint(v2_ids)


def test_create_version_with_no_previous_version_copies_nothing(
    client, sop_admin_headers
):
    """The first version of a document gets no procedures (nothing to copy)."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    v1 = _create_version(client, sop_admin_headers, doc["id"])
    tree = client.get(
        f"/sop_tracker/versions/{v1['id']}/procedures/",
        headers=sop_admin_headers,
    ).json()
    assert tree == []
