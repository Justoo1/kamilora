"""The generic mutation surface end to end: get_model_schema → create_record /
update_record, two-stage permission resolution, inner-validation
self-correction, exposure + prompt gating, and the legacy pending rewrite."""

import json
import uuid
from dataclasses import replace

from api.v1.ai_assistant.llm.types import CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.models import AIPendingAction, AIToolInvocation
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import execute_tool
from api.v1.facility.models import FacilityReservation
from tests.helpers.users import create_verified_user

from .conftest import reservation_required_fields


def _ctx(company_id, groups, *, is_admin=False) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def _writer_ctx(company_id) -> ToolContext:
    return _ctx(
        company_id,
        [
            {"app_name": "ai_assistant", "permissions": "read,create"},
            {"app_name": "facility", "permissions": "read,create,update"},
        ],
    )


def _reservation_fields(room, ref) -> dict:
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


def _call(name: str, arguments: dict) -> CompletionResult:
    return CompletionResult(
        tool_calls=[ToolCall(name=name, arguments=arguments)],
        stop_reason="tool_use",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


class TestGetModelSchema:
    def test_entity_schema_carries_the_contract(self, db, seeded_company):
        outcome = execute_tool(
            db,
            _writer_ctx(seeded_company.id),
            name="get_model_schema",
            arguments={"module": "facility", "entity": "reservation"},
        )
        assert outcome.status == "ok", outcome.content
        payload = json.loads(outcome.content)
        assert set(payload["required"]) == {
            "checkin_date",
            "checkout_date",
            "lines",
            "species_id",
            "no_of_test_systems",
        }
        rules = {rule["field"]: rule for rule in payload["required_if"]}
        assert rules["study_number"]["when"] == {"is_study_related": True}
        assert rules["none_study_number"]["when"] == {"is_study_related": False}
        assert "search_accounting" in payload["fk_hints"]["partner_id"]
        assert payload["defaults"]["is_study_related"] is True
        assert "study_type" in payload["fields"]

    def test_listing_mode_filters_by_permission(self, db, seeded_company):
        creator = _ctx(
            seeded_company.id,
            [
                {"app_name": "ai_assistant", "permissions": "read,create"},
                {"app_name": "facility", "permissions": "read,create"},
            ],
        )
        outcome = execute_tool(
            db, creator, name="get_model_schema", arguments={"module": "facility"}
        )
        payload = json.loads(outcome.content)
        [entity] = payload["entities"]
        assert entity["entity"] == "reservation"
        assert entity["operations"] == ["create"]  # no update verb → no update op

    def test_entity_schema_is_denied_without_the_op_permission(
        self, db, seeded_company
    ):
        read_only = _ctx(
            seeded_company.id,
            [
                {"app_name": "ai_assistant", "permissions": "read,create"},
                {"app_name": "facility", "permissions": "read"},
            ],
        )
        outcome = execute_tool(
            db,
            read_only,
            name="get_model_schema",
            arguments={"module": "facility", "entity": "reservation"},
        )
        assert outcome.status == "denied"
        row = (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == read_only.conversation_id)
            .one()
        )
        assert row.status == "denied" and row.tool_name == "get_model_schema"


class TestTwoStagePermission:
    def test_unknown_entity_is_a_correctable_error(self, db, seeded_company):
        outcome = execute_tool(
            db,
            _writer_ctx(seeded_company.id),
            name="create_record",
            arguments={"module": "facility", "entity": "spaceship", "fields_data": {}},
        )
        assert outcome.status == "error"
        assert "facility.reservation" in outcome.content
        assert "get_model_schema" in outcome.content

    def test_descriptor_permission_is_the_real_gate(self, db, seeded_company):
        """ai_assistant.read alone gets through the static gate; the dynamic
        step must still deny on the entity's own facility.create."""
        no_facility = _ctx(
            seeded_company.id,
            [{"app_name": "ai_assistant", "permissions": "read,create"}],
        )
        outcome = execute_tool(
            db,
            no_facility,
            name="create_record",
            arguments={
                "module": "facility",
                "entity": "reservation",
                "fields_data": {},
            },
        )
        assert outcome.status == "denied"
        assert "facility" in outcome.content


