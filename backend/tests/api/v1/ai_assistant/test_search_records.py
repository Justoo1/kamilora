"""The generic ``search_records`` router + QADM's ai_tools + the hardened
base prompt.

Contract under test (the RPT-2026-0005 incident, 2026-10-10): a QADM
reference must be resolvable (qadm/ai_tools.py exists and search_records
routes to it), an unknown module must come back as a clean, honest
"not searchable" error — never a fallback to another module's search — the
permission checked is the TARGET module's, and the base system prompt (not
just the staged one) names the user's real areas and forbids substituting an
unrelated tool."""

import uuid

import pytest

from api.v1.ai_assistant.agent.loop import run_agent
from api.v1.ai_assistant.agent.prompts import build_system_prompt
from api.v1.ai_assistant.llm.types import ChatMessage, CompletionResult, Usage
from api.v1.ai_assistant.models import AIToolInvocation
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools.registry import execute_tool
from api.v1.qadm.models import DocumentFormat, DocumentFormatType


def _ctx(company_id, groups: list[dict]) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def _qadm_reader(company_id) -> ToolContext:
    return _ctx(
        company_id,
        [
            {"app_name": "ai_assistant", "permissions": "read,create"},
            {"app_name": "qadm", "permissions": "read"},
        ],
    )


@pytest.fixture
def document_format(db, seeded_company):
    """One report-production row with a unique RPT reference — shared-tenant
    safe: every assertion searches for THIS reference, never trusts a list."""
    format_type = DocumentFormatType(
        company_id=seeded_company.id,
        name=f"TK {uuid.uuid4().hex[:4]}",
        standard_time_frame_days=30,
    )
    db.add(format_type)
    db.flush()
    production = DocumentFormat(
        company_id=seeded_company.id,
        production_number=f"RPT-2099-{uuid.uuid4().hex[:4].upper()}",
        format_type_id=format_type.id,
    )
    db.add(production)
    db.commit()
    db.refresh(production)
    return production


def _text(text: str) -> CompletionResult:
    return CompletionResult(
        text=text,
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
        provider="fake",
        model="scripted",
    )


# ── search_records routing ───────────────────────────────────────────────────


class TestSearchRecords:
    def test_routes_to_qadm_and_finds_the_reference(
        self, db, seeded_company, document_format
    ):
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="search_records",
            arguments={"module": "qadm", "q": document_format.production_number},
        )
        assert outcome.status == "ok", outcome.content
        assert document_format.production_number in outcome.content
        assert '"category": "document_format"' in outcome.content
        assert str(document_format.id) in outcome.content

    def test_resolves_label_and_alias_spellings(
        self, db, seeded_company, document_format
    ):
        ctx = _qadm_reader(seeded_company.id)
        for spelling in ("Quality Assurance (QADM)", "qa", "QADM"):
            outcome = execute_tool(
                db,
                ctx,
                name="search_records",
                arguments={
                    "module": spelling,
                    "q": document_format.production_number,
                },
            )
            assert outcome.status == "ok", (spelling, outcome.content)
            assert '"module": "qadm"' in outcome.content

    def test_unknown_module_is_an_honest_correctable_error(self, db, seeded_company):
        """The exact failure class from the incident: no fallback execution,
        a message that names what IS searchable, audited as an error."""
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="search_records",
            arguments={"module": "no_such_app", "q": "whatever"},
        )
        assert outcome.status == "error" and outcome.is_error
        assert "No searchable module" in outcome.content
        assert "qadm" in outcome.content  # the honest list
        assert "do not have access" in outcome.content
        row = (
            db.query(AIToolInvocation)
            .filter(
                AIToolInvocation.conversation_id == ctx.conversation_id,
                AIToolInvocation.tool_name == "search_records",
            )
            .one()
        )
        assert row.status == "error"

    def test_existing_module_without_a_grant_says_no_access(self, db, seeded_company):
        """HR exists but this user holds no HR group: the model is handed the
        fixed sentence to give the user, not a list of other modules."""
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="search_records",
            arguments={"module": "hr", "q": "whatever"},
        )
        assert outcome.is_error
        assert "You don't have access to HR." in outcome.content
        assert "ask an administrator" in outcome.content

    def test_permission_checked_is_the_target_modules(self, db, seeded_company):
        """Holding ai_assistant alone must not open qadm through the router."""
        ctx = _ctx(
            seeded_company.id,
            [{"app_name": "ai_assistant", "permissions": "read,create"}],
        )
        outcome = execute_tool(
            db,
            ctx,
            name="search_records",
            arguments={"module": "qadm", "q": "RPT-2099"},
        )
        assert outcome.status == "denied" and outcome.is_error
        # A denial carries the plain sentence for the user, by the app's label.
        assert "You don't have access to Quality Assurance (QADM)." in outcome.content


# ── QADM's own tools ─────────────────────────────────────────────────────────


