def _create_company(client, headers, name):
    r = client.post(
        "/partners/",
        json={"partner_type": "company", "name": name},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_individual(client, headers, name, parent_id=None):
    body = {"partner_type": "individual", "name": name}
    if parent_id:
        body["parent_id"] = parent_id
    r = client.post("/partners/", json=body, headers=headers)
    return r


def test_individual_cannot_have_individual_parent(client, partners_admin_headers):
    company = _create_company(client, partners_admin_headers, "Globex")
    a = _create_individual(client, partners_admin_headers, "A", parent_id=company["id"])
    assert a.status_code == 201
    a_id = a.json()["id"]
    # Try to make B a child of A (an individual) — should fail with 422.
    b = _create_individual(client, partners_admin_headers, "B", parent_id=a_id)
    assert b.status_code == 422
    assert "company-type" in b.json()["message"].lower()


def test_company_with_parent_id_rejected(client, partners_admin_headers):
    parent = _create_company(client, partners_admin_headers, "P")
    r = client.post(
        "/partners/",
        json={"partner_type": "company", "name": "Child Co", "parent_id": parent["id"]},
        headers=partners_admin_headers,
    )
    assert r.status_code == 422


def test_type_change_message_says_reassign(client, partners_admin_headers):
    parent = _create_company(client, partners_admin_headers, "Parent")
    _create_individual(client, partners_admin_headers, "Kid", parent_id=parent["id"])
    r = client.put(
        f"/partners/{parent['id']}",
        json={"partner_type": "individual"},
        headers=partners_admin_headers,
    )
    assert r.status_code == 409
    msg = r.json()["message"]
    assert "Reassign 1 child contact" in msg
    assert "individual" in msg


def test_detail_includes_children_count_and_caps_array(client, partners_admin_headers):
    company = _create_company(client, partners_admin_headers, "BigCo")
    for n in range(25):
        _create_individual(
            client, partners_admin_headers, f"K{n:02d}", parent_id=company["id"]
        )
    r = client.get(f"/partners/{company['id']}", headers=partners_admin_headers)
    body = r.json()
    assert body["children_count"] == 25
    assert len(body["children"]) == 20


def test_get_children_happy_path(client, partners_admin_headers):
    parent = _create_company(client, partners_admin_headers, "ParentX")
    for n in range(3):
        _create_individual(
            client, partners_admin_headers, f"Kid {n}", parent_id=parent["id"]
        )
    r = client.get(f"/partners/{parent['id']}/children", headers=partners_admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 3
    keys = {"id", "name", "job_position", "email", "phone", "mobile", "is_active"}
    assert keys.issubset(body[0].keys())


def test_get_children_404_for_missing(client, partners_admin_headers):
    import uuid

    r = client.get(f"/partners/{uuid.uuid4()}/children", headers=partners_admin_headers)
    assert r.status_code == 404


def test_get_children_422_when_partner_is_individual(client, partners_admin_headers):
    parent = _create_company(client, partners_admin_headers, "PCo")
    kid = _create_individual(
        client, partners_admin_headers, "K", parent_id=parent["id"]
    ).json()
    r = client.get(f"/partners/{kid['id']}/children", headers=partners_admin_headers)
    assert r.status_code == 422


def test_get_children_excludes_inactive_by_default(client, partners_admin_headers):
    parent = _create_company(client, partners_admin_headers, "PInactive")
    a = _create_individual(
        client, partners_admin_headers, "A", parent_id=parent["id"]
    ).json()
    _create_individual(client, partners_admin_headers, "B", parent_id=parent["id"])
    client.delete(f"/partners/{a['id']}", headers=partners_admin_headers)

    r = client.get(f"/partners/{parent['id']}/children", headers=partners_admin_headers)
    assert {c["name"] for c in r.json()} == {"B"}

    r2 = client.get(
        f"/partners/{parent['id']}/children?include_inactive=true",
        headers=partners_admin_headers,
    )
    assert {c["name"] for c in r2.json()} == {"A", "B"}
