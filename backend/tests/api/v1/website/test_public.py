"""The public site: found by hostname, published content only."""

from .conftest import W, block, get, pages_by_slug, patch, post, public, put, upload

BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "Chrome/131.0 Safari/537.36"
)


def test_unknown_host_and_switched_off_site_are_not_found(client, manager, site):
    public(client, "nobody.example.test", "/site", status=404)
    # The site exists and has an address, but is not switched on.
    public(client, site["host"], "/site", status=404)
    public(client, site["host"], "/resolve", status=404, path="/")
    public(client, site["host"], "/sitemap", status=404)


def test_site_payload(client, manager, live_site, company):
    h = manager["headers"]
    patch(
        client,
        h,
        "/site",
        {"announcement_active": True, "announcement_text": "Term starts Monday"},
    )
    out = public(client, live_site["host"].upper(), "/site")
    assert out["name"] == company.company_name
    assert out["primary_host"] == live_site["host"]
    assert out["theme"]["primary"] == "#0f766e" and out["on_primary"] == "#ffffff"
    # Blank contact fields fall back to the company's.
    assert out["contact"]["email"] == "office@hilltop.example"
    assert out["announcement_text"] == "Term starts Monday"
    labels = [i["label"] for i in out["header_nav"]]
    assert labels == ["Home", "About", "News", "Events", "Contact"]
    assert out["header_nav"][0]["href"] == "/"
    assert out["has_news"] is False and out["turnstile_site_key"] is None
    assert "ping_token" not in out


