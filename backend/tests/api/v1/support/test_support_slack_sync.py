"""Slack sync tests: outbound post-to-Slack (mocked HTTP), and inbound reply
ingestion — matching-ticket happy path, no-match no-op, bot-message loop guard,
and duplicate-event_id idempotency."""

import uuid
from unittest.mock import MagicMock, patch

from core.config import config


def _slack_ok_response(**extra):
    resp = MagicMock()
    resp.json.return_value = {
        "ok": True,
        "channel": "C123",
        "ts": "1700000000.000100",
        **extra,
    }
    resp.raise_for_status.return_value = None
    return resp


def test_create_ticket_posts_to_slack_and_stores_thread_ts(
    client, ticket_author, monkeypatch
):
    monkeypatch.setattr(config, "SLACK_BOT_TOKEN", "xoxb-test-token")
    monkeypatch.setattr(config, "SLACK_SUPPORT_CHANNEL_ID", "C123")

    with patch(
        "api.v1.support.tasks.httpx.post", return_value=_slack_ok_response()
    ) as mock_post:
        resp = client.post(
            "/support/tickets",
            json={"subject": "Broken export", "body": "CSV export is empty."},
            headers=ticket_author["headers"],
        )
    assert resp.status_code == 201, resp.text
    ticket = resp.json()
    assert mock_post.called

    # The Slack-post task commits via its own DB session, after the create
    # response is already built from the pre-sync in-memory ticket — re-fetch.
    got = client.get(
        f"/support/tickets/{ticket['id']}", headers=ticket_author["headers"]
    ).json()
    assert got["slack_sync_status"] == "posted"


def test_reply_is_not_synced_back_to_slack_when_slack_authored(
    client, ticket_author, db
):
    """A message with author_id=None (Slack-originated) must never be pushed
    back to Slack — that would create an infinite echo loop."""
    from api.v1.chatter.models import Message
    from api.v1.support import services as support_services
    from api.v1.support.models import SupportTicket

    created = client.post(
        "/support/tickets",
        json={"subject": "Echo guard", "body": "body"},
        headers=ticket_author["headers"],
    ).json()
    ticket = db.query(SupportTicket).filter(SupportTicket.id == created["id"]).first()
    ticket.slack_channel_id = "C999"
    ticket.slack_thread_ts = "1700000000.000200"
    db.commit()

    result = support_services.ingest_slack_reply(
        db,
        event={
            "type": "message",
            "channel": "C999",
            "thread_ts": "1700000000.000200",
            "user": "U555",
            "text": "We're looking into it.",
        },
        event_id=f"Ev{uuid.uuid4().hex[:10]}",
    )
    assert result["status"] == "ok"
    message = (
        db.query(Message).filter(Message.id == uuid.UUID(result["message_id"])).first()
    )
    assert message.author_id is None

    from api.v1.support import tasks as support_tasks

    with patch("api.v1.support.tasks.httpx.post") as mock_post:
        support_tasks.sync_reply_to_slack.apply(
            args=[str(ticket.id), str(message.id)]
        ).get()
    mock_post.assert_not_called()


def test_inbound_reply_creates_message_and_notifies_creator(client, ticket_author, db):
    from api.v1.chatter.models import Message
    from api.v1.support import services as support_services
    from api.v1.support.models import SupportTicket

    created = client.post(
        "/support/tickets",
        json={"subject": "Need help", "body": "It crashed."},
        headers=ticket_author["headers"],
    ).json()
    ticket = db.query(SupportTicket).filter(SupportTicket.id == created["id"]).first()
    ticket.slack_channel_id = "C777"
    ticket.slack_thread_ts = "1700000000.000300"
    db.commit()

    result = support_services.ingest_slack_reply(
        db,
        event={
            "type": "message",
            "channel": "C777",
            "thread_ts": "1700000000.000300",
            "user": "U100",
            "text": "Can you send a screenshot?",
        },
        event_id=f"Ev{uuid.uuid4().hex[:10]}",
    )
    assert result["status"] == "ok"

    message = (
        db.query(Message).filter(Message.id == uuid.UUID(result["message_id"])).first()
    )
    assert "Can you send a screenshot?" in message.body
    assert message.author_id is None

    inbox = client.get("/synapse/inbox", headers=ticket_author["headers"]).json()
    matching = [
        n for n in inbox.get("notifications", []) if n["res_id"] == str(ticket.id)
    ]
    assert matching, f"expected a chatter notification in inbox, got {inbox}"


def test_inbound_reply_with_no_matching_ticket_is_noop(db):
    from api.v1.chatter.models import Message
    from api.v1.support import services as support_services

    before = db.query(Message).count()
    result = support_services.ingest_slack_reply(
        db,
        event={
            "type": "message",
            "channel": "C_UNKNOWN",
            "thread_ts": "1700000000.999999",
            "user": "U100",
            "text": "orphan reply",
        },
        event_id=f"Ev{uuid.uuid4().hex[:10]}",
    )
    assert result == {"status": "skipped", "reason": "no_matching_ticket"}
    assert db.query(Message).count() == before


def test_inbound_bot_message_is_skipped(client, ticket_author, db):
    from api.v1.chatter.models import Message
    from api.v1.support import services as support_services
    from api.v1.support.models import SupportTicket

    created = client.post(
        "/support/tickets",
        json={"subject": "Loop guard", "body": "body"},
        headers=ticket_author["headers"],
    ).json()
    ticket = db.query(SupportTicket).filter(SupportTicket.id == created["id"]).first()
    ticket.slack_channel_id = "C888"
    ticket.slack_thread_ts = "1700000000.000400"
    db.commit()

    before = db.query(Message).count()
    result = support_services.ingest_slack_reply(
        db,
        event={
            "type": "message",
            "channel": "C888",
            "thread_ts": "1700000000.000400",
            "bot_id": "B999",
            "text": "New support ticket ...",
        },
        event_id=f"Ev{uuid.uuid4().hex[:10]}",
    )
    assert result == {"status": "skipped", "reason": "bot_message"}
    assert db.query(Message).count() == before


def test_duplicate_event_id_is_ignored(client, ticket_author, db):
    from api.v1.chatter.models import Message
    from api.v1.support import services as support_services
    from api.v1.support.models import SupportTicket

    created = client.post(
        "/support/tickets",
        json={"subject": "Dedup check", "body": "body"},
        headers=ticket_author["headers"],
    ).json()
    ticket = db.query(SupportTicket).filter(SupportTicket.id == created["id"]).first()
    ticket.slack_channel_id = "C666"
    ticket.slack_thread_ts = "1700000000.000500"
    db.commit()

    event = {
        "type": "message",
        "channel": "C666",
        "thread_ts": "1700000000.000500",
        "user": "U100",
        "text": "duplicate-prone reply",
    }
    event_id = f"Ev{uuid.uuid4().hex[:10]}"

    first = support_services.ingest_slack_reply(db, event=event, event_id=event_id)
    assert first["status"] == "ok"
    count_after_first = db.query(Message).count()

    second = support_services.ingest_slack_reply(db, event=event, event_id=event_id)
    assert second == {"status": "duplicate"}
    assert db.query(Message).count() == count_after_first
