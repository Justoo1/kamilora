"""Pages: drafts, block validation, publishing, versions, addresses."""

import uuid

from .conftest import (
    block,
    delete,
    get,
    message,
    pages_by_slug,
    patch,
    post,
    put,
    thread,
    upload,
)


def _new_page(client, h, title="Fees", **extra):
    return post(client, h, "/pages", {"title": title, **extra})


def test_create_page_makes_a_free_address(client, manager, site):
    h = manager["headers"]
    first = _new_page(client, h, "Our Staff & Board")
    assert first["slug"] == "our-staff-board" and first["path"] == "/our-staff-board"
    assert first["status"] == "draft" and first["is_home"] is False
    second = _new_page(client, h, "Our staff board")
    assert second["slug"] == "our-staff-board-2"
    assert "Page created" in thread(client, h, "web_pages", first["id"])


def test_typed_address_taken_or_reserved_is_refused(client, manager, site):
    h = manager["headers"]
    r = client.post("/website/pages", headers=h, json={"title": "X", "slug": "about"})
    assert r.status_code == 422 and "already has the address 'about'" in message(
        r.json()
    )
    r = client.post("/website/pages", headers=h, json={"title": "X", "slug": "news"})
    assert r.status_code == 422 and "used by the site itself" in message(r.json())
    r = client.post(
        "/website/pages", headers=h, json={"title": "X", "slug": "Bad Slug!"}
    )
    assert r.status_code == 422
    # A title that would make a reserved address gets another one.
    assert _new_page(client, h, "News")["slug"] != "news"


def test_first_page_of_an_empty_site_is_home(client, manager, bare_site):
    h = manager["headers"]
    assert _new_page(client, h, "Welcome")["is_home"] is True
    assert _new_page(client, h, "Second")["is_home"] is False


def test_templates_and_copy(client, manager, site):
    h = manager["headers"]
    keys = [t["key"] for t in get(client, h, "/pages/templates")]
    assert "blank" in keys and "faq" in keys
    faq = _new_page(client, h, "Questions", template="faq")
    assert [b["type"] for b in faq["draft_content"]] == ["faq"]
    r = client.post(
        "/website/pages", headers=h, json={"title": "X", "template": "nope"}
    )
    assert r.status_code == 422
    copy = _new_page(client, h, "Questions again", copy_of=faq["id"])
    assert [b["type"] for b in copy["draft_content"]] == ["faq"]
    assert copy["draft_content"][0]["id"] != faq["draft_content"][0]["id"]


def test_save_draft_cleans_text_and_rich_text(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    out = put(
        client, h, f"/pages/{page['id']}/content",
        {
            "content": [
                block("hero", heading="  School fees ", text="   "),
                block(
                    "rich_text",
                    html='<p onclick="x()">Pay by <script>alert(1)</script>'
                    '<a href="javascript:evil()">bank</a> or <a href="/contact">ask</a></p>',
                ),
                block("video", url="https://youtu.be/dQw4w9WgXcQ"),
            ]
        },
    )  # fmt: skip
    hero, text, video = out["draft_content"]
    assert hero["heading"] == "School fees" and hero["text"] is None
    assert "script" not in text["html"] and "onclick" not in text["html"]
    assert "javascript" not in text["html"] and 'href="/contact"' in text["html"]
    assert (video["provider"], video["video_id"]) == ("youtube", "dQw4w9WgXcQ")
    assert out["has_unpublished_changes"] is True and out["block_count"] == 3


def test_bad_blocks_are_refused(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    url = f"/website/pages/{page['id']}/content"
    bad = [
        [block("hero", heading="  ")],
        [block("hero", heading="Hi", primary={"label": "Go", "href": "javascript:1"})],
        [block("nonsense")],
        [block("hero", heading="Hi", extra_field=1)],
        [block("video", url="https://example.org/film")],
        [block("map", latitude=120, longitude=0)],
        [block("hero", heading="Hi", section={"background": "image"})],
        [
            {"id": "same-id-123", "type": "spacer"},
            {"id": "same-id-123", "type": "spacer"},
        ],
    ]
    for content in bad:
        r = client.put(url, headers=h, json={"content": content})
        assert r.status_code == 422, content
    assert get(client, h, f"/pages/{page['id']}")["draft_content"] == []


def test_blocks_must_point_at_real_files_forms_and_sources(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    url = f"/website/pages/{page['id']}/content"
    r = client.put(
        url, headers=h, json={"content": [block("image", media_id=str(uuid.uuid4()))]}
    )
    assert r.status_code == 422 and "media library" in message(r.json())
    r = client.put(
        url, headers=h, json={"content": [block("form", form_id=str(uuid.uuid4()))]}
    )
    assert r.status_code == 422 and "form on this page no longer exists" in message(
        r.json()
    )
    r = client.put(
        url, headers=h, json={"content": [block("source", source="nobody.nothing")]}
    )
    assert r.status_code == 422 and "not available" in message(r.json())

    media = upload(client, h)
    out = put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [block("image", media_id=media["id"])]},
    )
    assert out["media"][media["id"]]["url"]


def test_publish_keeps_versions_and_says_what_changed(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    r = client.post(f"/website/pages/{page['id']}/publish", headers=h)
    assert r.status_code == 409 and "at least one block" in message(r.json())

    hero = block("hero", heading="Fees")
    put(client, h, f"/pages/{page['id']}/content", {"content": [hero]})
    out = post(client, h, f"/pages/{page['id']}/publish")
    assert out["status"] == "published" and out["has_unpublished_changes"] is False
    assert out["version_count"] == 1

    r = client.post(f"/website/pages/{page['id']}/publish", headers=h)
    assert r.status_code == 409 and "nothing new to publish" in message(r.json())

    facts = block("facts", items=[{"value": "12", "label": "Classes"}])
    out = put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [facts, {**hero, "heading": "School fees"}]},
    )
    assert out["has_unpublished_changes"] is True and out["status"] == "published"
    out = post(client, h, f"/pages/{page['id']}/publish")
    assert out["version_count"] == 2
    trail = thread(client, h, "web_pages", page["id"])
    assert "Published (version 1)." in trail
    assert "Published version 2: added Facts; changed Hero." in trail

    versions = get(client, h, f"/pages/{page['id']}/versions")
    assert [v["number"] for v in versions] == [2, 1]
    first = get(client, h, f"/pages/{page['id']}/versions/{versions[1]['id']}")
    assert [b["type"] for b in first["content"]] == ["hero"]


