"""Phase 3 — confirm-before-write, end to end.

The contract under test: a mutating tool call NEVER executes in the turn — it
freezes validated arguments on an AIPendingAction with a deterministic preview
and pauses the conversation; approval re-checks authority at execution time and
runs the frozen arguments; rejection and expiry leave the world untouched; and
the transcript stays valid (paired tool calls) through every path.
"""

import uuid
from datetime import UTC, datetime, timedelta

from api.v1.ai_assistant.llm.types import CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.models import (
    AIPendingAction,
    AIToolInvocation,
    PendingActionStatus,
)
from api.v1.facility.models import FacilityReservation

from .conftest import reservation_required_fields


def _call(name: str, arguments: dict) -> CompletionResult:
    return CompletionResult(
        tool_calls=[ToolCall(name=name, arguments=arguments)],
        stop_reason="tool_use",
        usage=Usage(input_tokens=5, output_tokens=5),
        provider="fake",
        model="scripted",
    )


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=5, output_tokens=5),
        provider="fake",
        model="scripted",
    )


def _reservation_args(room, ref: str) -> dict:
    return {
        **reservation_required_fields(room),
        "checkin_date": "2026-11-02",
        "checkout_date": "2026-11-05",
        "is_study_related": False,
        "none_study_number": ref,
        "lines": [
            {
                "room_id": str(room.id),
                "check_in": "2026-11-02",
                "check_out": "2026-11-05",
            }
        ],
    }


def _start_conversation(client, user) -> str:
    return client.post(
        "/ai_assistant/conversations", json={}, headers=user["headers"]
    ).json()["id"]


def _send(client, user, conversation_id: str, content: str):
    return client.post(
        f"/ai_assistant/conversations/{conversation_id}/messages",
        json={"content": content},
        headers=user["headers"],
    )


def _detail(client, user, conversation_id: str) -> dict:
    return client.get(
        f"/ai_assistant/conversations/{conversation_id}", headers=user["headers"]
    ).json()


