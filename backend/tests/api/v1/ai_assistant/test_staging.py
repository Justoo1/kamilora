"""v2 §A2 — two-stage tool routing against the scripted FakeProvider.

Contract under test: below the threshold the loop is byte-for-byte v1 (whole
permitted set, no meta-tools, no staging prompt); above it each completion
sees core + pinned + the active apps' tools, ``open_app`` takes effect in the
SAME turn, the active set persists on the conversation row (and the
pending-action continuation sees it), the keyword warm-start skips the hop,
the oldest app is evicted past the cap, and no completion ever sees more than
MAX_EXPOSED_TOOLS definitions.
"""

import uuid

import pytest
from pydantic import BaseModel

from api.v1.ai_assistant.agent.loop import run_agent
from api.v1.ai_assistant.llm.types import ChatMessage, CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.models import AIConversation, AIToolInvocation
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import registry as registry_module
from api.v1.ai_assistant.tools.discovery import APP_META, AppMeta
from api.v1.ai_assistant.tools.registry import (
    _TOOLS,
    MAX_ACTIVE_APPS,
    MAX_EXPOSED_TOOLS,
    PINNED_TOOL_NAMES,
    tool,
)

from .conftest import reservation_required_fields

FAKE_APPS = ("alpha", "beta", "gamma", "delta")


@pytest.fixture
def fake_apps():
    """Four throwaway apps × 3 tools, each gated on its own app's `read`, with
    APP_META entries — enough permitted tools to engage staging and enough
    apps to overflow the active-app cap. Removed afterwards."""
    registered: list[str] = []
    for app in FAKE_APPS:
        names = []
        for n in range(3):
            name = f"{app}_tool_{n}"

            class Params(BaseModel):
                q: str = ""

            @tool(
                name=name,
                description=f"{app} tool number {n}",
                required_permission=(app, ["read"]),
            )
            def handler(db, params: Params, *, ctx, _name=name):
                return {"ran": _name}

            names.append(name)
        APP_META[app] = AppMeta(
            app=app,
            label=app.title(),
            description=f"{app.title()} things.",
            aliases=(f"{app}ish",),
            tool_names=frozenset(names),
        )
        registered += names
    yield
    for name in registered:
        _TOOLS.pop(name, None)
    for app in FAKE_APPS:
        APP_META.pop(app, None)


def _ctx(company_id, apps: list[str], *, is_admin: bool = False) -> ToolContext:
    groups = [{"app_name": "ai_assistant", "permissions": "read,create"}]
    groups += [{"app_name": app, "permissions": "read,create,update"} for app in apps]
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def _user(text: str) -> list[ChatMessage]:
    return [ChatMessage(role="user", content=text)]


