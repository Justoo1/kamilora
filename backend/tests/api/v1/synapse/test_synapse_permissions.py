"""Access-control tests for the synapse messaging app."""


def test_non_member_cannot_read_private_channel(client, user_a, user_b):
    private = client.post(
        "/synapse/channels",
        json={"name": "secret", "is_private": True},
        headers=user_a["headers"],
    ).json()
    resp = client.get(f"/synapse/channels/{private['id']}", headers=user_b["headers"])
    assert resp.status_code == 403, resp.text


def test_non_member_cannot_post_to_channel(client, user_a, user_b):
    channel = client.post(
        "/synapse/channels", json={"name": "members-only"}, headers=user_a["headers"]
    ).json()
    resp = client.post(
        f"/synapse/channels/{channel['id']}/messages",
        json={"body": "intruder"},
        headers=user_b["headers"],
    )
    assert resp.status_code == 403, resp.text


def test_cannot_dm_yourself(client, user_a):
    resp = client.post(
        f"/synapse/dm/{user_a['id']}", json={}, headers=user_a["headers"]
    )
    assert resp.status_code == 422, resp.text


def test_companyless_user_is_forbidden(client, companyless_headers):
    resp = client.get("/synapse/inbox", headers=companyless_headers)
    assert resp.status_code == 403, resp.text


def test_requires_authentication(client):
    resp = client.get("/synapse/channels")
    assert resp.status_code == 401, resp.text
