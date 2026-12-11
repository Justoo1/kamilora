import pytest


# Transferred from the partner_tags module → tags now live under /partners/tags.
def test_create_tag_happy_path(client, partners_editor_headers):
    r = client.post(
        "/partners/tags",
        json={"name": "VIP", "color": "#22c55e"},
        headers=partners_editor_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "VIP"
    assert body["color"] == "#22c55e"
    assert body["partner_count"] == 0


def test_create_tag_duplicate_name(client, partners_editor_headers):
    client.post("/partners/tags", json={"name": "Dup"}, headers=partners_editor_headers)
    r = client.post(
        "/partners/tags", json={"name": "Dup"}, headers=partners_editor_headers
    )
    assert r.status_code == 409


def test_create_tag_invalid_color(client, partners_editor_headers):
    r = client.post(
        "/partners/tags",
        json={"name": "BadColor", "color": "red"},
        headers=partners_editor_headers,
    )
    assert r.status_code == 422


def test_list_tags_with_search(client, partners_editor_headers):
    for n in ["Alpha", "Beta", "Gamma"]:
        client.post("/partners/tags", json={"name": n}, headers=partners_editor_headers)
    r = client.get("/partners/tags?q=al", headers=partners_editor_headers)
    names = [t["name"] for t in r.json()]
    assert names == ["Alpha"]


def test_update_tag(client, partners_editor_headers):
    created = client.post(
        "/partners/tags", json={"name": "Old"}, headers=partners_editor_headers
    ).json()
    r = client.put(
        f"/partners/tags/{created['id']}",
        json={"name": "New", "color": "#000000"},
        headers=partners_editor_headers,
    )
    assert r.status_code == 200
    assert r.json()["name"] == "New"


def test_delete_tag_removes_links(client, partners_admin_headers, db):
    # Tag delete now requires the ``delete`` verb (Partner Tag Admin);
    # the old endpoint was guarded by the ``update`` verb so any editor
    # could delete, which was a leftover of the single-app permission shape.
    from api.v1.partners.models import PartnerTagLink

    tag = client.post(
        "/partners/tags", json={"name": "ToDelete"}, headers=partners_admin_headers
    ).json()
    p = client.post(
        "/partners/",
        json={"partner_type": "individual", "name": "P"},
        headers=partners_admin_headers,
    ).json()
    client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [tag["id"]]},
        headers=partners_admin_headers,
    )
    r = client.delete(f"/partners/tags/{tag['id']}", headers=partners_admin_headers)
    assert r.status_code == 204
    remaining = (
        db.query(PartnerTagLink).filter(PartnerTagLink.tag_id == tag["id"]).count()
    )
    assert remaining == 0


def test_viewer_cannot_create_tag(client, partners_viewer_headers):
    r = client.post(
        "/partners/tags", json={"name": "X"}, headers=partners_viewer_headers
    )
    assert r.status_code == 403


def test_viewer_can_list_tags(client, partners_viewer_headers, partners_editor_headers):
    client.post("/partners/tags", json={"name": "Y"}, headers=partners_editor_headers)
    r = client.get("/partners/tags", headers=partners_viewer_headers)
    assert r.status_code == 200


# ── Contacts rights alone (2026-10-21) ───────────────────────────────────────


@pytest.fixture
def contact_manager_only_headers(client, db, seeded_company):
    """A Contact Manager with no Partner Tag group — the case the paired
    fixtures above never covered."""
    from tests.api.v1.partners.conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("partners", "Contact Manager")]
    )
    return _login(client, creds)


def test_a_contact_manager_can_pick_and_attach_tags_without_a_tag_group(
    client, partners_editor_headers, contact_manager_only_headers
):
    """The partner form lists the tags to pick from; a Contact Manager got a
    403 and an empty list, so could attach nothing."""
    tag = client.post(
        "/partners/tags", json={"name": "Sponsor"}, headers=partners_editor_headers
    ).json()

    listed = client.get("/partners/tags", headers=contact_manager_only_headers)
    assert listed.status_code == 200, listed.text
    assert tag["id"] in {t["id"] for t in listed.json()}

    partner = client.post(
        "/partners/",
        json={"partner_type": "individual", "name": "Dana"},
        headers=contact_manager_only_headers,
    ).json()
    attached = client.post(
        f"/partners/{partner['id']}/tags",
        json={"tag_ids": [tag["id"]]},
        headers=contact_manager_only_headers,
    )
    assert attached.status_code == 200, attached.text


def test_managing_tags_still_needs_a_tag_group(
    client, partners_editor_headers, contact_manager_only_headers
):
    tag = client.post(
        "/partners/tags", json={"name": "Vendor A"}, headers=partners_editor_headers
    ).json()
    h = contact_manager_only_headers
    assert (
        client.post("/partners/tags", json={"name": "New"}, headers=h).status_code
        == 403
    )
    assert (
        client.put(
            f"/partners/tags/{tag['id']}", json={"name": "B"}, headers=h
        ).status_code
        == 403
    )
    assert client.delete(f"/partners/tags/{tag['id']}", headers=h).status_code == 403


def test_no_contacts_right_reads_no_tags(client, db, seeded_company):
    from tests.api.v1.partners.conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    assert (
        client.get("/partners/tags", headers=_login(client, creds)).status_code == 403
    )