def test_restore_version_and_discard_draft(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="One")]},
    )
    post(client, h, f"/pages/{page['id']}/publish")
    put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="Two")]},
    )
    post(client, h, f"/pages/{page['id']}/publish")
    v1 = get(client, h, f"/pages/{page['id']}/versions")[1]

    out = post(client, h, f"/pages/{page['id']}/versions/{v1['id']}/restore")
    assert out["draft_content"][0]["heading"] == "One"
    assert out["has_unpublished_changes"] is True and out["status"] == "published"
    assert "Version 1 put back as the draft" in thread(
        client, h, "web_pages", page["id"]
    )

    out = post(client, h, f"/pages/{page['id']}/discard")
    assert out["draft_content"][0]["heading"] == "Two"
    assert out["has_unpublished_changes"] is False

    never = _new_page(client, h, "Never")
    r = client.post(f"/website/pages/{never['id']}/discard", headers=h)
    assert r.status_code == 409


def test_restore_drops_what_no_longer_exists(client, manager, site):
    h = manager["headers"]
    page = _new_page(client, h)
    media = upload(client, h)
    put(
        client, h, f"/pages/{page['id']}/content",
        {"content": [
            block("gallery", items=[{"media_id": media["id"]}]),
            block("image", media_id=media["id"]),
        ]},
    )  # fmt: skip
    post(client, h, f"/pages/{page['id']}/publish")
    put(
        client,
        h,
        f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="New")]},
    )
    post(client, h, f"/pages/{page['id']}/publish")
    delete(client, h, f"/media/{media['id']}")
    v1 = get(client, h, f"/pages/{page['id']}/versions")[1]
    out = post(client, h, f"/pages/{page['id']}/versions/{v1['id']}/restore")
    gallery, image = out["draft_content"]
    assert gallery["items"] == [] and image["media_id"] is None
    # And the restored draft can be published.
    post(client, h, f"/pages/{page['id']}/publish")


def test_someone_elses_save_is_not_overwritten(client, manager, editor, site):
    page = _new_page(client, manager["headers"])
    opened = get(client, editor["headers"], f"/pages/{page['id']}")
    put(
        client, manager["headers"], f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="Manager's")], "base_updated_at": opened["updated_at"]},
    )  # fmt: skip
    r = client.put(
        f"/website/pages/{page['id']}/content", headers=editor["headers"],
        json={"content": [block("hero", heading="Editor's")], "base_updated_at": opened["updated_at"]},
    )  # fmt: skip
    assert r.status_code == 409 and "Someone else has changed this page" in message(
        r.json()
    )
    fresh = get(client, editor["headers"], f"/pages/{page['id']}")
    assert fresh["draft_content"][0]["heading"] == "Manager's"
    put(
        client, editor["headers"], f"/pages/{page['id']}/content",
        {"content": [block("hero", heading="Editor's")], "base_updated_at": fresh["updated_at"]},
    )  # fmt: skip


