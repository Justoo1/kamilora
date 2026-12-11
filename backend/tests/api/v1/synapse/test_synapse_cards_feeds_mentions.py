"""Phase 4 (ADR 0001 D9, D10, D15): record cards, sharing, feeds, @mentions."""

import re
import uuid

import pytest


def _channel(client, user, name="phase4"):
    return client.post(
        "/synapse/channels", json={"name": name}, headers=user["headers"]
    ).json()["id"]


def _post(client, user, cid, body, **extra):
    resp = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": body, **extra},
        headers=user["headers"],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture
def partner(db, seeded_company):
    from api.v1.partners.models import Partner

    p = Partner(
        company_id=seeded_company.id, name=f"PTN-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@pytest.fixture
def partners_reader(db, user_b, seeded_company):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(SecurityGroup.app_name == "partners")
        .filter(SecurityGroup.permissions.like("%read%"))
        .first()
    )
    assert group is not None
    db.add(
        UserGroup(user_id=user_b["id"], group_id=group.id, company_id=seeded_company.id)
    )
    db.commit()
    return user_b


# ── Record cards ──────────────────────────────────────────────────────────────


def test_pasted_link_becomes_a_card_per_viewer(
    client, user_a, partners_reader, partner
):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=partners_reader["headers"])
    msg = _post(
        client,
        user_a,
        cid,
        f"see https://kamilora.example.com/partners/{partner.id} please",
    )
    assert msg["record_refs"] == [{"res_model": "partners", "res_id": str(partner.id)}]

    body = {"refs": msg["record_refs"]}
    # user_a has no partners group → restricted, nothing of the record leaks.
    restricted = client.post(
        "/synapse/records/resolve", json=body, headers=user_a["headers"]
    ).json()[0]
    assert restricted["accessible"] is False
    assert restricted["title"] is None and restricted["href"] is None

    card = client.post(
        "/synapse/records/resolve", json=body, headers=partners_reader["headers"]
    ).json()[0]
    assert card["accessible"] is True
    assert card["title"] == partner.name
    assert card["href"] == f"/partners/{partner.id}"


def test_typed_number_becomes_a_card(client, monkeypatch, user_a, partner):
    from api.v1.synapse import record_links

    rule = record_links._NumberRule(
        prefix="PTN-",
        res_model="partners",
        pattern=re.compile(r"(?<![\w/-])PTN-[0-9A-Z][0-9A-Za-z/-]*"),
    )
    monkeypatch.setattr(record_links, "_number_rules", lambda: [rule])
    cid = _channel(client, user_a)
    msg = _post(client, user_a, cid, f"Re {partner.name}, and PTN-NOPE9 doesn't exist.")
    assert msg["record_refs"] == [{"res_model": "partners", "res_id": str(partner.id)}]


def test_unknown_or_deleted_record_is_not_found(client, user_a):
    resp = client.post(
        "/synapse/records/resolve",
        json={"refs": [{"res_model": "partners", "res_id": str(uuid.uuid4())}]},
        headers=user_a["headers"],
    ).json()
    assert resp[0]["found"] is False


def _share(client, user, cid, partner, comment="FYI"):
    return client.post(
        "/synapse/share",
        json={
            "channel_id": cid,
            "res_model": "partners",
            "res_id": str(partner.id),
            "comment": comment,
        },
        headers=user["headers"],
    )


def _check(client, user, cid, partner):
    return client.get(
        "/synapse/share/check",
        params={"channel_id": cid, "res_model": "partners", "res_id": str(partner.id)},
        headers=user["headers"],
    )


def test_share_needs_read_access(client, user_a, partners_reader, partner):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=partners_reader["headers"])
    assert _share(client, user_a, cid, partner).status_code == 404
    assert _check(client, user_a, cid, partner).status_code == 404


def test_share_reaches_a_chat_where_everyone_can_open_it(
    client, partners_reader, partner
):
    cid = _channel(client, partners_reader)
    check = _check(client, partners_reader, cid, partner)
    assert check.status_code == 200, check.text
    assert check.json() == {"allowed": True, "blocked": [], "message": None}
    shared = _share(client, partners_reader, cid, partner)
    assert shared.status_code == 201, shared.text
    assert shared.json()["body"] == "FYI"
    assert shared.json()["record_refs"][0]["res_id"] == str(partner.id)


def test_share_to_a_group_with_someone_who_cannot_open_it_is_refused(
    client, user_a, partners_reader, partner
):
    """Alice has no Partners access: the dialog hears it as soon as the chat is
    picked, and the share is refused under the chat field, nothing posted."""
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=partners_reader["headers"])

    check = _check(client, partners_reader, cid, partner).json()
    assert check["allowed"] is False
    assert [m["full_name"] for m in check["blocked"]] == ["Alice Tester"]
    assert check["message"] == (
        "1 person in this chat doesn't have access to this record: Alice Tester. "
        "Share it directly with the people who do instead."
    )

    refused = _share(client, partners_reader, cid, partner)
    assert refused.status_code == 422
    assert refused.json()["details"]["fields"]["channel_id"] == check["message"]
    msgs = client.get(
        f"/synapse/channels/{cid}/messages", headers=partners_reader["headers"]
    ).json()
    items = msgs["items"] if isinstance(msgs, dict) else msgs
    assert not any(m.get("record_refs") for m in items)


