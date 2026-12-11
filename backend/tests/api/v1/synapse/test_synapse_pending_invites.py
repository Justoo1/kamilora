"""People invited to a channel who haven't joined yet are visible to its
members, can't be invited twice, and the inviter (or an admin) can cancel."""

import pytest

from tests.api.v1.synapse.conftest import _make_synapse_user


@pytest.fixture
def user_c(client, db, seeded_company):
    return _make_synapse_user(client, db, seeded_company, full_name="Cara Tester")


def _private(client, user, name="invites"):
    return client.post(
        "/synapse/channels",
        json={"name": name, "is_private": True},
        headers=user["headers"],
    ).json()["id"]


def _invite(client, user, cid, *people):
    return client.post(
        f"/synapse/channels/{cid}/invite",
        json={"user_ids": [str(p["id"]) for p in people]},
        headers=user["headers"],
    )


def _pending(client, user, cid):
    detail = client.get(f"/synapse/channels/{cid}", headers=user["headers"]).json()
    return {p["user"]["id"]: p for p in detail["pending_invites"]}


def test_pending_invite_is_shown_until_accepted(client, user_a, user_b):
    cid = _private(client, user_a)
    resp = _invite(client, user_a, cid, user_b)
    assert resp.status_code == 200, resp.text
    pending = {p["user"]["id"]: p for p in resp.json()["pending_invites"]}
    assert pending[str(user_b["id"])]["invited_by"]["id"] == str(user_a["id"])
    assert pending[str(user_b["id"])]["invited_at"]

    invite_id = pending[str(user_b["id"])]["invite_id"]
    client.post(f"/synapse/invites/{invite_id}/accept", headers=user_b["headers"])
    assert _pending(client, user_a, cid) == {}


def test_inviting_twice_keeps_one_invite(client, user_a, user_b, user_c):
    cid = _private(client, user_a)
    _invite(client, user_a, cid, user_c)
    client.post(
        f"/synapse/channels/{cid}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    first = _pending(client, user_a, cid)[str(user_c["id"])]
    # Someone else tries again: no new invite, the original inviter stays.
    _invite(client, user_b, cid, user_c)
    again = _pending(client, user_a, cid)[str(user_c["id"])]
    assert again["invite_id"] == first["invite_id"]
    assert again["invited_by"]["id"] == str(user_a["id"])
    inbox = client.get("/synapse/inbox", headers=user_c["headers"]).json()
    assert len([i for i in inbox["invites"] if i["channel_id"] == cid]) == 1


def test_cancel_rules(client, user_a, user_b, user_c):
    cid = _private(client, user_a)
    client.post(
        f"/synapse/channels/{cid}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    _invite(client, user_a, cid, user_c)
    invite_id = _pending(client, user_a, cid)[str(user_c["id"])]["invite_id"]
    url = f"/synapse/channels/{cid}/invites/{invite_id}"
    # user_b is a member but neither the inviter nor an admin.
    assert client.delete(url, headers=user_b["headers"]).status_code == 403
    resp = client.delete(url, headers=user_a["headers"])
    assert resp.status_code == 200
    assert resp.json()["pending_invites"] == []
    inbox = client.get("/synapse/inbox", headers=user_c["headers"]).json()
    assert all(i["channel_id"] != cid for i in inbox["invites"])
    assert client.delete(url, headers=user_a["headers"]).status_code == 404


def test_declined_person_can_be_invited_again(client, user_a, user_b):
    cid = _private(client, user_a)
    _invite(client, user_a, cid, user_b)
    invite_id = _pending(client, user_a, cid)[str(user_b["id"])]["invite_id"]
    client.post(f"/synapse/invites/{invite_id}/decline", headers=user_b["headers"])
    assert _pending(client, user_a, cid) == {}
    _invite(client, user_a, cid, user_b)
    assert str(user_b["id"]) in _pending(client, user_a, cid)
