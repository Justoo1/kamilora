"""Tag configuration: Document Managers only, names unique, in-use tags kept."""

import uuid

from .conftest import BASE, upload


def _category(client, user, name=None):
    return client.post(
        f"{BASE}/tag-categories",
        json={"name": name or f"Cat {uuid.uuid4().hex[:6]}"},
        headers=user["headers"],
    )


def test_only_a_document_manager_configures_tags(client, make_user, manager):
    reader = make_user()
    assert _category(client, reader).status_code == 403
    assert _category(client, manager).status_code == 201


def test_tag_names_are_unique_within_a_category(client, manager):
    category = _category(client, manager).json()
    first = client.post(
        f"{BASE}/tags",
        json={"category_id": category["id"], "name": "Final", "color": 3},
        headers=manager["headers"],
    )
    assert first.status_code == 201
    clash = client.post(
        f"{BASE}/tags",
        json={"category_id": category["id"], "name": " final "},
        headers=manager["headers"],
    )
    assert clash.status_code == 409
    bad_colour = client.post(
        f"{BASE}/tags",
        json={"category_id": category["id"], "name": "Draft", "color": 12},
        headers=manager["headers"],
    )
    assert bad_colour.status_code == 422


def test_a_tag_in_use_cannot_be_deleted(client, make_folder, manager):
    category = _category(client, manager).json()
    tag = client.post(
        f"{BASE}/tags",
        json={"category_id": category["id"], "name": "Signed"},
        headers=manager["headers"],
    ).json()
    folder = make_folder()
    upload(client, manager["headers"], folder["id"], tag_ids=[tag["id"]])

    refused = client.delete(f"{BASE}/tags/{tag['id']}", headers=manager["headers"])
    assert refused.status_code == 409
    assert "used by 1 document" in refused.json()["message"]
    assert (
        client.delete(
            f"{BASE}/tag-categories/{category['id']}", headers=manager["headers"]
        ).status_code
        == 409
    )
