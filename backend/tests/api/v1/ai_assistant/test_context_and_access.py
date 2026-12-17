"""What the assistant knows about the user's reach and the page they are on:
the areas they have no access to (and the fixed sentence for them), the page
context sent with a message, the /context endpoint the chat shows, and the
record-history tool behind "summarise this record"."""

import uuid
from datetime import date

from api.v1.ai_assistant.access import (
    denial_message,
    denied_areas,
    mentioned,
    no_access_sentence,
)
from api.v1.ai_assistant.agent.loop import run_agent
from api.v1.ai_assistant.llm.types import ChatMessage, CompletionResult, Usage
from api.v1.ai_assistant.models import AIMessage
from api.v1.ai_assistant.page_context import page_prompt, resolve_page, suggestions
from api.v1.ai_assistant.tool_context import (
    ToolContext,
    ToolPermissionError,
    build_tool_context,
)
from api.v1.ai_assistant.tools import execute_tool

from .conftest import reservation_required_fields

RECORD = "0b6f3c1e-4a57-4d2b-9a43-2f1d5c7e8a90"


def _ctx(company_id, apps: dict[str, str], *, is_admin=False) -> ToolContext:
    groups = [{"app_name": "ai_assistant", "permissions": "read,create"}]
    groups += [{"app_name": app, "permissions": perms} for app, perms in apps.items()]
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


# ── The areas a user lacks ───────────────────────────────────────────────────


class TestDeniedAreas:
    def test_lists_what_the_user_lacks_and_not_what_they_hold(self, seeded_company):
        ctx = _ctx(seeded_company.id, {"qadm": "read"})
        labels = {area.label for area in denied_areas(ctx)}
        assert {"Accounting", "HR", "Sales"} <= labels
        assert "Quality Assurance (QADM)" not in labels
        # Platform services are not apps anyone is granted.
        assert not ({"Attachments", "Sequences", "App Guides"} & labels)

    def test_an_administrator_lacks_nothing(self, seeded_company):
        assert denied_areas(_ctx(seeded_company.id, {}, is_admin=True)) == []

    def test_mentions_are_whole_words(self, seeded_company):
        areas = denied_areas(_ctx(seeded_company.id, {"qadm": "read"}))
        assert [a.label for a in mentioned(areas, "Show me open sales orders")] == [
            "Sales"
        ]
        assert mentioned(areas, "wholesale prices") == []

    def test_a_denial_ends_in_the_plain_sentence(self):
        no_app = ToolPermissionError("Permission denied", app="hr")
        assert no_access_sentence("HR") in denial_message(no_app)
        no_verb = ToolPermissionError(
            "Permission denied", app="hr", missing=("update",)
        )
        assert "You don't have permission to change records in HR." in (
            denial_message(no_verb)
        )


async def test_prompt_names_denied_areas_and_the_one_mentioned(
    db, seeded_company, fake_llm
):
    ctx = _ctx(seeded_company.id, {"qadm": "read"})
    fake_llm.reset([_text(no_access_sentence("Sales"))])
    turn = await run_agent(
        db,
        ctx,
        history=[ChatMessage(role="user", content="List this week's sales orders")],
        on_event=lambda t, d: None,
    )
    system = fake_llm.seen_requests[0][0].content
    assert "This user has NO access to:" in system
    assert "Sales" in system.split("NO access to:")[1].split(".")[0]
    assert "Their latest message mentions Sales" in system
    assert turn.final_text == no_access_sentence("Sales")


async def test_an_administrator_prompt_has_no_denied_rule(db, seeded_company, fake_llm):
    fake_llm.reset([_text("hi")])
    await run_agent(
        db,
        _ctx(seeded_company.id, {}, is_admin=True),
        history=[ChatMessage(role="user", content="hello")],
        on_event=lambda t, d: None,
    )
    assert "NO access to" not in fake_llm.seen_requests[0][0].content


# ── Page context ─────────────────────────────────────────────────────────────


