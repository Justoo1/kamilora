"""Compliance (ADR 0001 D1): edits/deletes keep the prior text as revisions,
readable only with the Synapse ``audit`` verb; a channel on legal hold is
exempt from auto-delete and can't be deleted."""

from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture
def auditor(db, user_b, seeded_company):
    """user_b plus the Synapse Admin group (which carries ``audit``)."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "synapse", SecurityGroup.name == "Synapse Admin"
        )
        .first()
    )
    assert group is not None, "synapse groups are synced at startup"
    assert "audit" in group.permissions.split(",")
    db.add(
        UserGroup(user_id=user_b["id"], group_id=group.id, company_id=seeded_company.id)
    )
    db.commit()
    return user_b


def _channel(client, user, name="compliance"):
    return client.post(
        "/synapse/channels", json={"name": name}, headers=user["headers"]
    ).json()["id"]


def _post(client, user, cid, body):
    return client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body},
        headers=user["headers"],
    ).json()


def test_edits_and_delete_keep_prior_text(client, user_a, auditor):
    cid = _channel(client, user_a)
    mid = _post(client, user_a, cid, "first draft")["id"]
    url = f"/synapse/channels/{cid}/messages/{mid}"
    client.patch(url, json={"body": "second"}, headers=user_a["headers"])
    client.patch(url, json={"body": "third"}, headers=user_a["headers"])
    client.delete(url, headers=user_a["headers"])

    history = client.get(f"{url}/revisions", headers=auditor["headers"])
    assert history.status_code == 200, history.text
    assert [(r["kind"], r["body"]) for r in history.json()] == [
        ("original", "first draft"),
        ("edit", "second"),
        ("delete", "third"),
    ]
    assert history.json()[0]["actor"]["id"] == str(user_a["id"])


def test_unchanged_edit_adds_no_revision(client, user_a, auditor):
    cid = _channel(client, user_a)
    mid = _post(client, user_a, cid, "same")["id"]
    url = f"/synapse/channels/{cid}/messages/{mid}"
    resp = client.patch(url, json={"body": "same"}, headers=user_a["headers"])
    assert resp.status_code == 200
    assert resp.json()["edited_at"] is None
    assert client.get(f"{url}/revisions", headers=auditor["headers"]).json() == []


def test_history_needs_audit(client, user_a):
    cid = _channel(client, user_a)
    mid = _post(client, user_a, cid, "hi")["id"]
    resp = client.get(
        f"/synapse/channels/{cid}/messages/{mid}/revisions", headers=user_a["headers"]
    )
    assert resp.status_code == 403


def test_hold_requires_reason_and_is_logged(client, user_a, auditor):
    cid = _channel(client, user_a)
    blank = client.post(
        f"/synapse/channels/{cid}/legal-hold",
        json={"reason": "   "},
        headers=auditor["headers"],
    )
    assert blank.status_code == 422

    denied = client.post(
        f"/synapse/channels/{cid}/legal-hold",
        json={"reason": "Study 42 inspection"},
        headers=user_a["headers"],
    )
    assert denied.status_code == 403

    placed = client.post(
        f"/synapse/channels/{cid}/legal-hold",
        json={"reason": "Study 42 inspection"},
        headers=auditor["headers"],
    )
    assert placed.status_code == 201, placed.text
    detail = client.get(f"/synapse/channels/{cid}", headers=user_a["headers"]).json()
    assert detail["legal_hold"]["reason"] == "Study 42 inspection"

    again = client.post(
        f"/synapse/channels/{cid}/legal-hold",
        json={"reason": "twice"},
        headers=auditor["headers"],
    )
    assert again.status_code == 409

    held = client.get(
        "/synapse/settings/legal-holds", headers=auditor["headers"]
    ).json()
    assert any(h["channel_id"] == cid for h in held)

    released = client.post(
        f"/synapse/channels/{cid}/legal-hold/release",
        json={"reason": "Inspection closed"},
        headers=auditor["headers"],
    )
    assert released.status_code == 204
    events = client.get(
        f"/synapse/channels/{cid}/legal-hold/events", headers=auditor["headers"]
    ).json()
    assert [(e["action"], e["reason"]) for e in events] == [
        ("released", "Inspection closed"),
        ("placed", "Study 42 inspection"),
    ]


def test_held_channel_cannot_be_deleted(client, user_a, auditor):
    cid = _channel(client, user_a)
    client.post(
        f"/synapse/channels/{cid}/legal-hold",
        json={"reason": "Keep"},
        headers=auditor["headers"],
    )
    resp = client.delete(f"/synapse/channels/{cid}", headers=user_a["headers"])
    assert resp.status_code == 409
    assert "legal hold" in resp.text


def test_purge_skips_held_channels(client, db, user_a, auditor, seeded_company):
    from api.v1.synapse.models import ChannelMessage
    from api.v1.synapse.tasks import _purge_company

    held = _channel(client, user_a, "held")
    free = _channel(client, user_a, "free")
    _post(client, user_a, held, "keep me")
    _post(client, user_a, free, "purge me")
    client.post(
        f"/synapse/channels/{held}/legal-hold",
        json={"reason": "GLP"},
        headers=auditor["headers"],
    )
    old = datetime.now(UTC) - timedelta(days=400)
    db.query(ChannelMessage).filter(ChannelMessage.channel_id.in_([held, free])).update(
        {ChannelMessage.created_at: old}, synchronize_session=False
    )
    db.commit()

    _purge_company(db, seeded_company.id, datetime.now(UTC) - timedelta(days=30))

    remaining = {
        str(m.channel_id)
        for m in db.query(ChannelMessage).filter(
            ChannelMessage.channel_id.in_([held, free])
        )
    }
    assert remaining == {held}
