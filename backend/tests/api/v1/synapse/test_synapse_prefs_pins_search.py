"""Phase 3 (ADR 0001 D6–D8): chat state, settings, pinned messages, search."""


def _channel(client, user, name="phase3", private=False):
    return client.post(
        "/synapse/channels",
        json={"name": name, "is_private": private},
        headers=user["headers"],
    ).json()["id"]


def _post(client, user, cid, body):
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body},
        headers=user["headers"],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_muted_chat_leaves_the_inbox(client, user_a, user_b):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    _post(client, user_a, cid, "ping")
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert any(i["channel_id"] == cid for i in inbox["items"])

    muted = client.put(
        f"/synapse/channels/{cid}/mute", json={"muted": True}, headers=user_b["headers"]
    )
    assert muted.status_code == 200 and muted.json()["is_muted"] is True
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert all(i["channel_id"] != cid for i in inbox["items"])


def test_pinned_chats_sort_first_and_are_capped(client, user_a):
    first = _channel(client, user_a, "first")
    second = _channel(client, user_a, "second")
    _post(client, user_a, second, "newer activity")
    client.put(
        f"/synapse/channels/{first}/pin",
        json={"pinned": True},
        headers=user_a["headers"],
    )
    listing = client.get("/synapse/channels", headers=user_a["headers"]).json()
    assert listing[0]["id"] == first and listing[0]["is_pinned"] is True

    for i in range(15):
        cid = _channel(client, user_a, f"pin{i}")
        resp = client.put(
            f"/synapse/channels/{cid}/pin",
            json={"pinned": True},
            headers=user_a["headers"],
        )
        if resp.status_code != 200:
            assert resp.status_code == 422
            assert "15" in resp.json()["details"]["fields"]["pinned"]
            break
    else:
        raise AssertionError("pinning a 16th chat should be refused")


def test_draft_saved_restored_and_cleared_on_send(client, user_a):
    cid = _channel(client, user_a)
    url = f"/synapse/channels/{cid}/draft"
    assert (
        client.put(
            url, json={"body": "half a thought"}, headers=user_a["headers"]
        ).status_code
        == 204
    )
    detail = client.get(f"/synapse/channels/{cid}", headers=user_a["headers"]).json()
    assert detail["draft_body"] == "half a thought"
    drafts = client.get("/synapse/drafts", headers=user_a["headers"]).json()
    assert [d["channel_id"] for d in drafts] == [cid]

    _post(client, user_a, cid, "whole thought")
    detail = client.get(f"/synapse/channels/{cid}", headers=user_a["headers"]).json()
    assert detail["draft_body"] is None


def test_read_all_clears_every_badge(client, user_a, user_b):
    for name in ("r1", "r2"):
        cid = _channel(client, user_a, name)
        client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
        _post(client, user_a, cid, "hello")
    assert client.get("/synapse/inbox", headers=user_b["headers"]).json()["items"]
    assert (
        client.post("/synapse/read-all", headers=user_b["headers"]).status_code == 204
    )
    assert client.get("/synapse/inbox", headers=user_b["headers"]).json()["items"] == []


def test_enter_to_send_setting(client, user_a):
    assert client.get("/synapse/settings/me", headers=user_a["headers"]).json() == {
        "enter_to_send": True
    }
    resp = client.patch(
        "/synapse/settings/me", json={"enter_to_send": False}, headers=user_a["headers"]
    )
    assert resp.json() == {"enter_to_send": False}
    assert client.get("/synapse/settings/me", headers=user_a["headers"]).json() == {
        "enter_to_send": False
    }


def test_pin_message_and_unpin_rule(client, user_a, user_b):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    mid = _post(client, user_a, cid, "important")["id"]
    pinned = client.post(
        f"/synapse/channels/{cid}/messages/{mid}/pin", headers=user_a["headers"]
    )
    assert pinned.status_code == 200 and pinned.json()["pinned_at"]
    pins = client.get(f"/synapse/channels/{cid}/pins", headers=user_b["headers"]).json()
    assert [p["id"] for p in pins] == [mid]

    # user_b neither pinned it nor administers the channel.
    denied = client.delete(
        f"/synapse/channels/{cid}/messages/{mid}/pin", headers=user_b["headers"]
    )
    assert denied.status_code == 403
    ok = client.delete(
        f"/synapse/channels/{cid}/messages/{mid}/pin", headers=user_a["headers"]
    )
    assert ok.status_code == 200 and ok.json()["pinned_at"] is None


def test_search_spans_only_my_chats_and_is_literal(client, user_a, user_b):
    mine = _channel(client, user_a, "mine")
    secret = _channel(client, user_b, "secret", private=True)
    _post(client, user_a, mine, "budget is 50% done")
    _post(client, user_a, mine, "budget is 50 percent done")
    _post(client, user_b, secret, "budget secret 50%")

    hits = client.get(
        "/synapse/search", params={"q": "50%"}, headers=user_a["headers"]
    ).json()["items"]
    assert [h["message"]["body"] for h in hits] == ["budget is 50% done"]
    assert hits[0]["channel_title"] == "mine"

    bad = client.get(
        "/synapse/search",
        params={"q": "budget", "date_from": "2026-02-01", "date_to": "2026-01-01"},
        headers=user_a["headers"],
    )
    assert bad.status_code == 422
    assert "date_to" in bad.json()["details"]["fields"]


def test_search_filters_by_chat_and_person(client, user_a, user_b):
    one = _channel(client, user_a, "filter-one")
    two = _channel(client, user_a, "filter-two")
    client.post(f"/synapse/channels/{one}/join", headers=user_b["headers"])
    _post(client, user_a, one, "invoice from a")
    _post(client, user_b, one, "invoice from b")
    _post(client, user_a, two, "invoice elsewhere")

    def bodies(**params):
        resp = client.get(
            "/synapse/search",
            params={"q": "invoice", **params},
            headers=user_a["headers"],
        )
        assert resp.status_code == 200, resp.text
        return sorted(h["message"]["body"] for h in resp.json()["items"])

    assert bodies(channel_id=one) == ["invoice from a", "invoice from b"]
    assert bodies(author_id=str(user_b["id"])) == ["invoice from b"]
    assert bodies(channel_id=two, author_id=str(user_b["id"])) == []
