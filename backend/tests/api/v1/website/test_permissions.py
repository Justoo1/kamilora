"""Who may do what. A Viewer reads; a User writes drafts; a Manager
publishes, deletes and configures; another company's records are not found."""

import uuid

from .conftest import block, get, make_user, pages_by_slug, post, put

READS = (
    "/site",
    "/dashboard",
    "/pages",
    "/media",
    "/posts",
    "/events",
    "/forms",
    "/submissions",
    "/nav",
    "/domains",
    "/redirects",
    "/preview",
    "/sources",
)


def test_outsider_is_refused_everywhere(client, outsider, site):
    for path in READS:
        r = client.get(f"/website{path}", headers=outsider["headers"])
        assert r.status_code == 403, path


def test_signed_out_is_refused(client, site):
    assert client.get("/website/pages").status_code == 401


def test_viewer_reads_and_writes_nothing(client, viewer, site):
    h = viewer["headers"]
    page = pages_by_slug(client, h)["about"]
    assert get(client, h, "/dashboard")["exists"] is True
    content = f"/website/pages/{page['id']}/content"
    for method, url, body in (
        ("post", "/website/pages", {"title": "X"}),
        ("put", content, {"content": []}),
        ("patch", "/website/site", {"name": "X"}),
        ("post", "/website/posts", {"title": "X"}),
        ("put", "/website/nav/header", {"items": []}),
    ):
        r = getattr(client, method)(url, headers=h, json=body)
        assert r.status_code == 403, url


def test_editor_drafts_but_does_not_publish_delete_or_configure(
    client, editor, manager, site
):
    h, mh = editor["headers"], manager["headers"]
    page = post(client, h, "/pages", {"title": "Fees"})
    url = f"/website/pages/{page['id']}"
    put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="Fees")]},
    )
    assert client.post(f"{url}/publish", headers=h).status_code == 403
    assert client.delete(url, headers=h).status_code == 403
    for method, path, body in (
        ("patch", "/website/site", {"name": "X"}),
        ("post", "/website/site/publish", {"is_published": True}),
        ("post", "/website/domains", {"kind": "custom", "value": "x.example.org"}),
        ("post", "/website/redirects", {"from_path": "/a", "to_path": "/b"}),
    ):
        r = getattr(client, method)(path, headers=h, json=body)
        assert r.status_code == 403, path

    # Renaming a draft's address is editing; a public page's is publishing.
    r = client.patch(url, headers=h, json={"slug": "school-fees"})
    assert r.status_code == 200
    post(client, mh, f"/pages/{page['id']}/publish")
    assert client.patch(url, headers=h, json={"slug": "fees-2"}).status_code == 403
    r = client.patch(url, headers=h, json={"title": "Fees and charges"})
    assert r.status_code == 200

    made = post(client, h, "/posts", {"title": "News", "body": "<p>x</p>"})
    post_url = f"/website/posts/{made['id']}"
    assert client.post(f"{post_url}/publish", headers=h, json={}).status_code == 403
    post(client, mh, f"/posts/{made['id']}/publish", {})
    # A public post is changed by someone who may publish.
    r = client.patch(post_url, headers=h, json={"title": "Changed"})
    assert r.status_code == 403

    event = {"title": "Open day", "start_date": "2030-01-01"}
    r = client.post("/website/events", headers=h, json={**event, "is_published": True})
    assert r.status_code == 422
    made = post(client, h, "/events", event)
    event_url = f"/website/events/{made['id']}"
    go_live = {"is_published": True}
    assert client.patch(event_url, headers=h, json=go_live).status_code == 422
    assert client.patch(event_url, headers=mh, json=go_live).status_code == 200
    r = client.patch(event_url, headers=h, json={"title": "Changed"})
    assert r.status_code == 403


def test_another_companys_records_are_not_found(client, manager, site, db):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name="Other School")
    db.add(other)
    db.commit()
    stranger = make_user(db, other, "Website Manager")["headers"]
    post(client, stranger, "/site", {"with_starter_pages": False})
    page = pages_by_slug(client, manager["headers"])["about"]
    form = get(client, manager["headers"], "/forms")["items"][0]
    page_url = f"/website/pages/{page['id']}"
    assert client.get(page_url, headers=stranger).status_code == 404
    assert client.delete(page_url, headers=stranger).status_code == 404
    r = client.get(f"/website/forms/{form['id']}", headers=stranger)
    assert r.status_code == 404
    assert get(client, stranger, "/pages")["total"] == 0
    # Nor can their pages point at this company's form.
    mine = post(client, stranger, "/pages", {"title": "Mine"})
    r = client.put(
        f"/website/pages/{mine['id']}/content",
        headers=stranger,
        json={"content": [block("form", form_id=form["id"])]},
    )
    assert r.status_code == 422
