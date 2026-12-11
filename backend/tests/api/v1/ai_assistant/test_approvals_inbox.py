"""GET /ai_assistant/pending-actions is the approvals inbox: the caller's own
waiting actions across conversations, each with its conversation's title."""

from datetime import UTC, datetime, timedelta

from api.v1.ai_assistant.models import (
    AIConversation,
    AIPendingAction,
    PendingActionStatus,
)


def _action(db, user_id, company_id, *, title, status=PendingActionStatus.pending):
    conversation = AIConversation(company_id=company_id, user_id=user_id, title=title)
    db.add(conversation)
    db.flush()
    db.add(
        AIPendingAction(
            company_id=company_id,
            conversation_id=conversation.id,
            user_id=user_id,
            tool_name="create_record",
            tool_call_id="call_1",
            arguments={},
            preview=f"Proposal in {title}",
            status=status,
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )
    )
    db.commit()


def test_lists_only_my_waiting_actions_with_titles(
    client, db, ai_user, ai_user_b, seeded_company
):
    _action(db, ai_user["id"], seeded_company.id, title="Book room 104")
    _action(
        db,
        ai_user["id"],
        seeded_company.id,
        title="Done already",
        status=PendingActionStatus.executed,
    )
    _action(db, ai_user_b["id"], seeded_company.id, title="Someone else's")

    response = client.get("/ai_assistant/pending-actions", headers=ai_user["headers"])

    assert response.status_code == 200, response.text
    assert [(a["conversation_title"], a["preview"]) for a in response.json()] == [
        ("Book room 104", "Proposal in Book room 104")
    ]
