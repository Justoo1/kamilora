import uuid


def _create_type(client, headers) -> dict:
    suffix = uuid.uuid4().hex[:6]
    resp = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"ProcType {suffix}", "code_prefix": f"PT-{suffix}"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_doc(client, headers, type_id, name=None) -> dict:
    if name is None:
        name = f"ProcDoc {uuid.uuid4().hex[:6]}"
    resp = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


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


def _create_version(client, headers, document_id) -> dict:
    resp = client.post(
        f"/sop_tracker/documents/{document_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_procedure(
    client,
    headers,
    version_id,
    *,
    name="P",
    parent_id=None,
    sequence=None,
    content=None,
) -> dict:
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    if sequence is not None:
        body["sequence"] = sequence
    if content is not None:
        body["content"] = content
    resp = client.post(
        f"/sop_tracker/versions/{version_id}/procedures/",
        json=body,
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _build_other_tenant_admin(client, db):
    """Build a fresh tenant Company + sop_admin user for cross-tenant tests."""
    from api.v1.company.models import Company
    from api.v1.users.models import User
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_sop_admin_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = other_company.id

    user.is_admin = True
    db.commit()
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, user, {"Authorization": f"Bearer {token}"}


def _find_node(tree, node_id):
    """Recursively find a node by id within a tree (list of dicts)."""
    for n in tree:
        if n["id"] == node_id:
            return n
        found = _find_node(n.get("children", []), node_id)
        if found is not None:
            return found
    return None


def test_move_to_different_parent_updates_depths(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    a = _create_procedure(
        client, sop_admin_headers, version["id"], name="a", parent_id=root["id"]
    )
    aa = _create_procedure(
        client, sop_admin_headers, version["id"], name="aa", parent_id=a["id"]
    )
    b = _create_procedure(
        client, sop_admin_headers, version["id"], name="b", parent_id=root["id"]
    )

    resp = client.post(
        f"/sop_tracker/procedures/{a['id']}/move",
        json={"new_parent_id": b["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    moved = resp.json()
    assert moved["parent_id"] == b["id"]
    assert moved["depth"] == 2

    tree_resp = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        headers=sop_admin_headers,
    )
    tree = tree_resp.json()
    aa_node = _find_node(tree, aa["id"])
    assert aa_node is not None
    assert aa_node["depth"] == 3


def test_move_within_parent_reorders_sequence(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    s0 = _create_procedure(
        client, sop_admin_headers, version["id"], name="s0", parent_id=root["id"]
    )
    s1 = _create_procedure(
        client, sop_admin_headers, version["id"], name="s1", parent_id=root["id"]
    )
    assert s0["sequence"] == 0
    assert s1["sequence"] == 1

    resp = client.post(
        f"/sop_tracker/procedures/{s1['id']}/move",
        json={"new_parent_id": root["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["sequence"] == 0


def test_move_to_root(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    a = _create_procedure(
        client, sop_admin_headers, version["id"], name="a", parent_id=root["id"]
    )
    aa = _create_procedure(
        client, sop_admin_headers, version["id"], name="aa", parent_id=a["id"]
    )

    resp = client.post(
        f"/sop_tracker/procedures/{aa['id']}/move",
        json={"new_parent_id": None, "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parent_id"] is None
    assert body["depth"] == 0


def test_move_cycle_rejected_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    child = _create_procedure(
        client, sop_admin_headers, version["id"], name="child", parent_id=root["id"]
    )

    resp = client.post(
        f"/sop_tracker/procedures/{root['id']}/move",
        json={"new_parent_id": child["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    msg = resp.json()["message"]
    assert "under itself" in msg or "descendants" in msg


def test_move_self_under_self_rejected_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    proc = _create_procedure(client, sop_admin_headers, version["id"], name="self")

    resp = client.post(
        f"/sop_tracker/procedures/{proc['id']}/move",
        json={"new_parent_id": proc["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_move_depth_overflow_rejected_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    # 3-level subtree: sub_root (will be moved) → a → aa  (depths 0,1,2)
    sub_root = _create_procedure(
        client, sop_admin_headers, version["id"], name="sub_root"
    )
    a = _create_procedure(
        client,
        sop_admin_headers,
        version["id"],
        name="a",
        parent_id=sub_root["id"],
    )
    _create_procedure(
        client, sop_admin_headers, version["id"], name="aa", parent_id=a["id"]
    )

    # Separate depth-3 target: t0 → t1 → t2 → t3
    t0 = _create_procedure(client, sop_admin_headers, version["id"], name="t0")
    t1 = _create_procedure(
        client, sop_admin_headers, version["id"], name="t1", parent_id=t0["id"]
    )
    t2 = _create_procedure(
        client, sop_admin_headers, version["id"], name="t2", parent_id=t1["id"]
    )
    t3 = _create_procedure(
        client, sop_admin_headers, version["id"], name="t3", parent_id=t2["id"]
    )
    assert t3["depth"] == 3

    resp = client.post(
        f"/sop_tracker/procedures/{sub_root['id']}/move",
        json={"new_parent_id": t3["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "depth" in resp.json()["message"].lower()


def test_move_cross_version_rejected_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc_a = _create_doc(client, sop_admin_headers, type_row["id"])
    doc_b = _create_doc(client, sop_admin_headers, type_row["id"])
    version_a = _create_version(client, sop_admin_headers, doc_a["id"])
    version_b = _create_version(client, sop_admin_headers, doc_b["id"])

    proc_a = _create_procedure(client, sop_admin_headers, version_a["id"], name="a")
    proc_b = _create_procedure(client, sop_admin_headers, version_b["id"], name="b")

    resp = client.post(
        f"/sop_tracker/procedures/{proc_a['id']}/move",
        json={"new_parent_id": proc_b["id"], "new_sequence": 0},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "across versions" in resp.json()["message"]


def test_move_cross_tenant_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    proc = _create_procedure(client, sop_admin_headers, version["id"], name="root")

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)

    resp = client.post(
        f"/sop_tracker/procedures/{proc['id']}/move",
        json={"new_parent_id": None, "new_sequence": 0},
        headers=other_headers,
    )
    assert resp.status_code == 404, resp.text


def test_move_role_matrix_sop_viewer_403(client, sop_admin_headers, sop_viewer_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    proc = _create_procedure(client, sop_admin_headers, version["id"], name="root")

    resp = client.post(
        f"/sop_tracker/procedures/{proc['id']}/move",
        json={"new_parent_id": None, "new_sequence": 0},
        headers=sop_viewer_headers,
    )
    assert resp.status_code == 403, resp.text
