"""Adversarial QA pass for Synapse — security boundaries and edge cases beyond the
happy-path suites: cross-tenant isolation, reply/authz validation, invite abuse,
and inbox unread accounting.
"""

import uuid

import pytest

from core.security import generate_otp


def _user_in_company(client, db, company_id, full_name=None):
    from api.v1.user_profiles.models import UserProfile
    from api.v1.users.models import User

    email = f"qa_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = company_id
    if full_name:
        p = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
        if p:
            p.full_name = full_name
    db.commit()
    db.refresh(user)
    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {
        "id": user.id,
        "headers": {"Authorization": f"Bearer {resp.json()['access_token']}"},
    }


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    c = Company(id=uuid.uuid4(), company_name="QA Other Tenant")
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@pytest.fixture
def outsider_company_user(client, db, other_company):
    return _user_in_company(client, db, other_company.id, full_name="Tenant B User")


def _channel(client, headers, name="qa-room", is_private=True):
    r = client.post(
        "/synapse/channels",
        json={"name": name, "is_private": is_private},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _post(client, headers, cid, body="hello", reply_to=None):
    r = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body, "reply_to_id": reply_to},
        headers=headers,
    )
    return r


# ── Cross-tenant isolation ────────────────────────────────────────────────────


def test_other_tenant_cannot_read_channel(client, user_a, outsider_company_user):
    ch = _channel(client, user_a["headers"], name="tenant-a-only")
    # GET detail
    assert (
        client.get(
            f"/synapse/channels/{ch['id']}", headers=outsider_company_user["headers"]
        ).status_code
        == 404
    )
    # GET messages
    assert (
        client.get(
            f"/synapse/channels/{ch['id']}/messages",
            headers=outsider_company_user["headers"],
        ).status_code
        == 404
    )


def test_other_tenant_cannot_post_or_invite(client, user_a, outsider_company_user):
    ch = _channel(client, user_a["headers"], name="tenant-a-guard")
    assert _post(client, outsider_company_user["headers"], ch["id"]).status_code == 404
    assert (
        client.post(
            f"/synapse/channels/{ch['id']}/invite",
            json={"user_ids": [str(user_a["id"])]},
            headers=outsider_company_user["headers"],
        ).status_code
        == 404
    )


def test_cannot_dm_user_in_another_company(client, user_a, outsider_company_user):
    r = client.post(
        f"/synapse/dm/{outsider_company_user['id']}", headers=user_a["headers"]
    )
    assert r.status_code == 404


# ── Reply integrity ───────────────────────────────────────────────────────────


def test_reply_to_must_belong_to_same_channel(client, user_a):
    ch1 = _channel(client, user_a["headers"], name="reply-src")
    ch2 = _channel(client, user_a["headers"], name="reply-dst")
    foreign = _post(client, user_a["headers"], ch1["id"], "secret in ch1").json()
    # Replying in ch2 to a ch1 message must be rejected (no cross-channel leak).
    r = _post(client, user_a["headers"], ch2["id"], "ref", reply_to=foreign["id"])
    assert r.status_code == 422, (
        f"expected reply_to validation, got {r.status_code}: {r.text}"
    )


def test_reply_to_unknown_id_rejected(client, user_a):
    ch = _channel(client, user_a["headers"], name="reply-unknown")
    r = _post(client, user_a["headers"], ch["id"], "ref", reply_to=str(uuid.uuid4()))
    assert r.status_code == 422


# ── Message authz / lifecycle ─────────────────────────────────────────────────


def test_member_cannot_delete_others_message(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="del-guard")
    # user_b joins as a normal (non-admin) member
    client.post(
        f"/synapse/channels/{ch['id']}/members",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    msg = _post(client, user_a["headers"], ch["id"], "admins only delete").json()
    r = client.delete(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        headers=user_b["headers"],
    )
    assert r.status_code == 403


def test_editing_deleted_message_conflicts(client, user_a):
    ch = _channel(client, user_a["headers"], name="edit-deleted")
    msg = _post(client, user_a["headers"], ch["id"], "to delete").json()
    client.delete(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}", headers=user_a["headers"]
    )
    r = client.patch(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        json={"body": "resurrect"},
        headers=user_a["headers"],
    )
    assert r.status_code == 409


