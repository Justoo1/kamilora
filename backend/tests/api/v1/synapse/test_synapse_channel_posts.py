"""Channel posts (ADR 0001 D4/D7 amendment, 2026-11-23): subjects,
announcements, moderation (who starts new posts), channel admins and the
Posts layout."""

from api.v1.synapse.models import MessageRevision


def _channel(client, user, name="posts"):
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


def _settings(client, user, cid, **body):
    return client.patch(
        f"/synapse/channels/{cid}/settings", json=body, headers=user["headers"]
    )


def _timeline(client, user, cid):
    return client.get(
        f"/synapse/channels/{cid}/messages", headers=user["headers"]
    ).json()


# ── Subjects and announcements ────────────────────────────────────────────────


def test_post_with_subject_and_announcement(client, user_a):
    cid = _channel(client, user_a)
    post = _post(client, user_a, cid, body="details", subject="  Release  ")
    news = _post(
        client, user_a, cid, body="all hands", subject="Town hall", is_announcement=True
    )
    assert post["subject"] == "Release"  # trimmed
    assert post["is_announcement"] is False
    assert news["is_announcement"] is True

    timeline = _timeline(client, user_a, cid)
    assert [(m["subject"], m["is_announcement"]) for m in timeline] == [
        ("Release", False),
        ("Town hall", True),
    ]


def test_announcement_needs_a_subject(client, user_a):
    cid = _channel(client, user_a)
    for subject in (None, "   "):
        resp = client.post(
            f"/synapse/channels/{cid}/messages",
            json={"body": "x", "is_announcement": True, "subject": subject},
            headers=user_a["headers"],
        )
        assert resp.status_code == 422
        assert "subject" in resp.json()["details"]["fields"]


def test_subject_too_long_is_refused(client, user_a):
    cid = _channel(client, user_a)
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "x", "subject": "s" * 201},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422


