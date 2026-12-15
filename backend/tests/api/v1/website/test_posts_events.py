"""News posts and events."""

from datetime import UTC, datetime, timedelta

from .conftest import delete, get, message, patch, post, thread


def _post(client, h, **fields):
    return post(
        client,
        h,
        "/posts",
        {"title": "Sports day results", "body": "<p>Blue house won.</p>", **fields},
    )


def test_post_lifecycle(client, manager, site):
    h = manager["headers"]
    made = _post(client, h, excerpt="Blue house won")
    assert made["status"] == "draft" and made["path"] == "/news/sports-day-results"
    assert made["public_url"] is None

    out = post(client, h, f"/posts/{made['id']}/publish", {})
    assert out["status"] == "published" and out["published_at"]
    assert out["public_url"] == f"https://{site['host']}/news/sports-day-results"
    r = client.post(f"/website/posts/{made['id']}/publish", headers=h, json={})
    assert r.status_code == 409

    out = post(client, h, f"/posts/{made['id']}/unpublish", {"reason": "Wrong score"})
    assert out["status"] == "draft"
    trail = thread(client, h, "web_posts", made["id"])
    assert "News created as a draft." in trail and "Published." in trail
    assert "Taken off the site. Reason: Wrong score" in trail


def test_empty_post_cannot_be_published(client, manager, site):
    h = manager["headers"]
    made = post(client, h, "/posts", {"title": "Empty", "body": "<p> </p>"})
    assert made["body"] == ""
    r = client.post(f"/website/posts/{made['id']}/publish", headers=h, json={})
    assert r.status_code == 422 and "Text is required" in message(r.json())


def test_post_body_is_cleaned(client, manager, site):
    made = _post(
        client,
        manager["headers"],
        body='<p>Hi<img src=x onerror=alert(1)><iframe src="//evil"></iframe></p>',
    )
    assert made["body"] == "<p>Hi</p>"


def test_scheduled_post_goes_public_when_due(client, manager, site, db):
    from api.v1.website.models import WebPost
    from api.v1.website.services.posts import publish_due

    h = manager["headers"]
    made = _post(client, h)
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    out = post(client, h, f"/posts/{made['id']}/publish", {"publish_at": later})
    assert out["status"] == "scheduled" and out["published_at"] is None
    assert "Scheduled to be published on" in thread(client, h, "web_posts", made["id"])
    assert publish_due(db) == 0

    row = db.get(WebPost, made["id"])
    row.publish_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert publish_due(db) == 1
    out = get(client, h, f"/posts/{made['id']}")
    assert out["status"] == "published" and out["publish_at"] is None
    assert "Published at its scheduled time." in thread(
        client, h, "web_posts", made["id"]
    )

    r = client.post(
        f"/website/posts/{made['id']}/publish",
        headers=h,
        json={"publish_at": "2030-01-01T09:00:00"},
    )
    assert r.status_code == 422  # no time zone


def test_post_edit_logs_and_redirects(client, manager, site):
    h = manager["headers"]
    made = _post(client, h)
    post(client, h, f"/posts/{made['id']}/publish", {})
    out = patch(
        client,
        h,
        f"/posts/{made['id']}",
        {"slug": "sports-day", "is_pinned": True, "kind": "announcement"},
    )
    assert out["path"] == "/news/sports-day" and out["is_pinned"] is True
    trail = thread(client, h, "web_posts", made["id"])
    assert "Type: News → Announcement" in trail and "Pinned: No → Yes" in trail
    redirects = get(client, h, "/redirects")["items"]
    assert [(r["from_path"], r["to_path"]) for r in redirects] == [
        ("/news/sports-day-results", "/news/sports-day")
    ]
    r = client.patch(f"/website/posts/{made['id']}", headers=h, json={"body": ""})
    assert r.status_code == 422


def test_posts_list_filters_and_bulk_delete(client, manager, site):
    h = manager["headers"]
    a = _post(client, h, title="Alpha")
    b = _post(client, h, title="Beta", kind="announcement")
    post(client, h, f"/posts/{b['id']}/publish", {})
    assert [p["title"] for p in get(client, h, "/posts", sort="title")["items"]] == [
        "Alpha",
        "Beta",
    ]
    assert [
        p["title"] for p in get(client, h, "/posts", status="published")["items"]
    ] == ["Beta"]
    assert [p["title"] for p in get(client, h, "/posts", kind="news")["items"]] == [
        "Alpha"
    ]
    assert [p["title"] for p in get(client, h, "/posts", q="alp")["items"]] == ["Alpha"]
    assert (
        post(client, h, "/posts/bulk-delete", {"ids": [a["id"], b["id"]]})["deleted"]
        == 2
    )


# ── Events ────────────────────────────────────────────────────────────────────


def _event(client, h, **fields):
    return post(
        client,
        h,
        "/events",
        {"title": "Open day", "start_date": "2030-03-14", **fields},
    )


def test_event_dates_and_times(client, manager, site):
    h = manager["headers"]
    r = client.post(
        "/website/events",
        headers=h,
        json={"title": "X", "start_date": "2030-03-14", "end_date": "2030-03-13"},
    )
    assert (
        r.status_code == 422
        and "End date must be on or after Start date" in message(r.json())
    )
    r = client.post(
        "/website/events",
        headers=h,
        json={"title": "X", "start_date": "2030-03-14", "is_all_day": False},
    )
    assert r.status_code == 422 and "Start time is required" in message(r.json())
    r = client.post(
        "/website/events", headers=h,
        json={"title": "X", "start_date": "2030-03-14", "is_all_day": False, "start_time": "10:00", "end_time": "09:00"},
    )  # fmt: skip
    assert r.status_code == 422 and "End time must be after Start time" in message(
        r.json()
    )
    r = client.post(
        "/website/events",
        headers=h,
        json={
            "title": "X",
            "start_date": "2030-03-14",
            "is_all_day": False,
            "start_time": "25:00",
        },
    )
    assert r.status_code == 422

    timed = _event(
        client,
        h,
        is_all_day=False,
        start_time="09:00",
        end_time="12:30",
        location="Main hall",
    )
    assert timed["start_time"] == "09:00" and timed["is_past"] is False
    # The rules run on the merged values on edit too.
    r = client.patch(
        f"/website/events/{timed['id']}", headers=h, json={"end_time": "08:00"}
    )
    assert r.status_code == 422
    r = client.patch(
        f"/website/events/{timed['id']}", headers=h, json={"end_date": "2030-03-01"}
    )
    assert r.status_code == 422
    out = patch(client, h, f"/events/{timed['id']}", {"is_all_day": True})
    assert out["start_time"] is None and out["end_time"] is None
    assert "When: 14 Mar 2030 09:00–12:30 → 14 Mar 2030" in thread(
        client, h, "web_events", timed["id"]
    )


def test_events_list_upcoming_past_and_delete(client, manager, site):
    h = manager["headers"]
    past = _event(client, h, title="Founders' day", start_date="2020-01-10")
    soon = _event(client, h, is_published=True)
    assert past["is_past"] is True
    assert [
        e["title"] for e in get(client, h, "/events", when="upcoming")["items"]
    ] == ["Open day"]
    assert [e["title"] for e in get(client, h, "/events", when="past")["items"]] == [
        "Founders' day"
    ]
    assert [
        e["title"] for e in get(client, h, "/events", published="true")["items"]
    ] == ["Open day"]
    delete(client, h, f"/events/{past['id']}")
    assert post(client, h, "/events/bulk-delete", {"ids": [soon["id"]]})["deleted"] == 1
