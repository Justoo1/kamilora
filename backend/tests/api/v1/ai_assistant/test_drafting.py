"""Draft with AI: the request/poll endpoints (owner-only), the task that reads
the record as the person and writes the draft, and its audit row."""

import uuid

from api.v1.ai_assistant.drafting import load, new_draft
from api.v1.ai_assistant.llm.types import CompletionResult, Usage
from api.v1.ai_assistant.models import AIToolInvocation

from .conftest import reservation_required_fields


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


def _reservation(db, room):
    from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
    from api.v1.facility.services import create_reservation

    return create_reservation(
        db,
        ReservationCreate(
            **reservation_required_fields(room),
            checkin_date="2026-11-02",
            checkout_date="2026-11-05",
            is_study_related=False,
            none_study_number=f"NS-{uuid.uuid4().hex[:6]}",
            lines=[
                ReservationLineCreate(
                    room_id=room.id, check_in="2026-11-02", check_out="2026-11-05"
                )
            ],
        ),
        company_id=room.company_id,
    )


class TestEndpoints:
    def test_start_then_poll_and_only_the_requester_can_read(
        self, client, ai_user, ai_user_b, monkeypatch
    ):
        from api.v1.ai_assistant import tasks
        from core.config import config

        # Pinned, not assumed: CI runs with the assistant switched off.
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        queued: list[dict] = []
        monkeypatch.setattr(tasks.draft_text, "delay", lambda **kw: queued.append(kw))
        response = client.post(
            "/ai_assistant/drafts",
            json={"field_label": "Impact Assessment", "instructions": "Be brief"},
            headers=ai_user["headers"],
        )
        assert response.status_code == 202, response.text
        draft_id = response.json()["draft_id"]
        assert queued[0]["payload"]["field_label"] == "Impact Assessment"

        mine = client.get(
            f"/ai_assistant/drafts/{draft_id}", headers=ai_user["headers"]
        )
        assert mine.json() == {"status": "pending", "text": None, "error": None}
        theirs = client.get(
            f"/ai_assistant/drafts/{draft_id}", headers=ai_user_b["headers"]
        )
        assert theirs.status_code == 404

    def test_needs_create_on_the_assistant(self, client, no_group_user):
        response = client.post(
            "/ai_assistant/drafts",
            json={"field_label": "Impact Assessment"},
            headers=no_group_user["headers"],
        )
        assert response.status_code == 403


class TestTask:
    def test_drafts_from_the_record_and_audits_it(
        self, db, facility_ai_user, facility_room, fake_llm
    ):
        from api.v1.ai_assistant.tasks import draft_text

        reservation = _reservation(db, facility_room)
        fake_llm.reset([_text("Rooms are booked for 3 days. [to confirm] study.")])
        draft_id = new_draft(facility_ai_user["id"])

        result = draft_text(
            draft_id=draft_id,
            user_id=str(facility_ai_user["id"]),
            payload={
                "field_label": "Notes",
                "module": "facility",
                "entity": "reservations",
                "record_id": str(reservation.id),
                "max_words": 50,
            },
        )

        assert result["status"] == "ok"
        assert load(draft_id)["text"].startswith("Rooms are booked")
        prompt = fake_llm.seen_requests[0]
        assert "[to confirm]" in prompt[0].content
        assert reservation.reservation_no in prompt[1].content  # the record was read
        audit = (
            db.query(AIToolInvocation)
            .filter(
                AIToolInvocation.conversation_id == uuid.UUID(draft_id),
                AIToolInvocation.tool_name == "draft_text",
            )
            .one()
        )
        assert audit.user_id == facility_ai_user["id"]
        assert audit.arguments["field_label"] == "Notes"

    def test_refuses_a_record_the_person_cannot_open(
        self, db, ai_user, facility_room, fake_llm
    ):
        from api.v1.ai_assistant.tasks import draft_text

        reservation = _reservation(db, facility_room)
        fake_llm.reset([_text("should not be used")])
        draft_id = new_draft(ai_user["id"])

        result = draft_text(
            draft_id=draft_id,
            user_id=str(ai_user["id"]),
            payload={
                "field_label": "Notes",
                "module": "facility",
                "entity": "reservations",
                "record_id": str(reservation.id),
            },
        )

        assert result["status"] == "error"
        assert load(draft_id)["error"] == (
            "You can't open that record through the assistant."
        )
        assert fake_llm.seen_requests == []
