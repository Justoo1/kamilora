"""HTTP CRUD tests for Chatter: post/list/delete messages, follow/unfollow, and the
chatter→Synapse inbox merge."""

import uuid


def _emp_id(seeded_employee):
    return seeded_employee["id"]


def test_post_and_list_message(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    resp = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "First note on this employee"},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["body"] == "First note on this employee"
    assert body["message_type"] == "comment"
    assert body["author"]["id"] == str(hr_admin["id"])

    listed = client.get(
        f"/chatter/employees/{emp_id}/messages", headers=hr_admin["headers"]
    )
    assert listed.status_code == 200
    bodies = [m["body"] for m in listed.json()]
    assert "First note on this employee" in bodies


def test_posting_a_comment_subscribes_author_as_follower(
    client, hr_admin, seeded_employee
):
    emp_id = _emp_id(seeded_employee)
    client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "hi"},
        headers=hr_admin["headers"],
    )
    followers = client.get(
        f"/chatter/employees/{emp_id}/followers", headers=hr_admin["headers"]
    ).json()
    assert str(hr_admin["id"]) in [f["user_id"] for f in followers]


def test_tracking_message_type_cannot_be_posted(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    resp = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "x", "message_type": "tracking"},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 422


def test_add_and_remove_follower(client, hr_admin, hr_viewer, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    add = client.post(
        f"/chatter/employees/{emp_id}/followers",
        json={"user_id": str(hr_viewer["id"])},
        headers=hr_admin["headers"],
    )
    assert add.status_code == 200, add.text
    assert str(hr_viewer["id"]) in [f["user_id"] for f in add.json()]

    rem = client.delete(
        f"/chatter/employees/{emp_id}/followers/{hr_viewer['id']}",
        headers=hr_admin["headers"],
    )
    assert rem.status_code == 204
    followers = client.get(
        f"/chatter/employees/{emp_id}/followers", headers=hr_admin["headers"]
    ).json()
    assert str(hr_viewer["id"]) not in [f["user_id"] for f in followers]


def test_author_can_delete_own_message(client, hr_admin, seeded_employee):
    emp_id = _emp_id(seeded_employee)
    created = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "deletable"},
        headers=hr_admin["headers"],
    ).json()
    resp = client.delete(
        f"/chatter/messages/{created['id']}", headers=hr_admin["headers"]
    )
    assert resp.status_code == 204


def test_unknown_record_returns_404(client, hr_admin):
    ghost = uuid.uuid4()
    resp = client.get(
        f"/chatter/employees/{ghost}/messages", headers=hr_admin["headers"]
    )
    assert resp.status_code == 404


def test_mention_notifies_user_and_appears_in_inbox(
    client, hr_admin, hr_viewer, seeded_employee
):
    """A mention creates a Chatter notification that surfaces in the mentioned user's
    Synapse inbox — the one place chatter and synapse reunite."""
    emp_id = _emp_id(seeded_employee)
    resp = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "ping @vera", "mentioned_user_ids": [str(hr_viewer["id"])]},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 201, resp.text

    inbox = client.get("/synapse/inbox", headers=hr_viewer["headers"]).json()
    notifs = inbox.get("notifications", [])
    matching = [n for n in notifs if n["res_id"] == str(emp_id)]
    assert matching, f"expected a chatter notification in inbox, got {inbox}"
    assert inbox["total_unread"] >= 1

    # Marking it read drops it from the inbox.
    notif_id = matching[0]["notification_id"]
    read = client.post(f"/synapse/inbox/{notif_id}/read", headers=hr_viewer["headers"])
    assert read.status_code == 204
    inbox2 = client.get("/synapse/inbox", headers=hr_viewer["headers"]).json()
    assert notif_id not in [
        n["notification_id"] for n in inbox2.get("notifications", [])
    ]


def _notified(db, message_id) -> set[str]:
    from api.v1.chatter.models import MessageNotification

    rows = (
        db.query(MessageNotification.user_id)
        .filter(MessageNotification.message_id == uuid.UUID(message_id))
        .all()
    )
    return {str(r[0]) for r in rows}


def test_comment_notifies_followers_but_log_note_does_not(
    client, db, hr_admin, hr_viewer, seeded_employee
):
    """Odoo's Send message vs Log note (SOP validation TS6-24): a Comment
    notifies every follower; a Log note is a quiet record that notifies only
    the people it @mentions."""
    emp_id = _emp_id(seeded_employee)
    follow = client.post(
        f"/chatter/employees/{emp_id}/followers",
        json={"user_id": str(hr_viewer["id"])},
        headers=hr_admin["headers"],
    )
    assert follow.status_code == 200, follow.text

    comment = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "A comment", "message_type": "comment"},
        headers=hr_admin["headers"],
    )
    assert comment.status_code == 201, comment.text
    assert str(hr_viewer["id"]) in _notified(db, comment.json()["id"])

    note = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={"body": "A log note", "message_type": "note", "is_internal": True},
        headers=hr_admin["headers"],
    )
    assert note.status_code == 201, note.text
    assert note.json()["message_type"] == "note"
    assert _notified(db, note.json()["id"]) == set()

    mentioned = client.post(
        f"/chatter/employees/{emp_id}/messages",
        json={
            "body": "A log note for @vera",
            "message_type": "note",
            "is_internal": True,
            "mentioned_user_ids": [str(hr_viewer["id"])],
        },
        headers=hr_admin["headers"],
    )
    assert mentioned.status_code == 201, mentioned.text
    assert _notified(db, mentioned.json()["id"]) == {str(hr_viewer["id"])}
