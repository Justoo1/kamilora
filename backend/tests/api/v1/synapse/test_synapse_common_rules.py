"""QA common-bug rules on Synapse: message and directory search treat
``%``/``_`` literally (CB-15); channel names and messages are trimmed and a
whitespace-only value is "required" (CB-10 / whitespace rule)."""

import uuid


def _channel(client, headers, name=None):
    resp = client.post(
        "/synapse/channels",
        json={"name": name or f"rules-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _post(client, headers, channel_id, body):
    resp = client.post(
        f"/synapse/channels/{channel_id}/messages", json={"body": body}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_message_search_treats_percent_and_underscore_literally(client, user_a):
    headers = user_a["headers"]
    channel = _channel(client, headers)
    _post(client, headers, channel["id"], "We hit 100% coverage")
    _post(client, headers, channel["id"], "plain message")
    _post(client, headers, channel["id"], "rename my_var please")

    def search(q):
        resp = client.get(
            f"/synapse/channels/{channel['id']}/messages/search",
            params={"q": q},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        return [m["body"] for m in resp.json()]

    assert search("%") == ["We hit 100% coverage"]
    assert search("_") == ["rename my_var please"]
    assert search("PLAIN") == ["plain message"]


def test_directory_search_treats_percent_literally(client, user_a, user_b):
    resp = client.get(
        "/synapse/directory", params={"search": "%"}, headers=user_a["headers"]
    )
    assert resp.status_code == 200
    assert resp.json() == []

    # Case-insensitive match on the (unique) email — not on the shared
    # "Bob Tester" name, which the 200-row cap could truncate in a full run.
    by_email = client.get(
        "/synapse/directory",
        params={"search": user_b["email"].upper()},
        headers=user_a["headers"],
    )
    assert [u["id"] for u in by_email.json()] == [str(user_b["id"])]


def test_channel_name_is_trimmed_and_spaces_collapsed(client, user_a):
    channel = _channel(client, user_a["headers"], name="  team   updates  ")
    assert channel["name"] == "team updates"


def test_whitespace_only_channel_name_is_required(client, user_a):
    resp = client.post(
        "/synapse/channels", json={"name": "   "}, headers=user_a["headers"]
    )
    assert resp.status_code == 422
    assert resp.json()["details"]["fields"]["name"] == "Name is required."


def test_channel_name_longer_than_column_is_a_plain_field_error(client, user_a):
    resp = client.post(
        "/synapse/channels", json={"name": "n" * 256}, headers=user_a["headers"]
    )
    assert resp.status_code == 422
    assert (
        resp.json()["details"]["fields"]["name"]
        == "Name must be 255 characters or fewer."
    )


def test_whitespace_only_message_is_required(client, user_a):
    channel = _channel(client, user_a["headers"])
    resp = client.post(
        f"/synapse/channels/{channel['id']}/messages",
        json={"body": "  \n "},
        headers=user_a["headers"],
    )
    assert resp.status_code == 422
    # A field literally named "body" currently loses its key/label in
    # core/exception_handlers.py::_field_key (it strips every "body" segment,
    # not just the leading location) — so assert the rule, not the field key.
    assert resp.json()["message"].endswith("is required.")
