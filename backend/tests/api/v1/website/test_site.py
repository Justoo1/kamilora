"""The site: creating it, its settings, switching it on, addresses, menus."""

from .conftest import delete, get, message, pages_by_slug, patch, post, put, thread


def test_no_site_yet(client, manager, company):
    state = get(client, manager["headers"], "/site")
    assert state["exists"] is False
    assert state["site"] is None
    assert state["suggested_name"] == company.company_name


def test_create_site_writes_a_starter_site_as_drafts(client, manager, company):
    h = manager["headers"]
    site = post(client, h, "/site", {})
    assert site["name"] == company.company_name
    assert site["is_published"] is False
    # The company's own brand colour is the site's.
    assert site["theme"]["primary"] == "#0f766e"
    assert site["company_contact"]["email"] == "office@hilltop.example"

    pages = pages_by_slug(client, h)
    assert set(pages) == {"home", "about", "contact"}
    assert pages["home"]["is_home"] is True
    assert all(p["status"] == "draft" for p in pages.values())
    assert "starter site" in thread(client, h, "web_pages", pages["home"]["id"])

    forms = get(client, h, "/forms")["items"]
    assert [f["name"] for f in forms] == ["Contact"]
    assert forms[0]["used_on"] == ["Contact"]

    nav = get(client, h, "/nav")
    assert [i["label"] for i in nav["header"]] == [
        "Home", "About", "News", "Events", "Contact",
    ]  # fmt: skip
    assert [i["label"] for i in nav["footer"]] == ["Contact"]


def test_a_company_has_one_site(client, manager, site):
    r = client.post("/website/site", headers=manager["headers"], json={})
    assert r.status_code == 409
    assert "already has a website" in message(r.json())


def test_update_site_settings(client, manager, site):
    h = manager["headers"]
    out = patch(
        client, h, "/site",
        {
            "name": "  Hilltop School ",
            "tagline": "Learning for life",
            "contact": {"phone": "030 111 2222", "hours": "Mon to Fri, 8 to 4"},
            "social": {"facebook": "https://facebook.com/hilltop", "x": " "},
            "theme": {"primary": "#7C3AED", "fonts": "classic"},
            "submission_retention_days": 365,
        },
    )  # fmt: skip
    assert out["name"] == "Hilltop School"
    assert out["contact"]["phone"] == "030 111 2222"
    assert out["social"] == {"facebook": "https://facebook.com/hilltop"}
    assert out["theme"]["primary"] == "#7c3aed"
    assert out["theme"]["fonts"] == "classic"
    assert out["submission_retention_days"] == 365


def test_unreadable_theme_is_refused(client, manager, site):
    r = client.patch(
        "/website/site", headers=manager["headers"],
        json={"theme": {"text": "#eeeeee", "background": "#ffffff"}},
    )  # fmt: skip
    assert r.status_code == 422
    assert "too close to the background" in message(r.json())


def test_bad_social_link_and_colour_refused(client, manager, site):
    h = manager["headers"]
    r = client.patch(
        "/website/site", headers=h, json={"social": {"myspace": "https://x.y"}}
    )
    assert r.status_code == 422
    r = client.patch(
        "/website/site", headers=h, json={"social": {"facebook": "javascript:1"}}
    )
    assert r.status_code == 422
    r = client.patch("/website/site", headers=h, json={"theme": {"primary": "red"}})
    assert r.status_code == 422


def test_announcement_needs_text(client, manager, site):
    h = manager["headers"]
    r = client.patch("/website/site", headers=h, json={"announcement_active": True})
    assert r.status_code == 422
    assert "Announcement text is required" in message(r.json())
    out = patch(
        client, h, "/site",
        {"announcement_active": True, "announcement_text": "School reopens 6 Jan"},
    )  # fmt: skip
    assert out["announcement_active"] is True


