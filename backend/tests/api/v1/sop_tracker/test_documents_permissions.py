import uuid


def _new_type_payload() -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"DT-{suffix}",
    }


def _create_type(client, headers) -> dict:
    response = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_document(client, headers, type_id: str, name: str = "Doc") -> dict:
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_sop_user_can_create_document(client, sop_admin_headers, sop_user_headers):
    """Document User authors documents — no admin tier required.

    It used to be read-only, which meant an everyday user could not start an
    SOP at all. Odoo's SOP User creates and writes; only delete is withheld.
    """
    type_row = _create_type(client, sop_admin_headers)
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "Yes", "type_id": type_row["id"]},
        headers=sop_user_headers,
    )
    assert response.status_code == 201, response.text


def test_sop_user_cannot_delete_document(client, sop_admin_headers, sop_user_headers):
    """The one thing the base tier is still refused. Archiving is the
    Archivist's path; destroying the record is admin-only."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_document(client, sop_admin_headers, type_row["id"])
    response = client.delete(
        f"/sop_tracker/documents/{doc['id']}", headers=sop_user_headers
    )
    assert response.status_code == 403, response.text


def test_sop_admin_can_create_document(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": "Created", "type_id": type_row["id"]},
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text


def test_sop_user_can_read_documents(client, sop_admin_headers, sop_user_headers):
    type_row = _create_type(client, sop_admin_headers)
    _create_document(client, sop_admin_headers, type_row["id"])
    response = client.get("/sop_tracker/documents/", headers=sop_user_headers)
    assert response.status_code == 200, response.text


def test_sop_user_can_update(client, sop_admin_headers, sop_user_headers):
    """Authoring implies editing — a Document User holds `update`."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_document(client, sop_admin_headers, type_row["id"])
    response = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"name": f"Renamed {uuid.uuid4().hex[:6].capitalize()}"},
        headers=sop_user_headers,
    )
    assert response.status_code == 200, response.text


def test_sop_admin_can_update(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_document(client, sop_admin_headers, type_row["id"])
    # Pre-capitalise the hex suffix so the title-case normaliser (SOP-103) is a
    # no-op on this rename and the equality assertion below stays meaningful.
    new_name = f"Renamed {uuid.uuid4().hex[:6].capitalize()}"
    response = client.put(
        f"/sop_tracker/documents/{doc['id']}",
        json={"name": new_name},
        headers=sop_admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == new_name