def test_menu_hides_pages_that_are_not_public(client, manager, live_site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    post(client, h, f"/pages/{about['id']}/unpublish", {"reason": "Rewrite"})
    nav = public(client, live_site["host"], "/site")["header_nav"]
    labels = [i["label"] for i in nav]
    assert "About" not in labels and "Contact" in labels


def test_resolve_serves_the_published_copy_only(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    home = public(client, host, "/resolve", path="/")
    assert home["kind"] == "page" and home["page"]["is_home"] is True
    assert home["page"]["content"][0]["type"] == "hero"

    about = pages_by_slug(client, h)["about"]
    draft = [
        block("hero", heading="Draft heading"),
        block("rich_text", html="<p>Secret</p>", section={"hidden": True}),
    ]
    put(client, h, f"/pages/{about['id']}/content", {"content": draft})
    seen = public(client, host, "/resolve", path="/About/")["page"]
    assert all(b.get("heading") != "Draft heading" for b in seen["content"])

    post(client, h, f"/pages/{about['id']}/publish")
    seen = public(client, host, "/resolve", path="/about")["page"]
    # The hidden block is not sent at all.
    assert [b["type"] for b in seen["content"]] == ["hero"]
    assert seen["content"][0]["heading"] == "Draft heading"

    named = public(client, host, "/resolve", path="/home")
    assert (named["kind"], named["location"]) == ("redirect", "/")
    assert public(client, host, "/resolve", path="/nothing-here")["kind"] == "not_found"
    assert public(client, host, "/resolve", path="/a/b/c")["kind"] == "not_found"

    post(client, h, f"/pages/{about['id']}/unpublish", {"reason": "x"})
    assert public(client, host, "/resolve", path="/about")["kind"] == "not_found"


def test_resolve_follows_redirects(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    about = pages_by_slug(client, h)["about"]
    patch(client, h, f"/pages/{about['id']}", {"slug": "our-story"})
    out = public(client, host, "/resolve", path="/about")
    assert (out["kind"], out["location"]) == ("redirect", "/our-story")


def test_page_carries_its_files_forms_news_and_events(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    media = upload(client, h, alt_text="Front gate")
    form = get(client, h, "/forms")["items"][0]
    made = post(client, h, "/posts", {"title": "Sports day", "body": "<p>Results</p>"})
    post(client, h, f"/posts/{made['id']}/publish", {})
    post(client, h, "/posts", {"title": "Still a draft", "body": "<p>x</p>"})
    for title, day, shown in (
        ("Open day", "2099-03-14", True),
        ("Hidden", "2099-03-15", False),
        ("Long ago", "2001-01-01", True),
    ):
        post(
            client,
            h,
            "/events",
            {"title": title, "start_date": day, "is_published": shown},
        )

    page = post(client, h, "/pages", {"title": "Everything"})
    blocks = [
        block("image", media_id=media["id"]),
        block("form", form_id=form["id"]),
        block("news", count=5),
        block("events", count=5),
    ]
    put(client, h, f"/pages/{page['id']}/content", {"content": blocks})
    post(client, h, f"/pages/{page['id']}/publish")

    seen = public(client, host, "/resolve", path="/everything")["page"]
    assert seen["media"][media["id"]]["alt_text"] == "Front gate"
    shown_form = seen["forms"][blocks[1]["id"]]
    assert shown_form["id"] == form["id"] and shown_form["token"]
    keys = [f["key"] for f in shown_form["fields"]]
    assert keys == ["name", "email", "phone", "message"]
    assert [p["title"] for p in seen["news"][blocks[2]["id"]]] == ["Sports day"]
    assert [e["title"] for e in seen["events"][blocks[3]["id"]]] == ["Open day"]

    # A form that is switched off is not offered.
    patch(client, h, f"/forms/{form['id']}", {"is_active": False})
    seen = public(client, host, "/resolve", path="/everything")["page"]
    assert seen["forms"] == {}


def test_posts_and_events_public_lists(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    first = post(client, h, "/posts", {"title": "First", "body": "<p>One</p>"})
    pinned = post(
        client,
        h,
        "/posts",
        {
            "title": "Pinned notice",
            "body": "<p>Two</p>",
            "kind": "announcement",
            "is_pinned": True,
        },
    )
    for made in (first, pinned):
        post(client, h, f"/posts/{made['id']}/publish", {})
    post(client, h, "/posts", {"title": "Draft", "body": "<p>x</p>"})

    listed = public(client, host, "/posts")
    assert [p["title"] for p in listed["items"]] == ["Pinned notice", "First"]
    assert (listed["total"], listed["page"], listed["pages"]) == (2, 1, 1)
    news = public(client, host, "/posts", kind="news")["items"]
    assert [p["title"] for p in news] == ["First"]
    one = public(client, host, "/posts/first")
    assert one["body"] == "<p>One</p>" and one["path"] == "/news/first"
    public(client, host, "/posts/draft", status=404)

    post(
        client,
        h,
        "/events",
        {
            "title": "Open day",
            "start_date": "2099-03-14",
            "is_published": True,
            "description": "<p>Come</p>",
        },
    )
    post(
        client,
        h,
        "/events",
        {"title": "Founders", "start_date": "2001-01-01", "is_published": True},
    )
    events = public(client, host, "/events")
    assert [e["title"] for e in events["upcoming"]] == ["Open day"]
    assert [e["title"] for e in events["past"]] == ["Founders"]
    assert public(client, host, "/events/open-day")["description"] == "<p>Come</p>"
    public(client, host, "/events/nope", status=404)
    assert public(client, host, "/site")["has_news"] is True


def test_sitemap_lists_what_is_public(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    contact = pages_by_slug(client, h)["contact"]
    patch(client, h, f"/pages/{contact['id']}", {"no_index": True})
    made = post(client, h, "/posts", {"title": "Sports day", "body": "<p>x</p>"})
    post(client, h, f"/posts/{made['id']}/publish", {})
    out = public(client, host, "/sitemap")
    assert out["primary_host"] == host
    paths = [e["path"] for e in out["entries"]]
    assert paths == ["/", "/about", "/news", "/news/sports-day"]


def test_maintenance_mode_shows_the_look_and_nothing_else(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]
    patch(
        client,
        h,
        "/site",
        {"maintenance_mode": True, "maintenance_message": "Back on Monday"},
    )
    out = public(client, host, "/site")
    assert out["maintenance"] is True
    assert out["maintenance_message"] == "Back on Monday"
    assert out["header_nav"] == []
    public(client, host, "/resolve", status=503, path="/")
    public(client, host, "/posts", status=503)
    # The editor's preview still gets the menus.
    assert get(client, h, "/preview")["site"]["header_nav"] != []


def test_visits_are_counted_for_real_pages_and_people(client, manager, live_site):
    h, host = manager["headers"], live_site["host"]

    def view(path, agent=BROWSER, site_host=host):
        r = client.post(
            f"{W}/public/view",
            headers={"X-Site-Host": site_host, "User-Agent": agent},
            json={"path": path},
        )
        assert r.status_code == 204, r.text

    view("/")
    view("/")
    view("/about/")
    view("/made-up")
    view("/", agent="Googlebot/2.1 (+http://www.google.com/bot.html)")
    view("/", site_host="nobody.example.test")
    dash = get(client, h, "/dashboard")
    assert dash["views_30_days"] == 3
    top = [(p["path"], p["title"], p["views"]) for p in dash["top_pages"]]
    assert top == [("/", "Home", 2), ("/about", "About us", 1)]
    assert dash["views"][-1]["views"] == 3


def test_preview_carries_live_content(client, manager, site):
    out = get(client, manager["headers"], "/preview")
    assert out["site"]["name"]
    assert len(out["forms"]) == 1
    # What other apps supply to a page, ready for the editor's preview; the
    # facts only the starter site reads are not among them.
    assert set(out["sources"]) == {"admissions.apply", "school.term_dates"}
    assert out["sources"]["admissions.apply"]["open"] is False
    assert out["sources"]["school.term_dates"]["terms"] == []


def test_public_routes_are_csrf_exempt():
    from core import middlewares

    assert "/website/public/" in middlewares._CSRF_EXEMPT_PREFIXES
