import uuid


def _payload() -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {"name": f"Perm Type {suffix}", "code_prefix": f"PT-{suffix}"}


def test_sop_user_cannot_create(client, sop_user_headers):
    response = client.post(
        "/sop_tracker/document_types/", json=_payload(), headers=sop_user_headers
    )
    assert response.status_code == 403, response.text


def test_sop_admin_can_manage_types(client, sop_admin_headers):
    create = client.post(
        "/sop_tracker/document_types/", json=_payload(), headers=sop_admin_headers
    )
    assert create.status_code == 201, create.text
    type_id = create.json()["id"]

    update = client.put(
        f"/sop_tracker/document_types/{type_id}",
        json={"is_internal": True},
        headers=sop_admin_headers,
    )
    assert update.status_code == 200, update.text
    assert update.json()["is_internal"] is True


def test_sop_super_user_can_delete(client, sop_super_user_headers):
    create = client.post(
        "/sop_tracker/document_types/", json=_payload(), headers=sop_super_user_headers
    )
    assert create.status_code == 201, create.text
    type_id = create.json()["id"]

    response = client.delete(
        f"/sop_tracker/document_types/{type_id}", headers=sop_super_user_headers
    )
    assert response.status_code == 204, response.text


def test_sop_admin_can_delete(client, sop_admin_headers):
    # Document types are gated by the single ``configure`` verb, which the
    # Document Admin tier carries directly — no separate configuration group
    # needed, which is the whole point of the collapse.
    create = client.post(
        "/sop_tracker/document_types/", json=_payload(), headers=sop_admin_headers
    )
    assert create.status_code == 201, create.text
    type_id = create.json()["id"]

    response = client.delete(
        f"/sop_tracker/document_types/{type_id}", headers=sop_admin_headers
    )
    assert response.status_code == 204, response.text


def test_unauthenticated_blocked(client):
    response = client.post("/sop_tracker/document_types/", json=_payload())
    assert response.status_code in (401, 403), response.text