def test_moving_a_public_page_leaves_a_redirect(client, manager, site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    post(client, h, f"/pages/{about['id']}/publish")
    out = patch(
        client,
        h,
        f"/pages/{about['id']}",
        {"slug": "who-we-are", "title": "Who we are"},
    )
    assert out["path"] == "/who-we-are"
    redirects = get(client, h, "/redirects")["items"]
    assert [(r["from_path"], r["to_path"], r["is_automatic"]) for r in redirects] == [
        ("/about", "/who-we-are", True)
    ]
    trail = thread(client, h, "web_pages", about["id"])
    assert (
        "Address: about → who-we-are" in trail
        and "Title: About us → Who we are" in trail
    )

    # Moving on again: one hop, never two. Moving back: no redirect to itself.
    patch(client, h, f"/pages/{about['id']}", {"slug": "our-story"})
    redirects = {
        r["from_path"]: r["to_path"] for r in get(client, h, "/redirects")["items"]
    }
    assert redirects == {"/about": "/our-story", "/who-we-are": "/our-story"}
    patch(client, h, f"/pages/{about['id']}", {"slug": "about"})
    redirects = {
        r["from_path"]: r["to_path"] for r in get(client, h, "/redirects")["items"]
    }
    assert redirects == {"/who-we-are": "/about", "/our-story": "/about"}


def test_a_draft_page_moves_without_a_redirect(client, manager, site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    patch(client, h, f"/pages/{about['id']}", {"slug": "story"})
    assert get(client, h, "/redirects")["total"] == 0


def test_home_page_rules(client, manager, site):
    h = manager["headers"]
    pages = pages_by_slug(client, h)
    home, about = pages["home"], pages["about"]
    r = client.patch(f"/website/pages/{home['id']}", headers=h, json={"is_home": False})
    assert r.status_code == 422 and "needs a home page" in message(r.json())
    r = client.delete(f"/website/pages/{home['id']}", headers=h)
    assert r.status_code == 409 and "Make another page the home page first" in message(
        r.json()
    )

    out = patch(client, h, f"/pages/{about['id']}", {"is_home": True})
    assert out["is_home"] is True and out["path"] == "/"
    assert get(client, h, f"/pages/{home['id']}")["is_home"] is False
    delete(client, h, f"/pages/{home['id']}")


def test_live_site_home_page_must_be_public(client, manager, live_site):
    h = manager["headers"]
    home = pages_by_slug(client, h)["home"]
    r = client.post(
        f"/website/pages/{home['id']}/unpublish", headers=h, json={"reason": "Rework"}
    )
    assert (
        r.status_code == 409
        and "home page of a site that is switched on" in message(r.json())
    )
    draft = _new_page(client, h, "Draft")
    r = client.patch(f"/website/pages/{draft['id']}", headers=h, json={"is_home": True})
    assert r.status_code == 422 and "Publish this page before" in message(r.json())


def test_unpublish_needs_a_reason_and_is_logged(client, manager, site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    post(client, h, f"/pages/{about['id']}/publish")
    assert (
        client.post(
            f"/website/pages/{about['id']}/unpublish", headers=h, json={"reason": " "}
        ).status_code
        == 422
    )
    out = post(client, h, f"/pages/{about['id']}/unpublish", {"reason": "Out of date"})
    assert out["status"] == "draft"
    assert "Taken off the site. Reason: Out of date" in thread(
        client, h, "web_pages", about["id"]
    )
    r = client.post(
        f"/website/pages/{about['id']}/unpublish", headers=h, json={"reason": "Again"}
    )
    assert r.status_code == 409


def test_list_search_filter_sort_and_bulk_delete(client, manager, site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    post(client, h, f"/pages/{about['id']}/publish")
    assert [p["slug"] for p in get(client, h, "/pages")["items"]] == [
        "home",
        "about",
        "contact",
    ]
    assert [p["slug"] for p in get(client, h, "/pages", q="ABOUT")["items"]] == [
        "about"
    ]
    assert get(client, h, "/pages", q="%")["items"] == []
    assert [
        p["slug"] for p in get(client, h, "/pages", status="published")["items"]
    ] == ["about"]
    assert len(get(client, h, "/pages", status="draft")["items"]) == 2
    assert [p["slug"] for p in get(client, h, "/pages", sort="-title")["items"]] == [
        "home",
        "contact",
        "about",
    ]

    ids = [p["id"] for p in get(client, h, "/pages")["items"]]
    result = post(client, h, "/pages/bulk-delete", {"ids": ids})
    # The others go first, so the home page is then the only page and may go too.
    assert result["deleted"] == 3 and result["failed"] == []


def test_unknown_page_is_404(client, manager, site):
    get(client, manager["headers"], f"/pages/{uuid.uuid4()}", status=404)