def test_no_subject_on_a_thread_reply_or_a_dm(client, user_a, user_b):
    cid = _channel(client, user_a)
    root = _post(client, user_a, cid, body="root")
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "r", "subject": "Nope", "thread_root_id": root["id"]},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422
    assert "subject" in resp.json()["details"]["fields"]

    dm = client.post(f"/synapse/dm/{user_b['id']}", headers=user_a["headers"]).json()
    resp = client.post(
        f"/synapse/channels/{dm['id']}/messages",
        json={"body": "hi", "subject": "Nope"},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422


def test_edit_subject_keeps_the_old_one(client, db, user_a):
    cid = _channel(client, user_a)
    post = _post(client, user_a, cid, body="text", subject="Old")
    url = f"/synapse/channels/{cid}/messages/{post['id']}"

    # Body-only edit leaves the subject alone.
    resp = client.patch(url, json={"body": "text 2"}, headers=user_a["headers"])
    assert resp.status_code == 200
    assert resp.json()["subject"] == "Old"

    resp = client.patch(
        url, json={"body": "text 2", "subject": "New"}, headers=user_a["headers"]
    )
    assert resp.json()["subject"] == "New"
    assert resp.json()["edited_at"] is not None

    resp = client.patch(
        url, json={"body": "text 2", "subject": None}, headers=user_a["headers"]
    )
    assert resp.json()["subject"] is None

    revs = (
        db.query(MessageRevision)
        .filter(MessageRevision.message_id == post["id"])
        .order_by(MessageRevision.created_at.asc(), MessageRevision.id.asc())
        .all()
    )
    assert [(r.body, r.subject) for r in revs] == [
        ("text", "Old"),
        ("text 2", "Old"),
        ("text 2", "New"),
    ]


def test_announcement_keeps_its_subject(client, user_a):
    cid = _channel(client, user_a)
    news = _post(client, user_a, cid, body="x", subject="News", is_announcement=True)
    resp = client.patch(
        f"/synapse/channels/{cid}/messages/{news['id']}",
        json={"body": "x", "subject": ""},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422
    assert "subject" in resp.json()["details"]["fields"]


def test_deleting_a_post_hides_its_subject(client, user_a):
    cid = _channel(client, user_a)
    post = _post(client, user_a, cid, body="x", subject="Secret plan")
    client.delete(
        f"/synapse/channels/{cid}/messages/{post['id']}", headers=user_a["headers"]
    )
    [row] = _timeline(client, user_a, cid)
    assert row["subject"] is None


def test_search_matches_the_subject(client, user_a):
    cid = _channel(client, user_a)
    _post(client, user_a, cid, body="see inside", subject="Quarterly audit")
    _post(client, user_a, cid, body="unrelated")
    hits = client.get(
        f"/synapse/channels/{cid}/messages/search",
        params={"q": "quarterly"},
        headers=user_a["headers"],
    ).json()
    assert [h["subject"] for h in hits] == ["Quarterly audit"]


# ── Moderation ────────────────────────────────────────────────────────────────


def test_moderated_channel_only_admins_start_posts(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    root = _post(client, user_a, cid, body="welcome")

    resp = _settings(client, user_a, cid, posting_policy="admins")
    assert resp.status_code == 200, resp.text
    assert resp.json()["posting_policy"] == "admins"
    assert resp.json()["can_post"] is True  # the admin

    detail = client.get(f"/synapse/channels/{cid}", headers=user_b["headers"]).json()
    assert detail["posting_policy"] == "admins"
    assert detail["can_post"] is False

    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "new topic"},
        headers=user_b["headers"],
    )
    assert resp.status_code == 403
    # Replying in a thread is still open to everyone.
    _post(client, user_b, cid, body="thanks", thread_root_id=root["id"])

    resp = client.post(
        "/synapse/share",
        json={"channel_id": cid, "res_model": "anything", "res_id": root["id"]},
        headers=user_b["headers"],
    )
    assert resp.status_code == 403

    # Back to everyone.
    _settings(client, user_a, cid, posting_policy="everyone")
    _post(client, user_b, cid, body="new topic")


def test_only_admins_change_settings(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    assert _settings(client, user_b, cid, layout="posts").status_code == 403

    dm = client.post(f"/synapse/dm/{user_b['id']}", headers=user_a["headers"]).json()
    assert _settings(client, user_a, dm["id"], layout="posts").status_code == 400

    assert _settings(client, user_a, cid, layout="bogus").status_code == 422


def test_moderation_does_not_apply_to_group_chats(client, db, user_a, user_b):
    from api.v1.synapse.models import Channel, ChannelType, PostingPolicy

    cid = _channel(client, user_a)
    channel = db.get(Channel, cid)
    channel.channel_type = ChannelType.group
    channel.posting_policy = PostingPolicy.admins  # stale value from a channel
    db.commit()
    _join(client, user_b, cid)
    client.post(
        f"/synapse/channels/{cid}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    _post(client, user_b, cid, body="hi")


# ── Channel admins ────────────────────────────────────────────────────────────


def _set_admin(client, actor, cid, user, is_admin):
    return client.put(
        f"/synapse/channels/{cid}/members/{user['id']}/admin",
        json={"is_admin": is_admin},
        headers=actor["headers"],
    )


def test_admin_can_make_a_moderator(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    _settings(client, user_a, cid, posting_policy="admins")

    # A plain member can't promote themselves.
    assert _set_admin(client, user_b, cid, user_b, True).status_code == 403

    resp = _set_admin(client, user_a, cid, user_b, True)
    assert resp.status_code == 200, resp.text
    admins = {m["id"] for m in resp.json()["members"] if m["is_admin"]}
    assert admins == {str(user_a["id"]), str(user_b["id"])}
    _post(client, user_b, cid, body="now I can")

    # Two admins: one may step down; the last one can't.
    assert _set_admin(client, user_a, cid, user_a, False).status_code == 200
    resp = _set_admin(client, user_b, cid, user_b, False)
    assert resp.status_code == 409
    assert "at least one admin" in resp.json()["message"]


def test_set_admin_on_non_member_is_404(client, user_a, user_b):
    cid = _channel(client, user_a)
    assert _set_admin(client, user_a, cid, user_b, True).status_code == 404


# ── Posts layout ──────────────────────────────────────────────────────────────


def test_posts_layout_carries_latest_replies(client, user_a, user_b):
    cid = _channel(client, user_a)
    _join(client, user_b, cid)
    root = _post(client, user_a, cid, body="topic", subject="Topic")
    for text in ("one", "two", "three"):
        _post(client, user_b, cid, body=text, thread_root_id=root["id"])

    # Chat layout: no previews (the thread pane loads replies itself).
    [row] = _timeline(client, user_a, cid)
    assert row["thread"]["reply_count"] == 3
    assert row["thread"]["recent_replies"] == []

    resp = _settings(client, user_a, cid, layout="posts")
    assert resp.json()["layout"] == "posts"
    [row] = _timeline(client, user_a, cid)
    previews = row["thread"]["recent_replies"]
    assert [p["snippet"] for p in previews] == ["two", "three"]  # latest, oldest first
    assert previews[0]["author"]["id"] == str(user_b["id"])


def test_posts_layout_previews_are_per_root(client, user_a):
    cid = _channel(client, user_a)
    _settings(client, user_a, cid, layout="posts")
    first = _post(client, user_a, cid, body="first")
    second = _post(client, user_a, cid, body="second")
    _post(client, user_a, cid, body="a", thread_root_id=first["id"])
    _post(client, user_a, cid, body="b", thread_root_id=second["id"])
    rows = {m["id"]: m for m in _timeline(client, user_a, cid)}
    assert [p["snippet"] for p in rows[first["id"]]["thread"]["recent_replies"]] == [
        "a"
    ]
    assert [p["snippet"] for p in rows[second["id"]]["thread"]["recent_replies"]] == [
        "b"
    ]