class TestPageContext:
    def test_a_record_page_resolves_module_type_and_id(self, seeded_company):
        ctx = _ctx(seeded_company.id, {"qadm": "read"})
        page = resolve_page(ctx, f"/qadm/deviations/{RECORD}?tab=history")
        assert page is not None and page.accessible
        assert (page.module, page.entity, page.record_id) == (
            "qadm",
            "deviations",
            RECORD,
        )
        assert "record id " + RECORD in page_prompt(page)
        assert suggestions(ctx, page)[0] == "Summarise this deviations"

    def test_frontend_route_names_map_to_their_module(self, seeded_company):
        ctx = _ctx(seeded_company.id, {}, is_admin=True)
        assert resolve_page(ctx, "/tests").module == "test_management"
        assert resolve_page(ctx, "/study-radar").module == "study_radar"

    def test_a_module_nested_under_another_apps_route_is_that_module(
        self, seeded_company
    ):
        ctx = _ctx(seeded_company.id, {}, is_admin=True)
        page = resolve_page(ctx, f"/school/portal/announcements/{RECORD}")
        assert (page.module, page.record_id) == ("portal", RECORD)
        assert page.path == f"/school/portal/announcements/{RECORD}"
        assert resolve_page(ctx, "/school/students").module == "school"

    def test_a_page_outside_the_users_reach_says_no_access(self, seeded_company):
        ctx = _ctx(seeded_company.id, {"qadm": "read"})
        page = resolve_page(ctx, f"/hr/employees/{RECORD}")
        assert page is not None and not page.accessible
        assert page.entity is None  # nothing about the record is resolved
        assert no_access_sentence("HR") in page_prompt(page)
        assert suggestions(ctx, page) == []

    def test_pages_that_are_no_area_give_no_context(self, seeded_company):
        ctx = _ctx(seeded_company.id, {"qadm": "read"})
        for path in ("/settings/users", "/profile", "/", "", None):
            assert resolve_page(ctx, path) is None

    async def test_the_page_reaches_the_system_prompt(
        self, db, seeded_company, fake_llm
    ):
        ctx = _ctx(seeded_company.id, {"qadm": "read"})
        fake_llm.reset([_text("ok")])
        await run_agent(
            db,
            ctx,
            history=[ChatMessage(role="user", content="summarise this")],
            on_event=lambda t, d: None,
            page_path=f"/qadm/capas/{RECORD}",
        )
        system = fake_llm.seen_requests[0][0].content
        assert f"module='qadm', entity='capas', record id {RECORD}" in system