def test_site_cannot_go_live_without_a_published_home_page(client, manager, site):
    h = manager["headers"]
    assert any(
        "Publish the home page" in p
        for p in get(client, h, "/site")["site"]["publish_problems"]
    )
    r = client.post("/website/site/publish", headers=h, json={"is_published": True})
    assert r.status_code == 409
    assert "Publish the home page" in message(r.json())

    home = pages_by_slug(client, h)["home"]
    post(client, h, f"/pages/{home['id']}/publish")
    out = post(client, h, "/site/publish", {"is_published": True})
    assert out["is_published"] is True
    assert out["publish_problems"] == []
    assert out["primary_url"] == f"https://{site['host']}"

    out = post(client, h, "/site/publish", {"is_published": False})
    assert out["is_published"] is False


def test_site_links_carry_the_development_scheme_and_port(
    client, manager, site, monkeypatch
):
    """In development a site answers on the dev server's port: every link to
    it (emails, "Families apply at", a payment page's return) must say so."""
    from core.config import config

    monkeypatch.setattr(config, "SITE_SCHEME", "http")
    monkeypatch.setattr(config, "SITE_PORT", "3100")
    out = get(client, manager["headers"], "/site")["site"]
    assert out["primary_url"] == f"http://{site['host']}:3100"


def test_site_needs_an_address_to_go_live(client, manager):
    h = manager["headers"]
    post(client, h, "/site", {})
    home = pages_by_slug(client, h)["home"]
    post(client, h, f"/pages/{home['id']}/publish")
    r = client.post("/website/site/publish", headers=h, json={"is_published": True})
    assert r.status_code == 409
    assert "Add an address" in message(r.json())


# ── Addresses ─────────────────────────────────────────────────────────────────


def test_domains_first_is_primary_and_hostnames_are_unique(client, manager, site, db):
    h = manager["headers"]
    domains = get(client, h, "/domains")
    assert [d["hostname"] for d in domains] == [site["host"]]
    assert domains[0]["is_primary"] is True

    second = post(
        client, h, "/domains", {"kind": "custom", "value": "WWW.Hilltop-Test.example."}
    )
    assert second["hostname"] == "www.hilltop-test.example"
    assert second["is_primary"] is False

    r = client.post(
        "/website/domains", headers=h, json={"kind": "custom", "value": site["host"]}
    )
    assert r.status_code == 422
    assert "already one of this site's addresses" in message(r.json())

    domains = post(client, h, f"/domains/{second['id']}/primary")
    assert [d["hostname"] for d in domains if d["is_primary"]] == [
        "www.hilltop-test.example"
    ]

    # Deleting the primary hands the role to the one that is left.
    domains = delete(client, h, f"/domains/{second['id']}", status=200)
    assert [(d["hostname"], d["is_primary"]) for d in domains] == [(site["host"], True)]


def test_hostname_taken_by_another_company(client, manager, site, db):
    import uuid

    from api.v1.company.models import Company

    from .conftest import make_user

    other = Company(id=uuid.uuid4(), company_name="Other School")
    db.add(other)
    db.commit()
    other_manager = make_user(db, other, "Website Manager")
    post(client, other_manager["headers"], "/site", {"with_starter_pages": False})
    r = client.post(
        "/website/domains", headers=other_manager["headers"],
        json={"kind": "custom", "value": site["host"]},
    )  # fmt: skip
    assert r.status_code == 422
    assert "already used by another website" in message(r.json())


def test_bad_hostnames_refused(client, manager, site):
    h = manager["headers"]
    for value in ("nodots", "has space.example", "-bad.example", "a..b", "1.2.3.4"):
        r = client.post(
            "/website/domains", headers=h, json={"kind": "custom", "value": value}
        )
        assert r.status_code == 422, value
    r = client.post(
        "/website/domains",
        headers=h,
        json={"kind": "custom", "value": "localhost.localdomain"},
    )
    assert r.status_code in (201, 422)