class TestProposal:
    def test_mutating_call_pauses_into_a_pending_action(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                )
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        assert (
            _send(client, facility_ai_user, conversation_id, "book it").status_code
            == 202
        )

        detail = _detail(client, facility_ai_user, conversation_id)
        assert len(detail["pending_actions"]) == 1
        action = detail["pending_actions"][0]
        assert action["status"] == "pending"
        assert action["tool_name"] == "create_record"
        # Deterministic preview, rendered from validated args — includes the
        # real room name and the draft disclaimer.
        assert facility_room.name in action["preview"]
        assert "DRAFT" in action["preview"]
        # NOTHING was created, and no execution audit row exists.
        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 0
        )
        assert (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == conversation_id)
            .count()
            == 0
        )

    def test_sends_are_blocked_while_approval_is_open(
        self, client, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                )
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")

        blocked = _send(client, facility_ai_user, conversation_id, "also, hi")
        assert blocked.status_code == 409
        assert "pending action" in blocked.json()["message"]

    def test_doomed_action_is_rejected_at_preview_not_proposed(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        """A transition that cannot succeed (confirming a DRAFT) comes back to
        the model as an error — the user is never asked to approve it."""
        from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
        from api.v1.facility.services import create_reservation
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        reservation = create_reservation(
            db,
            ReservationCreate(
                **reservation_required_fields(facility_room),
                checkin_date="2026-11-02",
                checkout_date="2026-11-05",
                is_study_related=False,
                none_study_number="NS-1",
                lines=[
                    ReservationLineCreate(
                        room_id=facility_room.id,
                        check_in="2026-11-02",
                        check_out="2026-11-05",
                    )
                ],
            ),
            company_id=facility_room.company_id,
        )
        fake_llm.reset(
            [
                _call(
                    "transition_reservation",
                    {"reservation_id": str(reservation.id), "action": "confirm"},
                ),
                _text("It's still a draft, so it can't be confirmed yet."),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "confirm it")

        detail = _detail(client, facility_ai_user, conversation_id)
        assert detail["pending_actions"] == []
        assert "can't be confirmed" in detail["messages"][-1]["content"]
        # The model saw WHY through the error tool-result.
        second_request = fake_llm.seen_requests[1]
        assert "would fail" in second_request[-1].content
        assert "draft" in second_request[-1].content


class TestApproval:
    def test_approve_executes_frozen_args_and_resumes(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                ),
                _text("Done — the reservation is created in draft."),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")
        action_id = _detail(client, facility_ai_user, conversation_id)[
            "pending_actions"
        ][0]["id"]

        approved = client.post(
            f"/ai_assistant/pending-actions/{action_id}/approve",
            headers=facility_ai_user["headers"],
        )
        assert approved.status_code == 202, approved.text

        # The reservation exists, in draft.
        reservation = (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .one()
        )
        assert reservation.state.value == "draft"

        action = (
            db.query(AIPendingAction)
            .filter(AIPendingAction.conversation_id == conversation_id)
            .one()
        )
        assert action.status == PendingActionStatus.executed
        assert action.result["status"] == "ok"
        # Execution (not proposal) is what lands in the audit.
        audit = (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == conversation_id)
            .one()
        )
        assert audit.status == "ok"

        # The model composed a closing message AFTER seeing the real result.
        detail = _detail(client, facility_ai_user, conversation_id)
        assert detail["messages"][-1]["content"].startswith("Done")
        resume_request = fake_llm.seen_requests[1]
        assert resume_request[-1].role == "tool"
        assert reservation.reservation_no in resume_request[-1].content
        # And the conversation accepts messages again.
        fake_llm.reset([_text("hi again")])
        assert (
            _send(client, facility_ai_user, conversation_id, "thanks").status_code
            == 202
        )

    def test_double_approve_is_a_409_not_a_double_execution(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                ),
                _text("Created."),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")
        action_id = _detail(client, facility_ai_user, conversation_id)[
            "pending_actions"
        ][0]["id"]

        first = client.post(
            f"/ai_assistant/pending-actions/{action_id}/approve",
            headers=facility_ai_user["headers"],
        )
        second = client.post(
            f"/ai_assistant/pending-actions/{action_id}/approve",
            headers=facility_ai_user["headers"],
        )
        assert first.status_code == 202
        assert second.status_code == 409
        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 1
        )

    def test_revoked_permission_bites_at_execution_time(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        """Approval does not trust proposal-time authority."""
        from api.v1.security_groups.models import SecurityGroup, UserGroup
        from core.cache import invalidate_user_groups_cache
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                ),
                _text("I no longer have permission to do that."),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")
        action_id = _detail(client, facility_ai_user, conversation_id)[
            "pending_actions"
        ][0]["id"]

        # Revoke facility access between propose and approve.
        facility_group_ids = [
            gid
            for (gid,) in db.query(SecurityGroup.id).filter(
                SecurityGroup.app_name == "facility"
            )
        ]
        db.query(UserGroup).filter(
            UserGroup.user_id == facility_ai_user["id"],
            UserGroup.group_id.in_(facility_group_ids),
        ).delete(synchronize_session=False)
        db.commit()
        invalidate_user_groups_cache(facility_ai_user["id"])

        approved = client.post(
            f"/ai_assistant/pending-actions/{action_id}/approve",
            headers=facility_ai_user["headers"],
        )
        assert approved.status_code == 202  # the decision is accepted…

        # …but execution was denied: nothing created, action failed, audited.
        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 0
        )
        action = (
            db.query(AIPendingAction)
            .filter(AIPendingAction.conversation_id == conversation_id)
            .one()
        )
        assert action.status == PendingActionStatus.failed
        assert action.result["status"] == "denied"
        audit = (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == conversation_id)
            .one()
        )
        assert audit.status == "denied"