def test_share_to_a_person_who_cannot_open_it_names_them(
    client, user_a, partners_reader, partner
):
    dm = client.post(
        f"/synapse/dm/{user_a['id']}", headers=partners_reader["headers"]
    ).json()
    check = _check(client, partners_reader, dm["id"], partner).json()
    assert check["allowed"] is False
    assert check["message"] == (
        "Alice Tester doesn't have access to this record, so they couldn't open "
        "it. Share it with someone who does."
    )
    assert _share(client, partners_reader, dm["id"], partner).status_code == 422


def test_a_deactivated_member_never_blocks_a_share(
    client, db, user_a, partners_reader, partner
):
    from api.v1.users.models import User

    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=partners_reader["headers"])
    db.query(User).filter(User.id == user_a["id"]).update({"active": False})
    db.commit()
    assert _check(client, partners_reader, cid, partner).json()["allowed"] is True


# ── System posts + feeds ──────────────────────────────────────────────────────


def test_feed_posts_system_message_that_counts_unread(
    client, db, user_a, user_b, seeded_company
):
    from api.v1.synapse.api import publish_feed_event, register_feed
    from api.v1.synapse.models import ChannelMessage

    register_feed("tests.ping", label="Test pings", app_name="synapse")
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    client.post(f"/synapse/channels/{cid}/read", json={}, headers=user_b["headers"])

    # Only a channel admin may subscribe (user_b isn't one).
    denied = client.post(
        f"/synapse/channels/{cid}/feeds",
        json={"key": "tests.ping"},
        headers=user_b["headers"],
    )
    assert denied.status_code == 403
    # user_a (creator, admin) holds no synapse group → the feed's app isn't readable.
    refused = client.post(
        f"/synapse/channels/{cid}/feeds",
        json={"key": "tests.ping"},
        headers=user_a["headers"],
    )
    assert refused.status_code == 422

    from api.v1.synapse.models import ChannelFeed

    db.add(
        ChannelFeed(company_id=seeded_company.id, channel_id=cid, feed_key="tests.ping")
    )
    db.commit()
    assert (
        publish_feed_event(
            db, company_id=seeded_company.id, key="tests.ping", body="Ping!"
        )
        == 1
    )
    db.commit()

    posted = db.query(ChannelMessage).filter(ChannelMessage.channel_id == cid).all()
    assert [(m.kind.value, m.source_app, m.body) for m in posted] == [
        ("system", "tests", "Ping!")
    ]
    timeline = client.get(
        f"/synapse/channels/{cid}/messages", headers=user_b["headers"]
    ).json()
    assert timeline[-1]["kind"] == "system" and timeline[-1]["author"] is None
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert any(
        i["channel_id"] == cid and i["unread_count"] == 1 for i in inbox["items"]
    )


def test_feed_failure_never_raises(db, seeded_company):
    from api.v1.synapse.api import publish_feed_event

    assert (
        publish_feed_event(
            db, company_id=seeded_company.id, key="nobody.listens", body="x"
        )
        == 0
    )


# ── @mentions ─────────────────────────────────────────────────────────────────


def test_mention_reaches_inbox_even_when_muted(client, user_a, user_b):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    client.put(
        f"/synapse/channels/{cid}/mute", json={"muted": True}, headers=user_b["headers"]
    )

    stranger = str(uuid.uuid4())
    msg = _post(
        client,
        user_a,
        cid,
        "@Bob Tester can you check?",
        mention_ids=[str(user_b["id"]), stranger],
    )
    assert [m["id"] for m in msg["mentions"]] == [
        str(user_b["id"])
    ]  # non-member dropped

    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert all(i["channel_id"] != cid for i in inbox["items"])  # muted chat stays out
    assert [m["message_id"] for m in inbox["mentions"]] == [msg["id"]]
    assert inbox["total_unread"] >= 1

    client.post(f"/synapse/channels/{cid}/read", json={}, headers=user_b["headers"])
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert inbox["mentions"] == []


def test_mention_in_thread_follows_it(client, user_a, user_b):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    root = _post(client, user_a, cid, "question")
    _post(
        client,
        user_a,
        cid,
        "@Bob Tester thoughts?",
        thread_root_id=root["id"],
        mention_ids=[str(user_b["id"])],
    )
    thread = client.get(
        f"/synapse/channels/{cid}/threads/{root['id']}", headers=user_b["headers"]
    ).json()
    assert thread["following"] is True
    inbox = client.get("/synapse/inbox", headers=user_b["headers"]).json()
    assert [t["root_id"] for t in inbox["threads"]] == [root["id"]]