def test_free_address_needs_a_base_domain(client, manager, site, monkeypatch):
    from core.config import config

    h = manager["headers"]
    monkeypatch.setattr(config, "SITE_BASE_DOMAIN", "")
    r = client.post(
        "/website/domains", headers=h, json={"kind": "subdomain", "value": "hilltop"}
    )
    assert r.status_code == 422
    assert "not set up" in message(r.json())

    monkeypatch.setattr(config, "SITE_BASE_DOMAIN", "sites.example.test")
    r = client.post(
        "/website/domains", headers=h, json={"kind": "subdomain", "value": "www"}
    )
    assert r.status_code == 422
    assert "reserved" in message(r.json())
    import uuid

    label = f"hill{uuid.uuid4().hex[:8]}"
    made = post(client, h, "/domains", {"kind": "subdomain", "value": label})
    assert made["hostname"] == f"{label}.sites.example.test"
    # A free address can't be claimed as someone's "own domain".
    r = client.post(
        "/website/domains", headers=h,
        json={"kind": "custom", "value": "other.sites.example.test"},
    )  # fmt: skip
    assert r.status_code == 422


def test_last_address_of_a_live_site_stays(client, manager, live_site):
    h = manager["headers"]
    domain = get(client, h, "/domains")[0]
    r = client.delete(f"/website/domains/{domain['id']}", headers=h)
    assert r.status_code == 409
    assert "only address" in message(r.json())


def test_check_domain_matches_the_sites_token(client, manager, site, monkeypatch, db):
    from api.v1.website.models import WebSite
    from api.v1.website.services import site as site_services

    h = manager["headers"]
    domain = get(client, h, "/domains")[0]
    token = db.query(WebSite.ping_token).filter(WebSite.id == site["id"]).scalar()

    class Answer:
        status_code = 200

        def __init__(self, token):
            self._token = token

        def json(self):
            return {"token": self._token}

    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        return Answer(token)

    monkeypatch.setattr(site_services.httpx, "get", fake_get)
    out = post(client, h, f"/domains/{domain['id']}/check")
    assert seen["url"] == f"https://{site['host']}/api/website/public/ping"
    assert out["verified_at"] is not None and out["last_check_error"] is None

    monkeypatch.setattr(
        site_services.httpx, "get", lambda url, **k: Answer("someone-else")
    )
    out = post(client, h, f"/domains/{domain['id']}/check")
    assert out["verified_at"] is None
    assert "different website" in out["last_check_error"]

    def refuse(url, **kwargs):
        raise site_services.httpx.ConnectError("no route")

    monkeypatch.setattr(site_services.httpx, "get", refuse)
    out = post(client, h, f"/domains/{domain['id']}/check")
    assert "Nothing answered" in out["last_check_error"]


def test_ping_answers_before_the_site_is_live(client, site, db):
    from api.v1.website.models import WebSite

    token = db.query(WebSite.ping_token).filter(WebSite.id == site["id"]).scalar()
    r = client.get(
        "/website/public/ping", headers={"X-Site-Host": site["host"].upper() + ":443"}
    )
    assert r.status_code == 200 and r.json() == {"token": token}
    r = client.get(
        "/website/public/ping", headers={"X-Site-Host": "nobody.example.test"}
    )
    assert r.status_code == 404


# ── Menus ─────────────────────────────────────────────────────────────────────


def test_save_menu_with_a_sub_menu(client, manager, site):
    h = manager["headers"]
    pages = pages_by_slug(client, h)
    nav = put(
        client, h, "/nav/header",
        {
            "items": [
                {"label": "Home", "page_id": pages["home"]["id"]},
                {
                    "label": "School",
                    "url": "#",
                    "children": [
                        {"label": "About", "page_id": pages["about"]["id"]},
                        {"label": "Portal", "url": "https://portal.example.org", "open_in_new_tab": True},
                    ],
                },
            ]
        },
    )  # fmt: skip
    header = nav["header"]
    assert [i["label"] for i in header] == ["Home", "School"]
    assert header[0]["href"] == "/"
    assert [c["label"] for c in header[1]["children"]] == ["About", "Portal"]
    assert header[1]["children"][0]["href"] == "/about"
    assert header[1]["children"][0]["page_is_public"] is False
    # The footer was not touched.
    assert [i["label"] for i in nav["footer"]] == ["Contact"]