def _call(name: str, arguments: dict | None = None) -> CompletionResult:
    return CompletionResult(
        tool_calls=[ToolCall(name=name, arguments=arguments or {})],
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


def _tool_names(definitions) -> set[str]:
    return {d.name for d in (definitions or [])}


def _assert_cap(fake_llm) -> None:
    for i, definitions in enumerate(fake_llm.seen_tools):
        assert len(definitions or []) <= MAX_EXPOSED_TOOLS, (
            f"request {i} exposed {len(definitions)} definitions: "
            f"{sorted(_tool_names(definitions))}"
        )


async def _run(db, ctx, text, *, active_apps=None, events=None):
    return await run_agent(
        db,
        ctx,
        history=_user(text),
        on_event=(lambda t, d: events.append((t, d)))
        if events is not None
        else (lambda t, d: None),
        active_apps=active_apps,
    )


# ── v1 path ──────────────────────────────────────────────────────────────────


async def test_below_threshold_is_exactly_v1(db, seeded_company, fake_llm):
    """Today's fullest real user (accounting + facility) fits the ceiling: the
    whole permitted set is sent, no meta-tools, no staging rules."""
    ctx = _ctx(seeded_company.id, ["accounting", "facility"])
    fake_llm.reset([_text("hi")])
    turn = await _run(db, ctx, "hello")
    assert turn.active_apps == []
    sent = _tool_names(fake_llm.seen_tools[0])
    assert {"search_accounting", "transition_reservation", "list_reservations"} <= sent
    assert not ({"list_apps", "open_app"} & sent)
    assert "list_apps" not in fake_llm.seen_requests[0][0].content
    _assert_cap(fake_llm)


async def test_staging_engages_past_threshold_with_core_and_pinned_only(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, ["accounting", "facility", *FAKE_APPS])
    fake_llm.reset([_text("hi")])
    await _run(db, ctx, "hello")
    sent = _tool_names(fake_llm.seen_tools[0])
    # This ctx can write the facility.reservation entity, so the generic
    # mutation trio rides along with the meta-tools (which include the
    # generic search_records router on the staged path).
    assert sent == {
        "list_apps",
        "open_app",
        "search_records",
        "get_model_schema",
        "create_record",
        "update_record",
        # accounting/facility records have Chatter threads this ctx can read.
        "get_record_history",
        *PINNED_TOOL_NAMES,
    }
    assert "list_apps" in fake_llm.seen_requests[0][0].content
    _assert_cap(fake_llm)


# ── the two-stage hop, in one turn ───────────────────────────────────────────


async def test_list_apps_then_open_app_then_tool_in_same_turn(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, ["accounting", "facility", *FAKE_APPS])
    fake_llm.reset(
        [
            _call("list_apps"),
            _call("open_app", {"app": "facility"}),
            _call("list_reservations", {"limit": 5}),
            _text("No reservations."),
        ]
    )
    events: list = []
    turn = await _run(db, ctx, "anything open at the moment?", events=events)
    assert turn.final_text == "No reservations."
    assert turn.active_apps == ["facility"]

    # list_apps saw every permitted app, none active yet.
    listing = turn.new_messages[1]
    assert listing.tool_name == "list_apps" and not listing.is_error
    assert '"app": "facility"' in listing.content
    assert '"app": "accounting"' in listing.content
    assert (
        '"active": false' in listing.content and '"active": true' not in listing.content
    )

    # open_app answered with the activated tools…
    opened = turn.new_messages[3]
    assert opened.tool_name == "open_app" and not opened.is_error
    assert '"name": "list_reservations"' in opened.content
    # …and the NEXT completion in the same turn exposed them.
    assert "list_reservations" not in _tool_names(fake_llm.seen_tools[1])
    assert "list_reservations" in _tool_names(fake_llm.seen_tools[2])
    assert "transition_reservation" in _tool_names(fake_llm.seen_tools[2])
    # The facility call then succeeded.
    assert turn.new_messages[5].tool_name == "list_reservations"
    assert not turn.new_messages[5].is_error

    # Meta-tools are audited like any other call.
    rows = (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .order_by(AIToolInvocation.created_at)
        .all()
    )
    assert [(r.tool_name, r.status) for r in rows] == [
        ("list_apps", "ok"),
        ("open_app", "ok"),
        ("list_reservations", "ok"),
    ]
    assert ("tool_result", {"tool": "open_app", "status": "ok"}) in events
    _assert_cap(fake_llm)


async def test_open_app_unknown_or_forbidden_is_an_error_result(
    db, seeded_company, fake_llm, fake_apps
):
    # No accounting group → accounting is forbidden; no_such_app does not exist.
    ctx = _ctx(seeded_company.id, ["facility", *FAKE_APPS])
    fake_llm.reset(
        [
            _call("open_app", {"app": "no_such_app"}),
            _call("open_app", {"app": "accounting"}),
            _text("Those areas aren't available."),
        ]
    )
    turn = await _run(db, ctx, "show no_such_app")
    assert turn.final_text == "Those areas aren't available."
    assert turn.active_apps == []
    # no_such_app does not exist: the honest list of what IS open-able.
    unknown = turn.new_messages[1]
    assert unknown.is_error
    assert "not an app you can open" in unknown.content
    assert "facility" in unknown.content
    assert "accounting" not in unknown.content.split("Available:")[1].split(".")[0]
    # accounting exists but is not granted: the fixed "no access" sentence.
    forbidden = turn.new_messages[3]
    assert forbidden.is_error
    assert "You don't have access to Accounting." in forbidden.content
    assert "ask an administrator" in forbidden.content


async def test_open_app_accepts_the_label_too(db, seeded_company, fake_llm, fake_apps):
    ctx = _ctx(seeded_company.id, ["facility", *FAKE_APPS])
    fake_llm.reset([_call("open_app", {"app": "Facility"}), _text("ok")])
    turn = await _run(db, ctx, "x")
    assert turn.active_apps == ["facility"]


# ── eviction + cap ───────────────────────────────────────────────────────────


async def test_fourth_open_app_evicts_the_oldest(
    db, seeded_company, fake_llm, fake_apps, monkeypatch
):
    """Four fake apps × 3 tools: three fit under the ceiling (9 + 2 core), so
    it is the APP cap, not the definition ceiling, that evicts the oldest.
    Threshold forced low: 12 read-only fake tools sit exactly AT the default
    threshold (this test used to cross it only via tools leaked by other
    files' fixtures — now cleaned up)."""
    monkeypatch.setattr(registry_module, "STAGING_THRESHOLD", 5)
    ctx = _ctx(seeded_company.id, list(FAKE_APPS))
    fake_llm.reset(
        [
            _call("open_app", {"app": "alpha"}),
            _call("open_app", {"app": "beta"}),
            _call("open_app", {"app": "gamma"}),
            _call("open_app", {"app": "delta"}),
            _text("done"),
        ]
    )
    turn = await _run(db, ctx, "x")
    assert MAX_ACTIVE_APPS == 3
    assert turn.active_apps == ["beta", "gamma", "delta"]
    # After the eviction the alpha tools are gone and the rest are present.
    last = _tool_names(fake_llm.seen_tools[-1])
    assert "alpha_tool_0" not in last
    assert {"beta_tool_0", "gamma_tool_0", "delta_tool_0"} <= last
    _assert_cap(fake_llm)


async def test_three_active_apps_never_exceed_the_ceiling(
    db, seeded_company, fake_llm, fake_apps
):
    """accounting(5) + facility(5) + core(2) is already 12; adding a third
    app must evict rather than overflow."""
    ctx = _ctx(seeded_company.id, ["accounting", "facility", *FAKE_APPS])
    fake_llm.reset(
        [
            _call("open_app", {"app": "accounting"}),
            _call("open_app", {"app": "facility"}),
            _call("open_app", {"app": "alpha"}),
            _text("done"),
        ]
    )
    turn = await _run(db, ctx, "x")
    _assert_cap(fake_llm)
    assert len(turn.active_apps) <= MAX_ACTIVE_APPS
    assert turn.active_apps[-1] == "alpha"  # the newest is never the one evicted
    with_two = _tool_names(fake_llm.seen_tools[2])
    # core 4 (list_apps, open_app, search_records, get_record_history) +
    # generic trio 3 (ctx is write-capable) + accounting 6 + facility 4
    # (create retired to the generic surface), pinned inside.
    assert len(with_two) == 17
    final = _tool_names(fake_llm.seen_tools[3])
    assert {
        "list_apps",
        "open_app",
        *PINNED_TOOL_NAMES,
    } <= final  # pinned survive eviction
    assert {"alpha_tool_0", "alpha_tool_1", "alpha_tool_2"} <= final


async def test_reopening_an_active_app_refreshes_it_instead_of_duplicating(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, FAKE_APPS)
    fake_llm.reset([_call("open_app", {"app": "alpha"}), _text("ok")])
    turn = await _run(db, ctx, "x", active_apps=["alpha", "beta", "gamma"])
    assert turn.active_apps == ["beta", "gamma", "alpha"]


# ── keyword warm-start ───────────────────────────────────────────────────────


async def test_warm_start_seeds_facility_without_open_app(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, ["accounting", "facility", *FAKE_APPS])
    fake_llm.reset([_text("Sure — which room?")])
    turn = await _run(db, ctx, "book a room next week")
    assert turn.active_apps == ["facility"]
    first = _tool_names(fake_llm.seen_tools[0])
    assert {"list_reservations", "create_record", "get_model_schema"} <= first
    assert "query_journal_entries" not in first
    assert (
        db.query(AIToolInvocation)
        .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
        .count()
        == 0
    )  # no open_app hop happened


async def test_warm_start_matches_whole_words_only(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, ["accounting", "facility", *FAKE_APPS])
    fake_llm.reset([_text("?")])
    # "billion"/"bookkeeping" must not light up accounting/facility.
    turn = await _run(db, ctx, "a billion bookkeeping questions about alphaish stuff")
    assert turn.active_apps == ["alpha"]


async def test_warm_start_only_seeds_apps_the_user_holds(
    db, seeded_company, fake_llm, fake_apps
):
    ctx = _ctx(seeded_company.id, ["facility", *FAKE_APPS])  # no accounting
    fake_llm.reset([_text("?")])
    turn = await _run(db, ctx, "show me last month's invoices and the room bookings")
    assert turn.active_apps == ["facility"]


# ── persistence through run_turn and the pending-action continuation ────────


def _start(client, user) -> str:
    return client.post(
        "/ai_assistant/conversations", json={}, headers=user["headers"]
    ).json()["id"]


def _send(client, user, conversation_id: str, content: str):
    return client.post(
        f"/ai_assistant/conversations/{conversation_id}/messages",
        json={"content": content},
        headers=user["headers"],
    )


def test_active_apps_persist_on_the_conversation_row(
    client, db, facility_ai_user, fake_llm, monkeypatch
):
    """Force staging for a real (facility-only) user by lowering the
    threshold; the row must carry what the turn activated and the detail
    endpoint must show it."""
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
    monkeypatch.setattr(registry_module, "STAGING_THRESHOLD", 0)
    fake_llm.reset([_call("open_app", {"app": "facility"}), _text("Loaded.")])
    conversation_id = _start(client, facility_ai_user)
    assert _send(client, facility_ai_user, conversation_id, "hello").status_code == 202

    row = db.query(AIConversation).filter(AIConversation.id == conversation_id).one()
    assert row.active_apps == ["facility"]
    detail = client.get(
        f"/ai_assistant/conversations/{conversation_id}",
        headers=facility_ai_user["headers"],
    ).json()
    assert detail["active_apps"] == ["facility"]

    # The next turn starts from the persisted set — facility tools are
    # exposed on its FIRST completion, no hop needed.
    fake_llm.reset([_text("still here")])
    _send(client, facility_ai_user, conversation_id, "and now?")
    assert "list_reservations" in _tool_names(fake_llm.seen_tools[0])


def test_pending_action_continuation_sees_the_same_active_set(
    client, db, facility_ai_user, facility_room, fake_llm, monkeypatch
):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
    monkeypatch.setattr(registry_module, "STAGING_THRESHOLD", 0)
    ref = f"NS-{uuid.uuid4().hex[:6]}"
    fake_llm.reset(
        [
            _call(
                "create_record",
                {
                    "module": "facility",
                    "entity": "reservation",
                    "fields_data": {
                        **reservation_required_fields(facility_room),
                        "checkin_date": "2026-11-02",
                        "checkout_date": "2026-11-05",
                        "is_study_related": False,
                        "none_study_number": ref,
                        "lines": [
                            {
                                "room_id": str(facility_room.id),
                                "check_in": "2026-11-02",
                                "check_out": "2026-11-05",
                            }
                        ],
                    },
                },
            ),
            _text("Done — created in draft."),
        ]
    )
    conversation_id = _start(client, facility_ai_user)
    # "book" + "room" warm-start facility; the mutating call pauses the turn.
    _send(client, facility_ai_user, conversation_id, "book a room for NS")
    row = db.query(AIConversation).filter(AIConversation.id == conversation_id).one()
    assert row.active_apps == ["facility"]  # persisted even though the turn paused
    assert "create_record" in _tool_names(fake_llm.seen_tools[0])

    action_id = client.get(
        f"/ai_assistant/conversations/{conversation_id}",
        headers=facility_ai_user["headers"],
    ).json()["pending_actions"][0]["id"]
    approved = client.post(
        f"/ai_assistant/pending-actions/{action_id}/approve",
        headers=facility_ai_user["headers"],
    )
    assert approved.status_code == 202, approved.text
    # The continuation's completion still had facility loaded (no warm-start
    # could have helped it: the last user message is from the paused turn).
    assert "transition_reservation" in _tool_names(fake_llm.seen_tools[1])
    db.refresh(row)
    assert row.active_apps == ["facility"]
