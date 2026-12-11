"""Phase 4: report PDF deep links + the admin usage view."""

import uuid

from api.v1.ai_assistant.llm.types import CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import execute_tool


def _admin_ctx(company_id) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=True,
        conversation_id=uuid.uuid4(),
        groups=[],
    )


class TestReportPdfLink:
    def test_pdf_link_returns_existing_endpoint_path(self, db, seeded_company):
        import json

        outcome = execute_tool(
            db,
            _admin_ctx(seeded_company.id),
            name="generate_financial_report",
            arguments={
                "report": "profit_and_loss",
                "date_from": "2026-07-01",
                "date_to": "2026-09-30",
                "format": "pdf_link",
            },
        )
        assert outcome.status == "ok", outcome.content
        payload = json.loads(outcome.content)
        # The DEEP LINK design: the existing accounting endpoint with the same
        # params — no worker rendering, no stored artifact.
        assert payload["pdf_path"] == (
            "/accounting/reports/profit-and-loss/pdf"
            "?date_from=2026-07-01&date_to=2026-09-30"
        )

    def test_as_of_and_filter_params_carry_through(self, db, seeded_company):
        import json

        partner_id = str(uuid.uuid4())
        outcome = execute_tool(
            db,
            _admin_ctx(seeded_company.id),
            name="generate_financial_report",
            arguments={
                "report": "partner_ageing",
                "as_of_date": "2026-09-30",
                "report_type": "payable",
                "partner_id": partner_id,
                "format": "pdf_link",
            },
        )
        payload = json.loads(outcome.content)
        assert payload["pdf_path"].startswith("/accounting/reports/partner-ageing/pdf?")
        assert "as_of_date=2026-09-30" in payload["pdf_path"]
        assert "report_type=payable" in payload["pdf_path"]
        assert partner_id in payload["pdf_path"]

    def test_summary_default_has_no_pdf_path(self, db, seeded_company):
        import json

        outcome = execute_tool(
            db,
            _admin_ctx(seeded_company.id),
            name="generate_financial_report",
            arguments={"report": "balance_sheet", "as_of_date": "2026-09-30"},
        )
        assert "pdf_path" not in json.loads(outcome.content)


class TestUsageEndpoint:
    def test_requires_manage_config(self, client, ai_user):
        response = client.get("/ai_assistant/usage", headers=ai_user["headers"])
        assert response.status_code == 403

    def test_aggregates_turns_tokens_and_denials(
        self, client, db, ai_admin_user, ai_user, fake_llm, echo_tool, monkeypatch
    ):
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        # One real turn by ai_user: a denied tool call (no accounting group)
        # followed by a text answer — exercises every aggregate at once.
        fake_llm.reset(
            [
                CompletionResult(
                    tool_calls=[
                        ToolCall(name="search_accounting", arguments={"q": "acme"})
                    ],
                    stop_reason="tool_use",
                    usage=Usage(input_tokens=11, output_tokens=3),
                    provider="fake",
                    model="scripted",
                ),
                CompletionResult(
                    text="I lack accounting access.",
                    stop_reason="end_turn",
                    usage=Usage(input_tokens=13, output_tokens=7),
                    provider="fake",
                    model="scripted",
                ),
            ]
        )
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]
        client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "find acme"},
            headers=ai_user["headers"],
        )

        report = client.get(
            "/ai_assistant/usage", headers=ai_admin_user["headers"]
        ).json()
        assert report["totals"]["turns"] >= 1
        assert report["totals"]["output_tokens"] >= 10
        assert report["totals"]["denied_tool_calls"] >= 1
        row = next(u for u in report["users"] if u["user_id"] == str(ai_user["id"]))
        assert row["email"] == ai_user["email"]
        assert row["denied_tool_calls"] >= 1
        providers = {p["provider"] for p in report["providers"]}
        assert "fake" in providers