class TestInnerValidation:
    def test_bad_payload_surfaces_field_addressed_errors(self, db, seeded_company):
        outcome = execute_tool(
            db,
            _writer_ctx(seeded_company.id),
            name="create_record",
            arguments={
                "module": "facility",
                "entity": "reservation",
                "fields_data": {"checkin_date": "not-a-date"},
            },
        )
        assert outcome.status == "error"
        assert "Invalid arguments" in outcome.content
        assert "checkin_date" in outcome.content
        assert "lines" in outcome.content  # the missing required field too

    async def test_self_correct_loop(self, db, seeded_company, facility_room, fake_llm):
        """FakeProvider script: malformed payload → compact error back to the
        model → corrected call pauses into a pending proposal."""
        from api.v1.ai_assistant.agent.loop import run_agent
        from api.v1.ai_assistant.llm.types import ChatMessage

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        bad = {"module": "facility", "entity": "reservation", "fields_data": {}}
        good = {
            "module": "facility",
            "entity": "reservation",
            "fields_data": _reservation_fields(facility_room, ref),
        }
        fake_llm.reset([_call("create_record", bad), _call("create_record", good)])
        ctx = _writer_ctx(seeded_company.id)
        turn = await run_agent(
            db,
            ctx,
            history=[ChatMessage(role="user", content="book it")],
            on_event=lambda t, d: None,
        )
        assert "Invalid arguments" in turn.new_messages[1].content
        assert turn.pending is not None
        assert turn.pending.tool_name == "create_record"
        # Frozen args are the NORMALIZED generic envelope.
        assert turn.pending.arguments["module"] == "facility"
        assert turn.pending.arguments["fields_data"]["none_study_number"] == ref


class TestPilotEndToEnd:
    def test_create_via_generic_surface(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        ref = f"NS-{uuid.uuid4().hex[:6]}"
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_fields(facility_room, ref),
                    },
                ),
                _text("Created in draft."),
            ]
        )
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=facility_ai_user["headers"]
        ).json()["id"]
        client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "book it"},
            headers=facility_ai_user["headers"],
        )
        detail = client.get(
            f"/ai_assistant/conversations/{conversation_id}",
            headers=facility_ai_user["headers"],
        ).json()
        action = detail["pending_actions"][0]
        # The preview came from the FACILITY previewer — real room name, DRAFT.
        assert facility_room.name in action["preview"]
        assert "DRAFT" in action["preview"]
        assert action["tool_name"] == "create_record"

        client.post(
            f"/ai_assistant/pending-actions/{action['id']}/approve",
            headers=facility_ai_user["headers"],
        )
        reservation = (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .one()
        )
        assert reservation.state.value == "draft"
        audit = (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == conversation_id)
            .filter(AIToolInvocation.tool_name == "create_record")
            .one()
        )
        assert audit.status == "ok"

    def test_update_diff_preview_and_reference_lookup(
        self, db, seeded_company, facility_room
    ):
        from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
        from api.v1.facility.services import create_reservation

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        reservation = create_reservation(
            db,
            ReservationCreate(
                **reservation_required_fields(facility_room),
                checkin_date="2026-11-02",
                checkout_date="2026-11-05",
                is_study_related=False,
                none_study_number=ref,
                lines=[
                    ReservationLineCreate(
                        room_id=facility_room.id,
                        check_in="2026-11-02",
                        check_out="2026-11-05",
                    )
                ],
            ),
            company_id=seeded_company.id,
        )
        # A real user: the approved change is authored by them in Chatter.
        user = create_verified_user(db, company_id=seeded_company.id)
        ctx = replace(_writer_ctx(seeded_company.id), user_id=user.id)
        outcome = execute_tool(
            db,
            ctx,
            name="update_record",
            arguments={
                "module": "facility",
                "entity": "reservation",
                "record_id": reservation.reservation_no,  # human reference
                "fields_data": {"checkout_date": "2026-11-07", "notes": "extended"},
            },
        )
        assert outcome.status == "pending", outcome.content
        assert "2026-11-05 → 2026-11-07" in outcome.content
        assert "(empty) → extended" in outcome.content
        # PATCH semantics survive freezing: only the set fields.
        assert set(outcome.pending_arguments["fields_data"]) == {
            "checkout_date",
            "notes",
        }

        # Approval path: run the frozen args for real.
        executed = execute_tool(
            db,
            ctx,
            name="update_record",
            arguments=outcome.pending_arguments,
            allow_mutating=True,
        )
        assert executed.status == "ok", executed.content
        db.expire_all()
        row = (
            db.query(FacilityReservation)
            .filter(FacilityReservation.id == reservation.id)
            .one()
        )
        assert str(row.checkout_date) == "2026-11-07"
        # The record's history names the approving user and marks the entry
        # as made through the assistant — not "System".
        from api.v1.chatter.models import Message, MessageType

        tracking = (
            db.query(Message)
            .filter(
                Message.res_model == "facility.reservation",
                Message.res_id == reservation.id,
                Message.message_type == MessageType.tracking,
            )
            .order_by(Message.created_at.desc())
            .first()
        )
        assert tracking is not None
        assert tracking.author_id == user.id
        assert tracking.via == "ai_assistant"

    def test_update_refuses_non_editable_state_and_broken_merge(
        self, db, seeded_company, facility_room
    ):
        from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
        from api.v1.facility.services import create_reservation

        ref = f"NS-{uuid.uuid4().hex[:6]}"
        reservation = create_reservation(
            db,
            ReservationCreate(
                **reservation_required_fields(facility_room),
                checkin_date="2026-12-01",
                checkout_date="2026-12-03",
                is_study_related=False,
                none_study_number=ref,
                lines=[
                    ReservationLineCreate(
                        room_id=facility_room.id,
                        check_in="2026-12-01",
                        check_out="2026-12-03",
                    )
                ],
            ),
            company_id=seeded_company.id,
        )
        ctx = _writer_ctx(seeded_company.id)
        # Merged-conditional violation: flipping to study-related without the
        # study fields must be refused at PREVIEW time.
        outcome = execute_tool(
            db,
            ctx,
            name="update_record",
            arguments={
                "module": "facility",
                "entity": "reservation",
                "record_id": str(reservation.id),
                "fields_data": {"is_study_related": True},
            },
        )
        assert outcome.status == "error"
        assert "would fail" in outcome.content
        assert "study_number" in outcome.content


