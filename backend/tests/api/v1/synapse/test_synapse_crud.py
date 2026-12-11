"""HTTP endpoint tests for the synapse messaging app."""


def test_create_channel_makes_creator_admin_member(client, user_a):
    resp = client.post(
        "/synapse/channels", json={"name": "general"}, headers=user_a["headers"]
    )
    assert resp.status_code == 201, resp.text
    channel = resp.json()
    assert channel["name"] == "general"
    assert channel["channel_type"] == "channel"
    assert channel["is_member"] is True
    assert channel["member_count"] == 1
    member_ids = {m["id"] for m in channel["members"]}
    assert str(user_a["id"]) in member_ids
    creator = next(m for m in channel["members"] if m["id"] == str(user_a["id"]))
    assert creator["is_admin"] is True

    # It shows up in the creator's channel list.
    listing = client.get("/synapse/channels", headers=user_a["headers"]).json()
    assert any(c["id"] == channel["id"] for c in listing)


def test_post_and_list_messages(client, user_a):
    channel = client.post(
        "/synapse/channels", json={"name": "chat"}, headers=user_a["headers"]
    ).json()
    cid = channel["id"]

    posted = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "hello world"},
        headers=user_a["headers"],
    )
    assert posted.status_code == 201, posted.text
    assert posted.json()["body"] == "hello world"
    assert posted.json()["author"]["id"] == str(user_a["id"])

    messages = client.get(
        f"/synapse/channels/{cid}/messages", headers=user_a["headers"]
    ).json()
    assert [m["body"] for m in messages] == ["hello world"]


def test_dm_get_or_create_is_idempotent(client, user_a, user_b):
    first = client.post(
        f"/synapse/dm/{user_b['id']}", json={}, headers=user_a["headers"]
    )
    assert first.status_code == 200, first.text
    second = client.post(
        f"/synapse/dm/{user_b['id']}", json={}, headers=user_a["headers"]
    )
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["channel_type"] == "dm"
    # The DM counterpart is the other user, from A's perspective.
    assert first.json()["counterpart"]["id"] == str(user_b["id"])


def test_inbox_reflects_unread_then_clears_on_read(client, user_a, user_b):
    # A creates a channel that B is a member of, then posts.
    channel = client.post(
        "/synapse/channels",
        json={"name": "team", "member_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    ).json()
    cid = channel["id"]
    client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "ping"},
        headers=user_a["headers"],
    )

    # B sees one unread; A (the author) does not.
    b_inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert b_inbox["total_unread"] >= 1
    item = next(i for i in b_inbox["items"] if i["channel_id"] == cid)
    assert item["unread_count"] == 1

    a_inbox = client.get("/synapse/inbox", headers=user_a["headers"]).json()
    assert all(i["channel_id"] != cid for i in a_inbox["items"])

    # After B reads the channel, it drops out of B's inbox.
    read = client.post(
        f"/synapse/channels/{cid}/read", json={}, headers=user_b["headers"]
    )
    assert read.status_code == 204, read.text
    b_inbox_after = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert all(i["channel_id"] != cid for i in b_inbox_after["items"])


def test_directory_lists_other_company_users(client, user_a, user_b):
    # Search by user_b's email so the assertion is deterministic regardless of
    # how many other users share the (session-shared) test tenant — the
    # directory caps results at 200 ordered by email.
    directory = client.get(
        "/synapse/directory",
        params={"search": user_b["email"]},
        headers=user_a["headers"],
    ).json()
    ids = {u["id"] for u in directory}
    assert str(user_b["id"]) in ids
    assert str(user_a["id"]) not in ids  # excludes self


def test_join_public_channel(client, user_a, user_b):
    channel = client.post(
        "/synapse/channels", json={"name": "public-room"}, headers=user_a["headers"]
    ).json()
    cid = channel["id"]

    # B can discover and join it.
    discover = client.get(
        "/synapse/channels?discover=true", headers=user_b["headers"]
    ).json()
    assert any(c["id"] == cid for c in discover)

    joined = client.post(
        f"/synapse/channels/{cid}/join", json={}, headers=user_b["headers"]
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["is_member"] is True
    assert joined.json()["member_count"] == 2
