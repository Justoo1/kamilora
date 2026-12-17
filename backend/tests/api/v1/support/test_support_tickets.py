"""HTTP tests for support tickets: create/list/detail/status/reply, ownership
scoping ("own tickets only", no RBAC gate), and the Chatter-thread reuse."""

import uuid


def test_create_and_get_ticket(client, ticket_author):
    resp = client.post(
        "/support/tickets",
        json={"subject": "Can't export invoices", "body": "The export button 404s."},
        headers=ticket_author["headers"],
    )
    assert resp.status_code == 201, resp.text
    ticket = resp.json()
    assert ticket["subject"] == "Can't export invoices"
    assert ticket["status"] == "open"
    # The Slack-post task runs after the ticket row is returned, so the create
    # response always reflects the pre-sync state — re-fetch to see the outcome.
    assert ticket["slack_sync_status"] == "pending"

    got = client.get(
        f"/support/tickets/{ticket['id']}", headers=ticket_author["headers"]
    )
    assert got.status_code == 200
    assert got.json()["id"] == ticket["id"]
    # Slack isn't configured in tests — the sync task must fail gracefully,
    # never break ticket creation itself.
    assert got.json()["slack_sync_status"] == "failed"


def test_first_message_is_on_the_chatter_thread(client, ticket_author):
    created = client.post(
        "/support/tickets",
        json={"subject": "Slow dashboard", "body": "Loads take 30 seconds."},
        headers=ticket_author["headers"],
    ).json()

    messages = client.get(
        f"/support/tickets/{created['id']}/messages", headers=ticket_author["headers"]
    )
    assert messages.status_code == 200
    bodies = [m["body"] for m in messages.json()]
    assert "Loads take 30 seconds." in bodies


def test_list_only_returns_own_tickets(client, ticket_author, other_user):
    mine = client.post(
        "/support/tickets",
        json={"subject": "Mine", "body": "body"},
        headers=ticket_author["headers"],
    ).json()
    client.post(
        "/support/tickets",
        json={"subject": "Theirs", "body": "body"},
        headers=other_user["headers"],
    )

    listed = client.get("/support/tickets", headers=ticket_author["headers"])
    assert listed.status_code == 200
    subjects = [t["subject"] for t in listed.json()["items"]]
    assert "Mine" in subjects
    assert "Theirs" not in subjects
    assert mine["id"] in [t["id"] for t in listed.json()["items"]]


def test_cannot_view_or_reply_to_someone_elses_ticket(
    client, ticket_author, other_user
):
    theirs = client.post(
        "/support/tickets",
        json={"subject": "Theirs", "body": "body"},
        headers=other_user["headers"],
    ).json()

    get_resp = client.get(
        f"/support/tickets/{theirs['id']}", headers=ticket_author["headers"]
    )
    assert get_resp.status_code == 404

    reply_resp = client.post(
        f"/support/tickets/{theirs['id']}/messages",
        json={"body": "sneaky reply"},
        headers=ticket_author["headers"],
    )
    assert reply_resp.status_code == 404


def test_unknown_ticket_returns_404(client, ticket_author):
    resp = client.get(
        f"/support/tickets/{uuid.uuid4()}", headers=ticket_author["headers"]
    )
    assert resp.status_code == 404


def test_post_reply_appears_on_thread(client, ticket_author):
    created = client.post(
        "/support/tickets",
        json={"subject": "Login issue", "body": "Can't log in."},
        headers=ticket_author["headers"],
    ).json()

    reply = client.post(
        f"/support/tickets/{created['id']}/messages",
        json={"body": "Still broken after clearing cache."},
        headers=ticket_author["headers"],
    )
    assert reply.status_code == 201, reply.text

    messages = client.get(
        f"/support/tickets/{created['id']}/messages", headers=ticket_author["headers"]
    ).json()
    bodies = [m["body"] for m in messages]
    assert "Still broken after clearing cache." in bodies


def test_update_own_ticket_status(client, ticket_author):
    created = client.post(
        "/support/tickets",
        json={"subject": "Typo on invoice", "body": "Company name is misspelled."},
        headers=ticket_author["headers"],
    ).json()

    updated = client.patch(
        f"/support/tickets/{created['id']}",
        json={"status": "resolved"},
        headers=ticket_author["headers"],
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "resolved"

    # __chatter_track__ = {"status": ...} means the status change is a free
    # automatic tracking entry on the thread.
    messages = client.get(
        f"/support/tickets/{created['id']}/messages", headers=ticket_author["headers"]
    ).json()
    tracking = [m for m in messages if m["message_type"] == "tracking"]
    assert any(
        tv["field_name"] == "status" and tv["new_value"] == "Resolved"
        for m in tracking
        for tv in m["tracking_values"]
    )


def test_no_permission_group_required(client, ticket_author):
    """A plain user with zero security-group memberships can still use the
    feature end to end — this is the "no RBAC gate" design decision."""
    resp = client.post(
        "/support/tickets",
        json={"subject": "Anyone can file this", "body": "body"},
        headers=ticket_author["headers"],
    )
    assert resp.status_code == 201