class TestRejectAndExpiry:
    def test_reject_executes_nothing_and_model_acknowledges(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                ),
                _text("Okay — I won't book it. Anything else?"),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")
        action_id = _detail(client, facility_ai_user, conversation_id)[
            "pending_actions"
        ][0]["id"]

        rejected = client.post(
            f"/ai_assistant/pending-actions/{action_id}/reject",
            headers=facility_ai_user["headers"],
        )
        assert rejected.status_code == 202

        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 0
        )
        action = (
            db.query(AIPendingAction)
            .filter(AIPendingAction.conversation_id == conversation_id)
            .one()
        )
        assert action.status == PendingActionStatus.rejected
        # The resume turn told the model the user declined.
        resume_request = fake_llm.seen_requests[1]
        assert "declined" in resume_request[-1].content
        detail = _detail(client, facility_ai_user, conversation_id)
        assert detail["messages"][-1]["content"].startswith("Okay")

    def test_expired_action_cannot_be_approved_and_history_self_repairs(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from api.v1.ai_assistant.tasks import expire_pending_actions
        from core.config import config

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_args(facility_room, ref),
                    },
                )
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "book it")
        action = (
            db.query(AIPendingAction)
            .filter(AIPendingAction.conversation_id == conversation_id)
            .one()
        )

        action.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        expire_pending_actions.apply()
        db.refresh(action)
        assert action.status == PendingActionStatus.expired

        approved = client.post(
            f"/ai_assistant/pending-actions/{action.id}/approve",
            headers=facility_ai_user["headers"],
        )
        assert approved.status_code == 409
        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 0
        )

        # The conversation is usable again, and the loader repaired the
        # unpaired tool call so the model sees a valid transcript.
        fake_llm.reset([_text("The booking request expired; ask again if needed.")])
        assert (
            _send(client, facility_ai_user, conversation_id, "status?").status_code
            == 202
        )
        next_request = fake_llm.seen_requests[0]
        synthetic = [
            m
            for m in next_request
            if m.role == "tool" and "never executed" in m.content
        ]
        assert len(synthetic) == 1


class TestTransitions:
    def test_confirm_via_approval_creates_the_calendar_event(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
        from api.v1.facility.services import (
            create_reservation,
            set_tentative_reservation,
        )
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        reservation = create_reservation(
            db,
            ReservationCreate(
                **reservation_required_fields(facility_room),
                checkin_date="2026-12-01",
                checkout_date="2026-12-03",
                is_study_related=False,
                none_study_number="NS-9",
                lines=[
                    ReservationLineCreate(
                        room_id=facility_room.id,
                        check_in="2026-12-01",
                        check_out="2026-12-03",
                    )
                ],
            ),
            company_id=facility_room.company_id,
        )
        set_tentative_reservation(
            db, reservation.id, company_id=facility_room.company_id
        )

        fake_llm.reset(
            [
                _call(
                    "transition_reservation",
                    {"reservation_id": str(reservation.id), "action": "confirm"},
                ),
                _text("Confirmed — it's on the calendar."),
            ]
        )
        conversation_id = _start_conversation(client, facility_ai_user)
        _send(client, facility_ai_user, conversation_id, "confirm it")

        detail = _detail(client, facility_ai_user, conversation_id)
        preview = detail["pending_actions"][0]["preview"]
        assert "calendar event" in preview
        action_id = detail["pending_actions"][0]["id"]

        client.post(
            f"/ai_assistant/pending-actions/{action_id}/approve",
            headers=facility_ai_user["headers"],
        )
        row = (
            db.query(FacilityReservation)
            .filter(FacilityReservation.id == reservation.id)
            .one()
        )
        assert row.state.value == "confirm"
        # confirm_reservation auto-created the calendar event, attributed to
        # the approving user via ctx.user_id.
        assert row.calendar_event_id is not None