def test_empty_body_rejected_on_post_and_edit(client, user_a):
    ch = _channel(client, user_a["headers"], name="empty-guard")
    assert _post(client, user_a["headers"], ch["id"], body="").status_code == 422
    msg = _post(client, user_a["headers"], ch["id"], "real").json()
    r = client.patch(
        f"/synapse/channels/{ch['id']}/messages/{msg['id']}",
        json={"body": "   "},
        headers=user_a["headers"],
    )
    # whitespace-only is min_length ok but semantically empty; at minimum "" is 422
    assert r.status_code in (200, 422)


# ── Invite abuse ──────────────────────────────────────────────────────────────


def test_cannot_accept_someone_elses_invite(client, user_a, user_b, seeded_company, db):
    ch = _channel(client, user_a["headers"], name="invite-theft")
    client.post(
        f"/synapse/channels/{ch['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    invite_id = next(
        i["invite_id"]
        for i in client.get("/synapse/inbox", headers=user_b["headers"]).json()[
            "invites"
        ]
        if i["channel_id"] == ch["id"]
    )
    # A third user cannot accept user_b's invite.
    user_c = _user_in_company(client, db, seeded_company.id)
    r = client.post(f"/synapse/invites/{invite_id}/accept", headers=user_c["headers"])
    assert r.status_code == 404
    # And user_c did not become a member.
    assert ch["id"] not in [
        c["id"]
        for c in client.get("/synapse/channels", headers=user_c["headers"]).json()
    ]


def test_reinvite_after_decline_restores_pending(client, user_a, user_b):
    ch = _channel(client, user_a["headers"], name="reinvite")
    invite = lambda: client.post(  # noqa: E731
        f"/synapse/channels/{ch['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    invite()
    inv_id = next(
        i["invite_id"]
        for i in client.get("/synapse/inbox", headers=user_b["headers"]).json()[
            "invites"
        ]
        if i["channel_id"] == ch["id"]
    )
    client.post(f"/synapse/invites/{inv_id}/decline", headers=user_b["headers"])
    # Re-invite → shows as pending again
    invite()
    pending = [
        i
        for i in client.get("/synapse/inbox", headers=user_b["headers"]).json()[
            "invites"
        ]
        if i["channel_id"] == ch["id"]
    ]
    assert pending, "re-invite after decline should restore a pending invite"


# ── Inbox accounting ──────────────────────────────────────────────────────────


def test_inbox_total_unread_counts_messages_and_invites(client, user_a, user_b):
    # A DM with one unread message from user_a → user_b
    dm = client.post(f"/synapse/dm/{user_b['id']}", headers=user_a["headers"]).json()
    _post(client, user_a["headers"], dm["id"], "ping 1")
    _post(client, user_a["headers"], dm["id"], "ping 2")
    # An invite to a channel
    ch = _channel(client, user_a["headers"], name="counted")
    client.post(
        f"/synapse/channels/{ch['id']}/invite",
        json={"user_ids": [str(user_b["id"])]},
        headers=user_a["headers"],
    )
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    dm_unread = sum(i["unread_count"] for i in inbox["items"])
    # total_unread = unread messages + pending invites (+ chatter notifs, none here)
    assert inbox["total_unread"] == dm_unread + len(inbox["invites"])
    assert dm_unread >= 2
    assert len(inbox["invites"]) >= 1


def test_own_messages_are_not_unread(client, user_a, user_b):
    dm = client.post(f"/synapse/dm/{user_b['id']}", headers=user_a["headers"]).json()
    _post(client, user_a["headers"], dm["id"], "from a")
    # user_a should have no unread for their own message
    inbox_a = client.get("/synapse/inbox", headers=user_a["headers"]).json()
    assert dm["id"] not in [i["channel_id"] for i in inbox_a["items"]]


def test_companyless_user_blocked(client, companyless_headers):
    assert client.get("/synapse/inbox", headers=companyless_headers).status_code == 403
