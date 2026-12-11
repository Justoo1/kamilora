"""Phase 2 (ADR 0001 D2–D5): attachments, reactions, threads, typing."""

from datetime import UTC, datetime, timedelta

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 64


def _channel(client, user, name="phase2"):
    return client.post(
        "/synapse/channels", json={"name": name}, headers=user["headers"]
    ).json()["id"]


def _join(client, user, cid):
    client.post(f"/synapse/channels/{cid}/join", headers=user["headers"])


def _upload(client, user, cid, name, data, ctype="application/octet-stream"):
    return client.post(
        f"/synapse/channels/{cid}/attachments",
        files={"file": (name, data, ctype)},
        headers=user["headers"],
    )


def _post(client, user, cid, **body):
    resp = client.post(
        f"/synapse/channels/{cid}/messages", json=body, headers=user["headers"]
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Attachments ───────────────────────────────────────────────────────────────


def test_upload_post_and_download(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    up = _upload(client, user_a, cid, "../../etc/photo.png", PNG, "image/png")
    assert up.status_code == 201, up.text
    att = up.json()
    assert att["file_name"] == "photo.png"  # path stripped
    assert att["is_image"] is True

    # A message may carry only files.
    msg = _post(client, user_a, cid, body="", attachment_ids=[att["id"]])
    assert [a["id"] for a in msg["attachments"]] == [att["id"]]

    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_b["headers"])
    assert dl.status_code == 200
    assert dl.content == PNG
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.headers["content-disposition"].startswith("inline")

    files = client.get(f"/synapse/channels/{cid}/files", headers=user_b["headers"])
    assert files.status_code == 200, files.text
    assert [f["id"] for f in files.json()["items"]] == [att["id"]]


def test_type_is_read_from_bytes_not_name(client, user_a):
    cid = _channel(client, user_a)
    html = b"<html><script>alert(1)</script></html>"
    resp = _upload(client, user_a, cid, "innocent.png", html, "image/png")
    assert resp.status_code == 422
    assert "can't be attached" in resp.json()["details"]["fields"]["file"]


def test_upload_size_limit(client, user_a):
    cid = _channel(client, user_a)
    big = b"a" * (4 * 1024 * 1024 + 1)
    resp = _upload(client, user_a, cid, "big.txt", big, "text/plain")
    assert resp.status_code == 422
    assert "4 MB" in resp.json()["details"]["fields"]["file"]


def test_non_member_cannot_download_or_attach(client, user_a, user_b):
    # A private group user_b isn't in.
    group = client.post(
        "/synapse/channels",
        json={"name": "secret", "is_private": True},
        headers=user_a["headers"],
    ).json()["id"]
    att = _upload(client, user_a, group, "a.png", PNG, "image/png").json()
    _post(client, user_a, group, body="see file", attachment_ids=[att["id"]])
    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_b["headers"])
    assert dl.status_code == 404

    # Someone else's staged upload can't be attached to your message.
    cid = _channel(client, user_a, "shared")
    _join(client, user_b, cid)
    staged = _upload(client, user_a, cid, "b.png", PNG, "image/png").json()
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "mine now", "attachment_ids": [staged["id"]]},
        headers=user_b["headers"],
    )
    assert resp.status_code == 422


def test_empty_message_without_files_is_refused(client, user_a):
    cid = _channel(client, user_a)
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "  "},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422


# ── Reactions ─────────────────────────────────────────────────────────────────


def test_reaction_toggle_and_allowlist(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    mid = _post(client, user_a, cid, body="nice")["id"]
    url = f"/synapse/channels/{cid}/messages/{mid}/reactions"

    on = client.post(url, json={"emoji": "👍"}, headers=user_b["headers"])
    assert on.status_code == 200, on.text
    assert on.json()[0]["count"] == 1
    assert on.json()[0]["user_ids"] == [str(user_b["id"])]

    listed = client.get(f"/synapse/channels/{cid}/messages", headers=user_a["headers"])
    assert listed.json()[0]["reactions"][0]["emoji"] == "👍"

    off = client.post(url, json={"emoji": "👍"}, headers=user_b["headers"])
    assert off.json() == []

    bad = client.post(url, json={"emoji": "hello"}, headers=user_b["headers"])
    assert bad.status_code == 422


# ── Threads ───────────────────────────────────────────────────────────────────


def test_thread_replies_stay_out_of_timeline_and_unread(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    root = _post(client, user_b, cid, body="question?")
    client.post(f"/synapse/channels/{cid}/read", json={}, headers=user_b["headers"])
    _post(client, user_a, cid, body="answer", thread_root_id=root["id"])

    timeline = client.get(
        f"/synapse/channels/{cid}/messages", headers=user_b["headers"]
    ).json()
    assert [m["body"] for m in timeline] == ["question?"]
    assert timeline[0]["thread"]["reply_count"] == 1
    assert timeline[0]["thread"]["following"] is True  # root author auto-follows

    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert all(i["channel_id"] != cid for i in inbox["items"])  # no channel unread
    assert [(t["root_id"], t["unread_count"]) for t in inbox["threads"]] == [
        (root["id"], 1)
    ]

    thread = client.get(
        f"/synapse/channels/{cid}/threads/{root['id']}", headers=user_b["headers"]
    ).json()
    assert [r["body"] for r in thread["replies"]] == ["answer"]

    client.post(
        f"/synapse/channels/{cid}/threads/{root['id']}/read", headers=user_b["headers"]
    )
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert inbox["threads"] == []


def test_no_reply_to_a_reply(client, user_a):
    cid = _channel(client, user_a)
    root = _post(client, user_a, cid, body="root")
    reply = _post(client, user_a, cid, body="r1", thread_root_id=root["id"])
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "r2", "thread_root_id": reply["id"]},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422


def test_purge_keeps_root_with_fresh_replies(client, db, user_a, seeded_company):
    from api.v1.synapse.models import ChannelMessage
    from api.v1.synapse.tasks import _purge_company

    cid = _channel(client, user_a)
    root = _post(client, user_a, cid, body="old root")
    old_reply = _post(client, user_a, cid, body="old reply", thread_root_id=root["id"])
    _post(client, user_a, cid, body="new reply", thread_root_id=root["id"])
    old = datetime.now(UTC) - timedelta(days=400)
    db.query(ChannelMessage).filter(
        ChannelMessage.id.in_([root["id"], old_reply["id"]])
    ).update({ChannelMessage.created_at: old}, synchronize_session=False)
    db.commit()

    _purge_company(db, seeded_company.id, datetime.now(UTC) - timedelta(days=30))
    db.expire_all()

    kept = db.get(ChannelMessage, root["id"])
    assert kept is not None  # its newest reply is still in date
    assert kept.thread_reply_count == 1  # recounted after the old reply went
    assert db.get(ChannelMessage, old_reply["id"]) is None


# ── Typing ────────────────────────────────────────────────────────────────────


def test_typing_is_member_only(client, user_a, user_b):
    group = client.post(
        "/synapse/channels",
        json={"name": "typing", "is_private": True},
        headers=user_a["headers"],
    ).json()["id"]
    ok = client.post(f"/synapse/channels/{group}/typing", headers=user_a["headers"])
    assert ok.status_code == 204
    denied = client.post(f"/synapse/channels/{group}/typing", headers=user_b["headers"])
    assert denied.status_code == 403
