"""Tests for message edit/delete/reply and the channel invite flow."""


def _channel(client, headers, *, is_private=True, name="proj-x"):
    resp = client.post(
        "/synapse/channels",
        json={"name": name, "is_private": is_private},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _post(client, headers, cid, body, reply_to=None):
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body, "reply_to_id": reply_to},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Reply ───────────────────────────────────────────────────────────────────


def test_reply_to_preview_is_returned(client, user_a):
    ch = _channel(client, user_a["headers"], name="reply-room")
    first = _post(client, user_a["headers"], ch["id"], "original message")
    reply = _post(client, user_a["headers"], ch["id"], "a reply", reply_to=first["id"])
    assert reply["reply_to_id"] == first["id"]

    listed = client.get(
        f"/synapse/channels/{ch['id']}/messages", headers=user_a["headers"]
    ).json()
    reply_row = next(m for m in listed if m["id"] == reply["id"])
    assert reply_row["reply_to"] is not None
    assert reply_row["reply_to"]["id"] == first["id"]
    assert "original message" in (reply_row["reply_to"]["snippet"] or "")


# ── Edit ────────────────────────────────────────────────────────────────────


def test_author_can_edit_message(client, user_a):
    ch = _channel(client, user_a["headers"], name="edit-room")
    msg = _post(client, user_a["headers"], ch["id"], "typo here")
    resp = client.patch(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        json={"body": "fixed now"},
        headers=user_a["headers"],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["body"] == "fixed now"
    assert body["edited_at"] is not None


def test_non_author_cannot_edit(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="edit-guard")
    # add user_b so they're a member but not the author
    client.post(
        f"/synapse/channels/{ch['id']}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    msg = _post(client, user_a["headers"], ch["id"], "mine")
    resp = client.patch(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        json={"body": "hacked"},
        headers=user_b["headers"],
    )
    assert resp.status_code == 403


# ── Delete (soft) ─────────────────────────────────────────────────────────────


def test_author_can_soft_delete_message(client, user_a):
    ch = _channel(client, user_a["headers"], name="del-room")
    msg = _post(client, user_a["headers"], ch["id"], "delete me")
    resp = client.delete(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        headers=user_a["headers"],
    )
    assert resp.status_code == 204

    listed = client.get(
        f"/synapse/channels/{ch['id']}/messages", headers=user_a["headers"]
    ).json()
    row = next(m for m in listed if m["id"] == msg["id"])
    assert row["deleted_at"] is not None
    assert not row["body"]  # cleared


def test_channel_admin_can_delete_others_message(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="admin-del")
    client.post(
        f"/synapse/channels/{ch['id']}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    msg = _post(client, user_b["headers"], ch["id"], "from b")
    # user_a is the channel admin (creator)
    resp = client.delete(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        headers=user_a["headers"],
    )
    assert resp.status_code == 204


# ── Invites ──────────────────────────────────────────────────────────────────


def test_invite_appears_in_inbox_and_accept_joins(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="invite-room", is_private=True)
    invite_resp = client.post(
        f"/synapse/channels/{ch['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    assert invite_resp.status_code == 200, invite_resp.text

    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    invites = inbox.get("invites", [])
    mine = [i for i in invites if i["channel_id"] == ch["id"]]
    assert mine, f"expected an invite in inbox, got {inbox}"
    invite_id = mine[0]["invite_id"]
    assert mine[0]["invited_by"]["id"] == str(user_a["id"])

    accepted = client.post(
        f"/synapse/invites/{invite_id}/accept", headers=user_b["headers"]
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["is_member"] is True

    # The invite no longer shows as pending.
    inbox2 = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert ch["id"] not in [i["channel_id"] for i in inbox2.get("invites", [])]
    # And the channel now lists for user_b.
    mychannels = client.get("/synapse/channels", headers=user_b["headers"]).json()
    assert ch["id"] in [c["id"] for c in mychannels]


def test_decline_invite_removes_it(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="decline-room", is_private=True)
    client.post(
        f"/synapse/channels/{ch['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    invite_id = next(
        i["invite_id"] for i in inbox["invites"] if i["channel_id"] == ch["id"]
    )
    resp = client.post(
        f"/synapse/invites/{invite_id}/decline", headers=user_b["headers"]
    )
    assert resp.status_code == 204
    inbox2 = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert ch["id"] not in [i["channel_id"] for i in inbox2.get("invites", [])]


def test_cannot_invite_to_dm(client, user_a, user_b):
    dm = client.post(f"/synapse/dm/{user_b['id']}", headers=user_a["headers"]).json()
    resp = client.post(
        f"/synapse/channels/{dm['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422
