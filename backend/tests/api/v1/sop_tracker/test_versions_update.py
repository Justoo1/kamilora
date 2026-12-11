import uuid


def _new_type_payload(prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {"name": f"Doc Type {suffix}", "code_prefix": f"{prefix}-{suffix}"}


def _create_type(client, headers) -> dict:
    r = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()


def _create_doc(client, headers, type_id: str) -> dict:
    r = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Doc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1.",
        "definitions": "Defs.",
        "safety": "PPE.",
        "equipment_and_materials": "Gloves.",
        "references": "ISO.",
        "attachments_appendices": "None.",
        "reason_for_change": "Initial draft.",
    }


def _create_version(client, headers, doc_id: str) -> dict:
    r = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _set_pin(client, headers, pin="1234"):
    r = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert r.status_code in (200, 204), r.text


def test_update_draft_content_as_owner(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Updated step 1.", "safety": "New PPE."},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content"] == "Updated step 1."
    assert body["safety"] == "New PPE."
    # Untouched fields preserved.
    assert body["definitions"] == "Defs."


def test_version_user_can_edit_own_draft(client, sop_admin_headers, sop_user_headers):
    """Author=edit merge: a plain Document User who authored a draft can also
    EDIT it — authoring and editing share the `submit` gate."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_user_headers, doc["id"])  # Uma authors

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Edited by the author."},
        headers=sop_user_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["content"] == "Edited by the author."


def test_update_in_edit_mode(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    enter = client.post(
        f"/sop_tracker/versions/{version['id']}/enter_edit", headers=sop_admin_headers
    )
    assert enter.status_code == 200, enter.text

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Edited in edit mode."},
        headers=sop_admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["content"] == "Edited in edit mode."


def test_update_blocked_in_inqueue(client, sop_admin_headers):
    _set_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Too late."},
        headers=sop_admin_headers,
    )
    assert r.status_code == 409, r.text
    assert "Cannot edit version content in state 'inqueue'" in r.json()["message"]


def test_update_non_owner_forbidden(client, db, seeded_company, sop_admin_headers):
    """A non-owner who HOLDS the authoring permission (a Document User, who has
    `submit`) is still rejected by the owner-guard — proving the ownership rule,
    not just the gate."""
    from tests.api.v1.sop_tracker.conftest import _login, _make_sop_user

    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    other = _login(
        client,
        _make_sop_user(
            client,
            db,
            seeded_company,
            fixture_slug="vmgr",
            groups=[("sop_tracker", "Document User")],
        ),
    )

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Not mine."},
        headers=other,
    )
    assert r.status_code == 403, r.text
    assert r.json()["message"] == "Only the version owner or an admin may edit it"


def test_update_without_authoring_permission_forbidden(
    client, sop_admin_headers, sop_viewer_headers
):
    """A user with no authoring (submit) permission is gated at the door.
    (Author and edit are unified under `submit`; an external reader has none.)"""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    r = client.put(
        f"/sop_tracker/versions/{version['id']}",
        json={"content": "Not mine."},
        headers=sop_viewer_headers,
    )
    assert r.status_code == 403, r.text
