"""Top-bar messaging menu: the last message's author on each chat, and the
list of followed threads (read or not) behind its "Thread" filter."""


def _channel(client, user, name="menu"):
    return client.post(
        "/synapse/channels", json={"name": name}, headers=user["headers"]
    ).json()["id"]


def _join(client, user, cid):
    client.post(f"/synapse/channels/{cid}/join", headers=user["headers"])


def _post(client, user, cid, **body):
    resp = client.post(
        f"/synapse/channels/{cid}/messages", json=body, headers=user["headers"]
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _summary(client, user, cid):
    chats = client.get("/synapse/channels", headers=user["headers"]).json()
    return next(c for c in chats if c["id"] == cid)


def test_channel_summary_names_the_last_author(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    assert _summary(client, user_a, cid)["last_author"] is None  # no messages yet

    _post(client, user_a, cid, body="first")
    _post(client, user_b, cid, body="second")

    s = _summary(client, user_a, cid)
    assert s["last_message"] == "second"
    assert s["last_author"]["id"] == str(user_b["id"])
    assert s["last_author"]["full_name"] == "Bob Tester"


def test_thread_reply_does_not_become_the_last_author(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    root = _post(client, user_a, cid, body="root")
    _post(client, user_b, cid, body="in thread", thread_root_id=root["id"])

    s = _summary(client, user_a, cid)
    assert s["last_message"] == "root"
    assert s["last_author"]["id"] == str(user_a["id"])


def test_followed_threads_lists_read_and_unread(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    older = _post(client, user_a, cid, body="older question")
    newer = _post(client, user_a, cid, body="newer question")
    _post(client, user_b, cid, body="old answer", thread_root_id=older["id"])
    _post(client, user_b, cid, body="new answer", thread_root_id=newer["id"])

    # Read one of them: it stays on the list, with no unread.
    client.post(
        f"/synapse/channels/{cid}/threads/{older['id']}/read",
        headers=user_a["headers"],
    )

    threads = client.get("/synapse/threads", headers=user_a["headers"]).json()
    assert [t["root_id"] for t in threads] == [newer["id"], older["id"]]
    first = threads[0]
    assert first["channel_id"] == cid
    assert first["channel_name"] == "menu"
    assert first["root_preview"] == "newer question"
    assert first["reply_count"] == 1
    assert first["last_reply"] == "new answer"
    assert first["last_reply_author"]["id"] == str(user_b["id"])
    assert first["unread_count"] == 1
    assert threads[1]["unread_count"] == 0

    # The replier follows too, and their own reply is never unread to them.
    threads_b = client.get("/synapse/threads", headers=user_b["headers"]).json()
    assert {t["root_id"]: t["unread_count"] for t in threads_b} == {
        newer["id"]: 0,
        older["id"]: 0,
    }


def test_followed_threads_skips_unfollowed_and_left_chats(client, user_a, user_b):
    cid = _channel(client, user_a, name="left")
    _join(client, user_b, cid)
    root = _post(client, user_a, cid, body="q")
    _post(client, user_b, cid, body="a", thread_root_id=root["id"])

    client.delete(
        f"/synapse/channels/{cid}/threads/{root['id']}/follow",
        headers=user_a["headers"],
    )
    threads = client.get("/synapse/threads", headers=user_a["headers"]).json()
    assert all(t["root_id"] != root["id"] for t in threads)

    left = client.delete(
        f"/synapse/channels/{cid}/members/{user_b['id']}", headers=user_b["headers"]
    )
    assert left.status_code == 204, left.text
    threads = client.get("/synapse/threads", headers=user_b["headers"]).json()
    assert all(t["root_id"] != root["id"] for t in threads)


def test_followed_threads_limit_is_bounded(client, user_a):
    resp = client.get("/synapse/threads?limit=101", headers=user_a["headers"])
    assert resp.status_code == 422