class TestQadmTools:
    def test_get_qadm_record_by_reference_prefix(
        self, db, seeded_company, document_format
    ):
        """'RPT-…' implies document_format — no record_type needed, which is
        exactly how a model quoting the user's reference will call it."""
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="get_qadm_record",
            arguments={"reference": document_format.production_number},
        )
        assert outcome.status == "ok", outcome.content
        assert '"record_type": "document_format"' in outcome.content
        assert '"state": "draft"' in outcome.content
        assert '"tasks"' in outcome.content

    def test_get_qadm_record_by_uuid(self, db, seeded_company, document_format):
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="get_qadm_record",
            arguments={"reference": str(document_format.id)},
        )
        assert outcome.status == "ok", outcome.content
        assert document_format.production_number in outcome.content

    def test_unknown_reference_is_a_correctable_error(self, db, seeded_company):
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="get_qadm_record",
            arguments={"reference": "RPT-1900-9999"},
        )
        assert outcome.status == "error"
        assert "search_qadm" in outcome.content

    def test_list_rejects_bogus_state_naming_the_valid_ones(self, db, seeded_company):
        ctx = _qadm_reader(seeded_company.id)
        outcome = execute_tool(
            db,
            ctx,
            name="list_qadm_records",
            arguments={"record_type": "audit", "state": "bogus"},
        )
        assert outcome.status == "error"
        assert "Valid states" in outcome.content and "draft" in outcome.content

    def test_qadm_tools_denied_without_qadm_read(self, db, seeded_company):
        ctx = _ctx(
            seeded_company.id,
            [{"app_name": "ai_assistant", "permissions": "read,create"}],
        )
        outcome = execute_tool(db, ctx, name="search_qadm", arguments={"q": "RPT-2099"})
        assert outcome.status == "denied"


# ── the hardened base prompt ─────────────────────────────────────────────────


class TestPromptHardening:
    def test_coverage_line_renders_the_users_real_areas(self, db, seeded_company):
        ctx = _qadm_reader(seeded_company.id)
        prompt = build_system_prompt(
            db, ctx, app_labels=["Accounting", "Quality Assurance (QADM)"]
        )
        assert "these application areas only: Accounting, Quality Assurance" in prompt
        assert "NEVER substitute" in prompt  # base rule, no staging needed
        assert "list_apps" not in prompt  # staging rules stayed out

    def test_no_areas_is_said_honestly(self, db, seeded_company):
        ctx = _qadm_reader(seeded_company.id)
        prompt = build_system_prompt(db, ctx, app_labels=[])
        assert "no application areas" in prompt

    async def test_unstaged_loop_prompt_names_areas_and_forbids_substitution(
        self, db, seeded_company, fake_llm
    ):
        """A read-only accounting+qadm user stays unstaged (8 tools) — the
        incident's guardrail must be in THIS prompt, not just the staged one."""
        ctx = _ctx(
            seeded_company.id,
            [
                {"app_name": "ai_assistant", "permissions": "read,create"},
                {"app_name": "accounting", "permissions": "read"},
                {"app_name": "qadm", "permissions": "read"},
            ],
        )
        fake_llm.reset([_text("hi")])
        await run_agent(
            db,
            ctx,
            history=[ChatMessage(role="user", content="hello")],
            on_event=lambda t, d: None,
        )
        sent = {d.name for d in fake_llm.seen_tools[0] or []}
        assert {"search_accounting", "search_qadm", "get_qadm_record"} <= sent
        assert "list_apps" not in sent  # unstaged
        prompt = fake_llm.seen_requests[0][0].content
        assert "Accounting" in prompt
        assert "Quality Assurance (QADM)" in prompt
        assert "NEVER substitute" in prompt

    async def test_staged_write_user_gets_search_records_and_warm_start(
        self, db, seeded_company, fake_llm, document_format
    ):
        """accounting+facility+qadm with write perms crosses the threshold:
        search_records is exposed, and a message quoting an RPT reference
        warm-starts qadm so its own tools are already loaded."""
        ctx = _ctx(
            seeded_company.id,
            [
                {"app_name": "ai_assistant", "permissions": "read,create"},
                {"app_name": "accounting", "permissions": "read"},
                {"app_name": "facility", "permissions": "read,create,update"},
                {"app_name": "qadm", "permissions": "read"},
            ],
        )
        fake_llm.reset([_text("hi")])
        turn = await run_agent(
            db,
            ctx,
            history=[
                ChatMessage(
                    role="user",
                    content=(
                        "Tell me more about this qadm record "
                        f"{document_format.production_number}"
                    ),
                )
            ],
            on_event=lambda t, d: None,
        )
        assert "qadm" in turn.active_apps
        sent = {d.name for d in fake_llm.seen_tools[0] or []}
        assert "search_records" in sent
        assert {"search_qadm", "get_qadm_record"} <= sent  # warm-started
        assert "search_records" in fake_llm.seen_requests[0][0].content
