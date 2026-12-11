"""Calls (owner, 2026-12-02): call people online in the chat - one, or a group of up to ten - with
sound, video and screen sharing. The browsers connect directly; Kamilora only passes the set-up messages
over the chat's live connection. Nothing is recorded."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from api.v1.voice_calls import services
from api.v1.voice_calls.models import VoiceCall, VoiceParticipant
from tests.helpers.users import bearer_for_email, create_verified_user

VC = "/voice_calls"


def make_company(db, name: str):
    from api.v1.company.models import Company

    company = Company(id=uuid.uuid4(), company_name=f"{name} {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def make_user(db, company) -> dict:
    """A signed-in user of ``company`` (calls need no permission group, like the chat)."""
    email = f"vc_{uuid.uuid4().hex[:10]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id, is_admin=False)
    db.commit()
    return {
        "headers": bearer_for_email(email),
        "user_id": user.id,
        "id": str(user.id),
        "email": email,
    }


@pytest.fixture
def wire(monkeypatch):
    """Capture what would go over the live connection, and say who is online."""
    sent: list[tuple[str, str, dict]] = []
    online: set[str] = set()
    # json.dumps like the real publisher: anything it can't send (e.g. a datetime) fails the test.
    monkeypatch.setattr(
        services,
        "publish_to_user",
        lambda uid, event, payload: sent.append(
            (str(uid), event, json.loads(json.dumps(payload)))
        ),
    )
    monkeypatch.setattr(
        services,
        "get_online_user_ids",
        lambda ids: {str(i) for i in ids if str(i) in online},
    )
    return sent, online


def _people(db, n=4):
    company = make_company(db, "Call tenant")
    users = [make_user(db, company) for _ in range(n)]
    other = make_user(db, make_company(db, "Another tenant"))
    return users, other


def _events(sent, event, user=None):
    return [p for u, e, p in sent if e == event and (user is None or u == user)]


def test_one_to_one_call(client, db, wire):
    sent, online = wire
    (ann, bob, cat, _), other = _people(db)
    a, b = ann["headers"], bob["headers"]

    # Only someone online in Kamilora, in your own company, and not yourself.
    r = client.post(
        f"{VC}/calls", headers=a, json={"callee_id": bob["id"], "tab_id": "t1"}
    )
    assert r.status_code == 409 and "not online" in r.text
    online.update({bob["id"], cat["id"], other["id"]})
    assert (
        client.post(
            f"{VC}/calls", headers=a, json={"callee_id": ann["id"], "tab_id": "t1"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{VC}/calls", headers=a, json={"callee_id": other["id"], "tab_id": "t1"}
        ).status_code
        == 404
    )

    r = client.post(
        f"{VC}/calls", headers=a, json={"callee_id": bob["id"], "tab_id": "t1"}
    )
    assert r.status_code == 201, r.text
    call = r.json()["call"]
    assert call["status"] == "ringing"
    assert {(p["id"], p["status"]) for p in call["participants"]} == {
        (ann["id"], "joined"),
        (bob["id"], "ringing"),
    }
    ring = _events(sent, "call_ring", bob["id"])[-1]
    assert (
        ring["call"]["id"] == call["id"]
        and ring["from"]["id"] == ann["id"]
        and ring["video"] is False
    )

    # Busy: nobody on (or rung for) a call can be rung, nor start another.
    r = client.post(
        f"{VC}/calls",
        headers=cat["headers"],
        json={"callee_id": bob["id"], "tab_id": "x"},
    )
    assert r.status_code == 409 and "on another call" in r.text
    r = client.post(
        f"{VC}/calls", headers=a, json={"callee_id": cat["id"], "tab_id": "t1"}
    )
    assert r.status_code == 409 and "already in a call" in r.text

    url = f"{VC}/calls/{call['id']}"
    assert (
        client.post(f"{url}/answer", headers=a, json={"tab_id": "t1"}).status_code
        == 409
    )  # not rung
    assert (
        client.post(
            f"{url}/answer", headers=cat["headers"], json={"tab_id": "x"}
        ).status_code
        == 404
    )
    r = client.post(f"{url}/answer", headers=b, json={"tab_id": "tab-b"})
    assert r.status_code == 200 and r.json()["call"]["status"] == "answered"
    assert r.json()["peers"] == [ann["id"]]  # Bob connects to Ann
    assert (
        _events(sent, "call_answered", bob["id"])[-1]["tab_id"] == "tab-b"
    )  # Bob's other tabs stop ringing
    assert _events(sent, "call_update", ann["id"])  # Ann sees Bob joined

    # Set-up messages go to the one person they're for; state goes to everyone on the call.
    sdp = {"type": "offer", "sdp": "v=0..."}
    assert (
        client.post(
            f"{url}/signal",
            headers=b,
            json={"to": ann["id"], "kind": "offer", "data": sdp},
        ).status_code
        == 204
    )
    assert sent[-1] == (
        ann["id"],
        "call_signal",
        {"call_id": call["id"], "from": bob["id"], "kind": "offer", "data": sdp},
    )
    assert (
        client.post(
            f"{url}/signal", headers=b, json={"kind": "offer", "data": sdp}
        ).status_code
        == 422
    )  # to whom?
    assert (
        client.post(
            f"{url}/signal",
            headers=a,
            json={"kind": "state", "data": {"video": True, "screen": False}},
        ).status_code
        == 204
    )
    assert sent[-1][0] == bob["id"] and sent[-1][2]["kind"] == "state"
    r = client.post(
        f"{url}/signal", headers=a, json={"to": cat["id"], "kind": "ice", "data": {}}
    )
    assert r.status_code == 409  # Cat isn't on the call
    assert (
        client.post(
            f"{url}/signal", headers=cat["headers"], json={"kind": "state", "data": {}}
        ).status_code
        == 404
    )
    big = {"sdp": "x" * 30_000}
    assert (
        client.post(
            f"{url}/signal",
            headers=a,
            json={"to": bob["id"], "kind": "offer", "data": big},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{url}/signal",
            headers=a,
            json={"to": bob["id"], "kind": "camera", "data": {}},
        ).status_code
        == 422
    )

    # Bob hangs up: with only Ann left, the call ends for her too.
    r = client.post(f"{url}/end", headers=b, json={"reason": "hangup"})
    assert r.json()["call"]["status"] == "ended"
    assert _events(sent, "call_ended", ann["id"])[-1]["status"] == "ended"
    assert (
        client.post(f"{url}/end", headers=a, json={"reason": "hangup"}).json()["call"][
            "status"
        ]
        == "ended"
    )
    assert (
        client.post(
            f"{url}/signal",
            headers=a,
            json={"to": bob["id"], "kind": "ice", "data": {}},
        ).status_code
        == 409
    )
    log = client.get(f"{VC}/calls", headers=b).json()
    assert log[0]["id"] == call["id"] and log[0]["answered_at"] and log[0]["ended_at"]


def test_group_call_add_people_leave_and_rejoin(client, db, wire):
    sent, online = wire
    (ann, bob, cat, dan), _ = _people(db)
    online.update({bob["id"], cat["id"], dan["id"]})
    r = client.post(
        f"{VC}/calls",
        headers=ann["headers"],
        json={"callee_ids": [bob["id"], cat["id"]], "tab_id": "a", "video": True},
    )
    assert r.status_code == 201, r.text
    cid = r.json()["call"]["id"]
    url = f"{VC}/calls/{cid}"
    assert {p["video"] for p in _events(sent, "call_ring")} == {True}
    assert {u for u, e, _ in sent if e == "call_ring"} == {bob["id"], cat["id"]}

    # Each person who joins connects to everyone already on the call.
    assert client.post(
        f"{url}/answer", headers=bob["headers"], json={"tab_id": "b"}
    ).json()["peers"] == [ann["id"]]
    assert set(
        client.post(
            f"{url}/answer", headers=cat["headers"], json={"tab_id": "c"}
        ).json()["peers"]
    ) == {ann["id"], bob["id"]}

    # Anyone on the call can add people; they ring and see who's on it.
    r = client.post(
        f"{url}/invite", headers=cat["headers"], json={"user_ids": [dan["id"]]}
    )
    assert r.status_code == 200, r.text
    ring = _events(sent, "call_ring", dan["id"])[-1]
    assert (
        ring["from"]["id"] == cat["id"]
        and len([p for p in ring["call"]["participants"] if p["status"] == "joined"])
        == 3
    )
    assert (
        client.post(
            f"{url}/invite", headers=cat["headers"], json={"user_ids": [bob["id"]]}
        ).status_code
        == 422
    )  # on it
    # State goes to everyone else on the call.
    n = len(sent)
    client.post(
        f"{url}/signal",
        headers=bob["headers"],
        json={"kind": "state", "data": {"screen": True, "video": True}},
    )
    assert {u for u, e, _ in sent[n:] if e == "call_signal"} == {ann["id"], cat["id"]}

    # Dan declines: the call goes on; Dan's other tabs stop ringing.
    client.post(f"{url}/end", headers=dan["headers"], json={"reason": "decline"})
    assert _events(sent, "call_ended", dan["id"])[-1]["status"] == "declined"
    # Ann (who started it) leaves: Bob and Cat go on.
    assert (
        client.post(
            f"{url}/end", headers=ann["headers"], json={"reason": "hangup"}
        ).json()["call"]["status"]
        == "answered"
    )
    upd = _events(sent, "call_update", bob["id"])[-1]["call"]
    assert {p["id"]: p["status"] for p in upd["participants"]}[ann["id"]] == "left"
    # Ann can be added back.
    r = client.post(
        f"{url}/invite", headers=bob["headers"], json={"user_ids": [ann["id"]]}
    )
    online.add(ann["id"])
    r = client.post(
        f"{url}/invite", headers=bob["headers"], json={"user_ids": [ann["id"]]}
    )
    assert r.status_code == 200, r.text
    assert set(
        client.post(
            f"{url}/answer", headers=ann["headers"], json={"tab_id": "a2"}
        ).json()["peers"]
    ) == {bob["id"], cat["id"]}
    # People leave until one is left: the call ends for them.
    client.post(f"{url}/end", headers=ann["headers"], json={"reason": "hangup"})
    client.post(f"{url}/end", headers=bob["headers"], json={"reason": "hangup"})
    assert _events(sent, "call_ended", cat["id"])[-1]["status"] == "ended"
    assert db.get(VoiceCall, uuid.UUID(cid)).status == "ended"


def test_up_to_ten_people(client, db, wire):
    sent, online = wire
    users, _ = _people(db, 12)
    host, rest = users[0], users[1:]
    online.update(u["id"] for u in rest)
    r = client.post(
        f"{VC}/calls",
        headers=host["headers"],
        json={"callee_ids": [u["id"] for u in rest[:10]], "tab_id": "h"},
    )
    assert r.status_code == 422 and "up to 10" in r.text
    r = client.post(
        f"{VC}/calls",
        headers=host["headers"],
        json={"callee_ids": [u["id"] for u in rest[:9]], "tab_id": "h"},
    )
    assert r.status_code == 201, r.text
    url = f"{VC}/calls/{r.json()['call']['id']}"
    r = client.post(
        f"{url}/invite", headers=host["headers"], json={"user_ids": [rest[9]["id"]]}
    )
    assert r.status_code == 422 and "up to 10" in r.text
    # Someone who declined frees a place.
    client.post(f"{url}/end", headers=rest[0]["headers"], json={"reason": "decline"})
    assert (
        client.post(
            f"{url}/invite", headers=host["headers"], json={"user_ids": [rest[9]["id"]]}
        ).status_code
        == 200
    )


def test_decline_cancel_no_answer_and_stale_calls(client, db, wire):
    sent, online = wire
    (ann, bob, cat, _), _ = _people(db)
    online.update({bob["id"], cat["id"]})

    def ring(*who):
        r = client.post(
            f"{VC}/calls",
            headers=ann["headers"],
            json={"callee_ids": [w["id"] for w in who], "tab_id": "t"},
        )
        assert r.status_code == 201, r.text
        return f"{VC}/calls/{r.json()['call']['id']}"

    def end(url, who, reason):
        return client.post(
            f"{url}/end", headers=who["headers"], json={"reason": reason}
        ).json()["call"]["status"]

    assert end(ring(bob), bob, "decline") == "declined"
    url = ring(bob)
    assert end(url, ann, "cancel") == "cancelled"
    assert (
        _events(sent, "call_ended", bob["id"])[-1]["status"] == "cancelled"
    )  # Bob's ringing stops
    assert end(ring(bob), ann, "no_answer") == "missed"
    assert end(ring(bob), bob, "no_answer") == "missed"  # Bob's browser stopped ringing
    # A group call goes on ringing until everyone has said no.
    url = ring(bob, cat)
    assert end(url, bob, "decline") == "ringing"
    assert end(url, cat, "decline") == "declined"
    assert _events(sent, "call_ended", ann["id"])[-1]["status"] == "declined"

    # Someone left ringing past the limit has missed it; the call is closed when someone next calls.
    url = ring(bob)
    cid = uuid.UUID(url.rsplit("/", 1)[1])
    p = db.query(VoiceParticipant).filter_by(call_id=cid, user_id=bob["user_id"]).one()
    p.rung_at = datetime.now(UTC) - timedelta(seconds=services.RING_SECONDS + 5)
    db.commit()
    r = client.post(
        f"{VC}/calls",
        headers=cat["headers"],
        json={"callee_id": bob["id"], "tab_id": "c"},
    )
    assert r.status_code == 201, r.text
    db.expire_all()
    assert db.get(VoiceCall, cid).status == "missed"
    assert (
        client.post(
            f"{url}/answer", headers=bob["headers"], json={"tab_id": "b"}
        ).status_code
        == 409
    )


def test_people_to_call(client, db, wire):
    sent, online = wire
    (ann, bob, cat, dan), other = _people(db)
    online.update({cat["id"], dan["id"]})
    client.post(
        f"{VC}/calls",
        headers=cat["headers"],
        json={"callee_id": dan["id"], "tab_id": "c"},
    )
    rows = client.get(f"{VC}/people", headers=ann["headers"]).json()
    ids = [r["id"] for r in rows]
    assert (
        ann["id"] not in ids and other["id"] not in ids
    )  # not yourself, only your company
    flags = {r["id"]: (r["online"], r["busy"]) for r in rows}
    assert (
        flags[bob["id"]] == (False, False)
        and flags[cat["id"]] == (True, True)
        and flags[dan["id"]] == (True, True)
    )
    assert ids.index(cat["id"]) < ids.index(bob["id"])  # online first
    some = client.get(
        f"{VC}/people", headers=ann["headers"], params={"ids": [bob["id"], cat["id"]]}
    ).json()
    assert {r["id"] for r in some} == {bob["id"], cat["id"]}


def test_relay_settings(client, db, monkeypatch):
    (ann, *_), _ = _people(db, 1)
    for k in ("VOICE_STUN_URLS", "VOICE_TURN_URLS", "VOICE_TURN_SECRET"):
        monkeypatch.delenv(k, raising=False)
    r = client.get(f"{VC}/ice", headers=ann["headers"]).json()
    assert r == {"ice_servers": [], "relay": False}  # same network only
    monkeypatch.setenv("VOICE_STUN_URLS", "stun:turn.example.com:3478")
    monkeypatch.setenv(
        "VOICE_TURN_URLS",
        "turn:turn.example.com:3478?transport=udp, turns:turn.example.com:5349",
    )
    monkeypatch.setenv("VOICE_TURN_SECRET", "s3cret")
    r = client.get(f"{VC}/ice", headers=ann["headers"]).json()
    assert r["relay"] is True and r["ice_servers"][0] == {
        "urls": ["stun:turn.example.com:3478"]
    }
    turn = r["ice_servers"][1]
    assert turn["urls"] == [
        "turn:turn.example.com:3478?transport=udp",
        "turns:turn.example.com:5349",
    ]
    expiry, uid = turn["username"].split(":")
    assert uid == ann["id"] and int(expiry) > datetime.now(UTC).timestamp()
    expected = base64.b64encode(
        hmac.new(b"s3cret", turn["username"].encode(), hashlib.sha1).digest()
    ).decode()
    assert turn["credential"] == expected


def test_only_the_tab_on_the_call_can_leave_it(client, db, wire):
    """Another tab that missed "answered", or Kamilora opened on another computer, must not drop a call
    the person is on elsewhere; a tab that stops checking in is taken off the call."""
    sent, online = wire
    (ann, bob, cat, _), _ = _people(db)
    online.update({ann["id"], bob["id"], cat["id"]})
    call = client.post(
        f"{VC}/calls",
        headers=ann["headers"],
        json={"callee_ids": [bob["id"], cat["id"]], "tab_id": "ann-tab"},
    ).json()["call"]
    url = f"{VC}/calls/{call['id']}"
    for who, tab in ((bob, "bob-tab"), (cat, "cat-tab")):
        r = client.post(f"{url}/answer", headers=who["headers"], json={"tab_id": tab})
        assert r.status_code == 200, r.text

    # Bob's other tab gives up ringing: ignored, Bob stays on the call.
    r = client.post(
        f"{url}/end",
        headers=bob["headers"],
        json={"reason": "no_answer", "tab_id": "bob-other"},
    )
    assert r.status_code == 200 and r.json()["elsewhere"] is True
    status = {p["id"]: p["status"] for p in r.json()["call"]["participants"]}
    assert status[bob["id"]] == "joined"

    # The tab on the call checks in; another tab's check-in is refused.
    assert (
        client.post(
            f"{url}/beat", headers=bob["headers"], json={"tab_id": "bob-tab"}
        ).status_code
        == 204
    )
    assert (
        client.post(
            f"{url}/beat", headers=bob["headers"], json={"tab_id": "bob-other"}
        ).status_code
        == 409
    )

    # Cat's tab crashes: it stops checking in, and the next tidy takes her off the call.
    p = (
        db.query(VoiceParticipant)
        .filter_by(call_id=uuid.UUID(call["id"]), user_id=cat["user_id"])
        .one()
    )
    p.seen_at = datetime.now(UTC) - timedelta(minutes=2)
    db.commit()
    rows = client.get(
        f"{VC}/people", headers=ann["headers"], params={"ids": [cat["id"]]}
    ).json()
    assert rows[0]["busy"] is False  # callable again straight away
    services._tidy(db, p.company_id)
    db.commit()
    db.refresh(p)
    assert p.status == "left"
    update = _events(sent, "call_update", ann["id"])[-1]
    assert {q["id"]: q["status"] for q in update["call"]["participants"]}[
        cat["id"]
    ] == "left"

    # Bob leaves from the tab on the call; two people left would be one: the call ends.
    r = client.post(
        f"{url}/end",
        headers=bob["headers"],
        json={"reason": "hangup", "tab_id": "bob-tab"},
    )
    assert r.status_code == 200 and r.json()["call"]["status"] == "ended"
    assert _events(sent, "call_ended", ann["id"])
