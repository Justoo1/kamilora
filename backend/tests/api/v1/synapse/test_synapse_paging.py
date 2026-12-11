"""Message paging (ADR 0001 D13): a conversation opens on the newest page and
pages back with a (created_at, id) cursor that never skips or repeats a row,
even when several messages share one timestamp."""

from datetime import UTC, datetime


def _channel(client, user):
    return client.post(
        "/synapse/channels", json={"name": "paging"}, headers=user["headers"]
    ).json()["id"]


def _post(client, user, cid, body):
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body},
        headers=user["headers"],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_default_page_is_newest_thirty(client, user_a):
    cid = _channel(client, user_a)
    for i in range(35):
        _post(client, user_a, cid, f"m{i}")

    page = client.get(f"/synapse/channels/{cid}/messages", headers=user_a["headers"])
    assert page.status_code == 200, page.text
    bodies = [m["body"] for m in page.json()]
    assert bodies == [f"m{i}" for i in range(5, 35)]  # newest 30, oldest first


def test_cursor_pages_cover_same_timestamp_ties(client, db, user_a):
    from api.v1.synapse.models import ChannelMessage

    cid = _channel(client, user_a)
    for i in range(7):
        _post(client, user_a, cid, f"t{i}")
    # Force every message onto the same instant — the id alone must order them.
    same = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    db.query(ChannelMessage).filter(ChannelMessage.channel_id == cid).update(
        {ChannelMessage.created_at: same}, synchronize_session=False
    )
    db.commit()

    seen: list[str] = []
    page = client.get(
        f"/synapse/channels/{cid}/messages?limit=3", headers=user_a["headers"]
    ).json()
    while page:
        seen = [m["id"] for m in page] + seen
        oldest = page[0]
        page = client.get(
            f"/synapse/channels/{cid}/messages",
            params={
                "limit": 3,
                "before": oldest["created_at"],
                "before_id": oldest["id"],
            },
            headers=user_a["headers"],
        ).json()

    assert len(seen) == 7
    assert len(set(seen)) == 7

    # The after-cursor walks forward over the same ties without repeats.
    forward: list[str] = []
    cursor = None
    while True:
        params = {"limit": 3}
        if cursor:
            params |= {"after": cursor["created_at"], "after_id": cursor["id"]}
        else:
            params |= {"after": "2025-12-31T00:00:00+00:00"}
        page = client.get(
            f"/synapse/channels/{cid}/messages",
            params=params,
            headers=user_a["headers"],
        ).json()
        if not page:
            break
        forward += [m["id"] for m in page]
        cursor = page[-1]
    assert forward == seen


def test_channel_list_counts_unread_per_channel(client, user_a, user_b):
    """The batched list query still gives each channel its own unread count."""
    first = _channel(client, user_a)
    second = client.post(
        "/synapse/channels", json={"name": "other"}, headers=user_a["headers"]
    ).json()["id"]
    for cid in (first, second):
        client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    _post(client, user_a, first, "one")
    _post(client, user_a, first, "two")
    _post(client, user_a, second, "three")

    listing = {
        c["id"]: c
        for c in client.get("/synapse/channels", headers=user_b["headers"]).json()
    }
    assert listing[first]["unread_count"] == 2
    assert listing[first]["last_message"] == "two"
    assert listing[first]["member_count"] == 2
    assert listing[second]["unread_count"] == 1

    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    by_channel = {i["channel_id"]: i for i in inbox["items"]}
    assert by_channel[first]["unread_count"] == 2
    assert by_channel[first]["last_author"]["id"] == str(user_a["id"])