class TestLegacyPendingRewrite:
    def test_old_name_still_executes_through_the_generic_path(
        self, client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
    ):
        """A pending action frozen under create_facility_reservation inside its
        TTL window must execute after the rename, not fail as Unknown tool."""
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        ref = f"NS-{uuid.uuid4().hex[:6]}"
        fake_llm.reset(
            [
                _call(
                    "create_record",
                    {
                        "module": "facility",
                        "entity": "reservation",
                        "fields_data": _reservation_fields(facility_room, ref),
                    },
                ),
                _text("Done."),
            ]
        )
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=facility_ai_user["headers"]
        ).json()["id"]
        client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "book it"},
            headers=facility_ai_user["headers"],
        )
        action = (
            db.query(AIPendingAction)
            .filter(AIPendingAction.conversation_id == conversation_id)
            .one()
        )
        # Rewrite the row to the PRE-migration shape (old name, bare fields).
        action.tool_name = "create_facility_reservation"
        action.arguments = _reservation_fields(facility_room, ref)
        db.commit()

        client.post(
            f"/ai_assistant/pending-actions/{action.id}/approve",
            headers=facility_ai_user["headers"],
        )
        assert (
            db.query(FacilityReservation)
            .filter(FacilityReservation.none_study_number == ref)
            .count()
            == 1
        )


class TestExposureAndPrompt:
    async def test_read_only_user_sees_no_trio_and_no_write_rules(
        self, db, seeded_company, fake_llm
    ):
        from api.v1.ai_assistant.agent.loop import run_agent
        from api.v1.ai_assistant.llm.types import ChatMessage

        read_only = _ctx(
            seeded_company.id,
            [
                {"app_name": "ai_assistant", "permissions": "read,create"},
                {"app_name": "facility", "permissions": "read"},
            ],
        )
        fake_llm.reset([_text("hi")])
        await run_agent(
            db,
            read_only,
            history=[ChatMessage(role="user", content="hello")],
            on_event=lambda t, d: None,
        )
        sent = {d.name for d in fake_llm.seen_tools[0] or []}
        assert not ({"create_record", "update_record", "get_model_schema"} & sent)
        assert "get_model_schema" not in fake_llm.seen_requests[0][0].content

    async def test_writer_gets_trio_and_write_rules_unstaged(
        self, db, seeded_company, fake_llm
    ):
        from api.v1.ai_assistant.agent.loop import run_agent
        from api.v1.ai_assistant.llm.types import ChatMessage

        writer = _writer_ctx(seeded_company.id)
        fake_llm.reset([_text("hi")])
        await run_agent(
            db,
            writer,
            history=[ChatMessage(role="user", content="hello")],
            on_event=lambda t, d: None,
        )
        sent = {d.name for d in fake_llm.seen_tools[0] or []}
        assert {"create_record", "update_record", "get_model_schema"} <= sent
        assert not ({"list_apps", "open_app"} & sent)  # still unstaged
        prompt = fake_llm.seen_requests[0][0].content
        assert "required_if" in prompt
        assert "is_study_related" in prompt
