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


def test_create_root(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        json={"name": "Root"},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["depth"] == 0
    assert body["parent_id"] is None
    assert body["sequence"] == 0


def test_create_nested_5_deep(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    parent_id = None
    for expected_depth in range(6):  # 0..5 → six POSTs
        proc = _create_procedure(
            client,
            sop_admin_headers,
            version["id"],
            name=f"L{expected_depth}",
            parent_id=parent_id,
        )
        assert proc["depth"] == expected_depth
        parent_id = proc["id"]


def test_create_depth_6_rejected_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    parent_id = None
    for _ in range(6):
        proc = _create_procedure(
            client, sop_admin_headers, version["id"], parent_id=parent_id
        )
        parent_id = proc["id"]

    resp = client.post(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        json={"name": "Too Deep", "parent_id": parent_id},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "Cannot nest procedure deeper than 5" in resp.json()["message"]


def test_create_with_explicit_sequence(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    for seq in (5, 2, 10):
        _create_procedure(
            client,
            sop_admin_headers,
            version["id"],
            name=f"P{seq}",
            sequence=seq,
        )

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    sequences = [node["sequence"] for node in resp.json()]
    assert sequences == [2, 5, 10]


def test_create_auto_sequence_appends(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    seqs = []
    for i in range(3):
        proc = _create_procedure(client, sop_admin_headers, version["id"], name=f"P{i}")
        seqs.append(proc["sequence"])
    assert seqs == [0, 1, 2]


def test_create_parent_from_different_version_422(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc_a = _create_doc(client, sop_admin_headers, type_row["id"])
    doc_b = _create_doc(client, sop_admin_headers, type_row["id"])
    version_a = _create_version(client, sop_admin_headers, doc_a["id"])
    version_b = _create_version(client, sop_admin_headers, doc_b["id"])

    parent_in_a = _create_procedure(
        client, sop_admin_headers, version_a["id"], name="A-root"
    )

    resp = client.post(
        f"/sop_tracker/versions/{version_b['id']}/procedures/",
        json={"name": "Bad", "parent_id": parent_in_a["id"]},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "different version" in resp.json()["message"]


def test_full_tree_get_shape(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root1 = _create_procedure(client, sop_admin_headers, version["id"], name="root1")
    a = _create_procedure(
        client, sop_admin_headers, version["id"], name="a", parent_id=root1["id"]
    )
    _create_procedure(
        client, sop_admin_headers, version["id"], name="aa", parent_id=a["id"]
    )
    _create_procedure(
        client, sop_admin_headers, version["id"], name="b", parent_id=root1["id"]
    )
    _create_procedure(client, sop_admin_headers, version["id"], name="root2")

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    tree = resp.json()
    assert len(tree) == 2
    # Identify root1 by name regardless of order.
    root1_node = next(n for n in tree if n["name"] == "root1")
    assert len(root1_node["children"]) == 2
    a_node = next(c for c in root1_node["children"] if c["name"] == "a")
    assert len(a_node["children"]) == 1
    assert a_node["children"][0]["name"] == "aa"


def test_cascade_delete_removes_descendants(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    c1 = _create_procedure(
        client, sop_admin_headers, version["id"], name="c1", parent_id=root["id"]
    )
    _create_procedure(
        client, sop_admin_headers, version["id"], name="c2", parent_id=root["id"]
    )
    _create_procedure(
        client, sop_admin_headers, version["id"], name="gc", parent_id=c1["id"]
    )

    resp = client.delete(
        f"/sop_tracker/procedures/{root['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 204, resp.text

    tree_resp = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        headers=sop_admin_headers,
    )
    assert tree_resp.status_code == 200
    assert tree_resp.json() == []


def test_update_procedure_partial(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    proc = _create_procedure(
        client,
        sop_admin_headers,
        version["id"],
        name="Original",
        content="original content",
    )

    resp = client.put(
        f"/sop_tracker/procedures/{proc['id']}",
        json={"name": "Renamed"},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Renamed"
    assert body["content"] == "original content"
    assert body["sequence"] == proc["sequence"]
    assert body["depth"] == proc["depth"]
    assert body["parent_id"] == proc["parent_id"]


def test_update_procedure_cannot_change_parent_via_put(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    root = _create_procedure(client, sop_admin_headers, version["id"], name="root")
    child = _create_procedure(
        client,
        sop_admin_headers,
        version["id"],
        name="child",
        parent_id=root["id"],
    )

    resp = client.put(
        f"/sop_tracker/procedures/{child['id']}",
        json={"parent_id": None, "name": "child renamed"},
        headers=sop_admin_headers,
    )
    # Either Pydantic silently drops parent_id (200) or rejects it (422).
    assert resp.status_code in (200, 422), resp.text
    if resp.status_code == 200:
        assert resp.json()["parent_id"] == child["parent_id"]


def test_cross_tenant_procedure_404(client, db, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    _create_procedure(client, sop_admin_headers, version["id"], name="tenantA root")

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        headers=other_headers,
    )
    assert resp.status_code == 404, resp.text


def test_procedure_crud_role_matrix_sop_viewer_403(
    client, sop_admin_headers, sop_viewer_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{version['id']}/procedures/",
        json={"name": "blocked"},
        headers=sop_viewer_headers,
    )
    assert resp.status_code == 403, resp.text