def test_menu_rules(client, manager, site):
    h = manager["headers"]
    pages = pages_by_slug(client, h)
    both = {"items": [{"label": "X", "page_id": pages["home"]["id"], "url": "/x"}]}
    assert client.put("/website/nav/header", headers=h, json=both).status_code == 422
    neither = {"items": [{"label": "X"}]}
    assert client.put("/website/nav/header", headers=h, json=neither).status_code == 422
    script = {"items": [{"label": "X", "url": "javascript:alert(1)"}]}
    assert client.put("/website/nav/header", headers=h, json=script).status_code == 422
    deep = {
        "items": [
            {"label": "A", "url": "/a", "children": [
                {"label": "B", "url": "/b", "children": [{"label": "C", "url": "/c"}]}
            ]}
        ]
    }  # fmt: skip
    r = client.put("/website/nav/header", headers=h, json=deep)
    assert r.status_code == 422 and "one level deep" in message(r.json())
    footer = {
        "items": [
            {"label": "A", "url": "/a", "children": [{"label": "B", "url": "/b"}]}
        ]
    }
    r = client.put("/website/nav/footer", headers=h, json=footer)
    assert r.status_code == 422 and "single list" in message(r.json())
    import uuid

    gone = {"items": [{"label": "Gone", "page_id": str(uuid.uuid4())}]}
    r = client.put("/website/nav/header", headers=h, json=gone)
    assert r.status_code == 422 and "no longer exists" in message(r.json())


# ── Redirects ─────────────────────────────────────────────────────────────────


def test_redirects_crud_and_rules(client, manager, site):
    h = manager["headers"]
    made = post(
        client, h, "/redirects", {"from_path": "/Old-Page/", "to_path": "/about"}
    )
    assert made["from_path"] == "/old-page" and made["is_automatic"] is False

    r = client.post(
        "/website/redirects",
        headers=h,
        json={"from_path": "/old-page", "to_path": "/contact"},
    )
    assert r.status_code == 422 and "already redirects to /about" in message(r.json())
    r = client.post(
        "/website/redirects",
        headers=h,
        json={"from_path": "/about", "to_path": "/old-page"},
    )
    assert r.status_code == 422 and "circle" in message(r.json())
    r = client.post(
        "/website/redirects", headers=h, json={"from_path": "/same", "to_path": "/same"}
    )
    assert r.status_code == 422
    r = client.post(
        "/website/redirects", headers=h, json={"from_path": "no-slash", "to_path": "/a"}
    )
    assert r.status_code == 422

    out = client.put(
        f"/website/redirects/{made['id']}", headers=h,
        json={"from_path": "/old-page", "to_path": "https://elsewhere.example/x"},
    )  # fmt: skip
    assert (
        out.status_code == 200
        and out.json()["to_path"] == "https://elsewhere.example/x"
    )

    listed = get(client, h, "/redirects", q="old-")
    assert [r["from_path"] for r in listed["items"]] == ["/old-page"]
    assert get(client, h, "/redirects", q="%")["items"] == []

    result = post(client, h, "/redirects/bulk-delete", {"ids": [made["id"]]})
    assert result["deleted"] == 1
    assert get(client, h, "/redirects")["total"] == 0


# ── Dashboard ─────────────────────────────────────────────────────────────────


def test_dashboard_counts_and_to_do(client, manager, site):
    h = manager["headers"]
    dash = get(client, h, "/dashboard")
    assert dash["exists"] is True and dash["is_published"] is False
    assert dash["pages"] == 3 and dash["published_pages"] == 0
    assert len(dash["views"]) == 30 and dash["views_30_days"] == 0
    assert any("Publish the home page" in t for t in dash["to_do"])


def test_dashboard_before_there_is_a_site(client, manager):
    dash = get(client, manager["headers"], "/dashboard")
    assert dash["exists"] is False and dash["pages"] == 0 and dash["to_do"] == []