class TestContextEndpoint:
    def test_returns_page_suggestions_and_denied_areas(self, client, ai_user):
        response = client.get(
            "/ai_assistant/context",
            params={"path": f"/accounting/invoices/{RECORD}"},
            headers=ai_user["headers"],
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["page"]["module"] == "accounting"
        assert body["page"]["accessible"] is False
        assert body["page"]["notice"] == no_access_sentence("Accounting")
        assert "Accounting" in body["denied_areas"]
        assert body["suggestions"] == []

    def test_needs_the_assistant(self, client, no_group_user):
        response = client.get("/ai_assistant/context", headers=no_group_user["headers"])
        assert response.status_code == 403

    def test_a_message_keeps_the_page_it_was_sent_from(
        self, client, db, ai_user, monkeypatch
    ):
        from api.v1.ai_assistant import tasks
        from core.config import config

        # Pinned, not assumed: CI runs with the assistant switched off.
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        monkeypatch.setattr(tasks.run_turn, "delay", lambda **kwargs: None)
        conversation = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()
        response = client.post(
            f"/ai_assistant/conversations/{conversation['id']}/messages",
            json={"content": "summarise this", "page_path": "/qadm/capas"},
            headers=ai_user["headers"],
        )
        assert response.status_code == 202, response.text
        message = (
            db.query(AIMessage)
            .filter(AIMessage.id == response.json()["message_id"])
            .one()
        )
        assert message.page_context == {"path": "/qadm/capas"}


# ── get_record_history ───────────────────────────────────────────────────────


def _reservation_with_a_change(db, seeded_company, facility_room):
    from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
    from api.v1.facility.services import create_reservation

    response = create_reservation(
        db,
        ReservationCreate(
            **reservation_required_fields(facility_room),
            checkin_date="2026-11-02",
            checkout_date="2026-11-05",
            is_study_related=False,
            none_study_number=f"NS-{uuid.uuid4().hex[:6]}",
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
    from api.v1.facility.models import FacilityReservation

    row = db.query(FacilityReservation).filter_by(id=response.id).one()
    row.checkout_date = date(2026, 11, 9)  # a tracked field
    db.commit()
    return row


class TestRecordHistory:
    def test_reads_the_records_tracked_changes(
        self, db, seeded_company, facility_room, facility_ai_user
    ):
        reservation = _reservation_with_a_change(db, seeded_company, facility_room)
        ctx = build_tool_context(
            db, user_id=facility_ai_user["id"], conversation_id=uuid.uuid4()
        )
        outcome = execute_tool(
            db,
            ctx,
            name="get_record_history",
            arguments={"module": "facility", "record": str(reservation.id)},
        )
        assert outcome.status == "ok", outcome.content
        assert '"field": "Check-out"' in outcome.content
        assert "2026-11-09" in outcome.content

    def test_a_user_without_the_module_is_denied_in_plain_words(
        self, db, seeded_company, facility_room, ai_user
    ):
        reservation = _reservation_with_a_change(db, seeded_company, facility_room)
        ctx = build_tool_context(
            db, user_id=ai_user["id"], conversation_id=uuid.uuid4()
        )
        outcome = execute_tool(
            db,
            ctx,
            name="get_record_history",
            arguments={"module": "facility", "record": str(reservation.id)},
        )
        assert outcome.status == "denied"
        assert no_access_sentence("Facility") in outcome.content


class TestReadOnlyRequests:
    """Asked to create or change something in an area the assistant can only
    read, the turn is told to say so plainly — not left to the model."""

    def test_a_write_request_in_a_read_only_area_is_flagged(self, seeded_company):
        from api.v1.ai_assistant.access import read_only_mentions

        ctx = _ctx(seeded_company.id, {"sop_tracker": "read"})
        flagged = read_only_mentions(ctx, "Create a new SOP for barrier gowning", set())
        assert [a.label for a in flagged] == ["Procedures"]
        assert read_only_mentions(ctx, "What is new in SOP?", set()) == []
        # Where the user can write through the assistant, nothing is flagged.
        assert read_only_mentions(ctx, "Create a new SOP", {"sop_tracker"}) == []

    async def test_the_prompt_carries_the_plain_answer(
        self, db, seeded_company, fake_llm
    ):
        ctx = _ctx(seeded_company.id, {"sop_tracker": "read"})
        fake_llm.reset([_text("ok")])
        await run_agent(
            db,
            ctx,
            history=[ChatMessage(role="user", content="Approve SOP AE:001:06")],
            on_event=lambda t, d: None,
        )
        system = fake_llm.seen_requests[0][0].content
        assert "asks to create or change something in Procedures" in system


class TestListingHelp:
    def test_newest_first_uses_the_routes_own_sort(self):
        from api.v1.ai_assistant.tools.auto import newest_sort
        from api.v1.ai_assistant.tools.catalog import (
            AutoOperation,
            QueryParam,
            Requirement,
        )

        def op(*filters):
            return AutoOperation(
                module="m",
                entity="e",
                kind="list",
                method="GET",
                path="/m/e",
                id_param=None,
                permission=Requirement(groups=()),
                summary="",
                filters=tuple(filters),
            )

        enum_sort = QueryParam(
            name="sort",
            type="enum",
            required=False,
            enum=("name_asc", "created_at_asc", "created_at_desc"),
        )
        assert newest_sort(op(enum_sort)) == "created_at_desc"
        assert newest_sort(
            op(QueryParam(name="sort", type="string", required=False))
        ) == ("-created_at")
        assert newest_sort(op()) is None

    def test_a_wrong_filter_invites_a_corrected_call(self, db, seeded_company):
        from api.v1.ai_assistant.tools import execute_tool

        ctx = _ctx(seeded_company.id, {}, is_admin=True)
        outcome = execute_tool(
            db,
            ctx,
            name="list_records",
            arguments={
                "module": "sop_tracker",
                "entity": "sops",  # an alias of documents
                "filters": {"sort_by": "last_updated"},
            },
        )
        assert outcome.status == "error"
        assert outcome.content.startswith("That call didn't work")
        assert "newest=true" in outcome.content


class TestDatedLists:
    """Calendar-style lists: times kept, required range named, "upcoming"
    computed rather than left to the model, times in company time."""

    def _op(self, *filters):
        from api.v1.ai_assistant.tools.catalog import AutoOperation, Requirement

        return AutoOperation(
            module="calendar",
            entity="calendar",
            kind="list",
            method="GET",
            path="/calendar/",
            id_param=None,
            permission=Requirement(groups=()),
            summary="",
            filters=tuple(filters),
        )

    def test_start_and_end_times_reach_the_model(self):
        from api.v1.ai_assistant.tools.auto import compact_row

        row = compact_row(
            {
                "id": "e-1",
                "title": "X-rays",
                "start_at": "2026-12-02T16:00:00Z",
                "end_at": "2026-12-02T18:00:00Z",
                "color": "#fff",
                "can_edit": True,
            }
        )
        assert row["start_at"] == "2026-12-02T16:00:00Z"
        assert row["end_at"] == "2026-12-02T18:00:00Z"
        assert "color" not in row

    def test_a_missing_required_range_is_named_before_the_call(self):
        import pytest

        from api.v1.ai_assistant.tools.auto import build_query
        from api.v1.ai_assistant.tools.catalog import QueryParam

        op = self._op(
            QueryParam(name="start", type="datetime", required=True),
            QueryParam(name="end", type="datetime", required=True),
        )
        with pytest.raises(ValueError, match="needs start, end"):
            build_query(op, {}, 10)

    def test_upcoming_fills_the_range_and_keeps_what_is_still_to_come(self):
        from datetime import UTC, datetime, timedelta

        from api.v1.ai_assistant.tools.auto import starting_from_now, upcoming_range
        from api.v1.ai_assistant.tools.catalog import QueryParam

        op = self._op(
            QueryParam(name="start", type="datetime", required=True),
            QueryParam(name="end", type="datetime", required=True),
        )
        filled = upcoming_range(op)
        assert set(filled) == {"start", "end"}

        now = datetime.now(UTC)
        iso = lambda d: d.isoformat().replace("+00:00", "Z")  # noqa: E731
        rows = [
            {"title": "later", "start_at": iso(now + timedelta(hours=3))},
            {"title": "running for months", "start_at": iso(now - timedelta(days=90))},
            {"title": "soon", "start_at": iso(now + timedelta(hours=1))},
            {
                "title": "finished this morning",
                "start_at": iso(now - timedelta(minutes=5)),
            },
            {
                "title": "all day today",
                "start_at": iso(now.replace(hour=0, minute=0)),
                "all_day": True,
            },
            {"title": "no date"},
        ]
        assert [r["title"] for r in starting_from_now(rows)] == [
            "all day today",
            "soon",
            "later",
        ]

    def test_times_are_shown_in_company_time(self):
        from zoneinfo import ZoneInfo

        from api.v1.ai_assistant.tools.auto import localize_times

        out = localize_times(
            {"start_at": "2026-12-02T16:00:00Z", "due_date": "2026-12-05", "n": 3},
            ZoneInfo("America/Chicago"),
        )
        assert out == {"start_at": "2026-12-02 10:00", "due_date": "2026-12-05", "n": 3}
