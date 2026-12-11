"""Registry exposure rules: a user's tool list is their permission set."""

import uuid

from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import build_registry


def _ctx(groups: list[dict], *, is_admin: bool = False) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


ACCOUNTING_TOOLS = {
    "search_accounting",
    "query_journal_entries",
    "get_journal_entry",
    "list_transactions",
    "generate_financial_report",
    "suggest_bank_matches",
}
FACILITY_TOOLS = {"check_room_availability", "list_reservations", "get_reservation"}


def test_accounting_only_user_sees_accounting_tools():
    names = {
        s.name
        for s in build_registry(
            _ctx([{"app_name": "accounting", "permissions": "read"}])
        )
    }
    assert names >= ACCOUNTING_TOOLS
    assert not (FACILITY_TOOLS & names)


def test_facility_only_user_sees_facility_tools():
    names = {
        s.name
        for s in build_registry(_ctx([{"app_name": "facility", "permissions": "read"}]))
    }
    assert names >= FACILITY_TOOLS
    assert not (ACCOUNTING_TOOLS & names)


def test_no_groups_means_no_tools():
    assert build_registry(_ctx([])) == []


def test_admin_sees_all_read_tools():
    names = {s.name for s in build_registry(_ctx([], is_admin=True))}
    assert names >= ACCOUNTING_TOOLS | FACILITY_TOOLS


def test_definitions_are_flat_schemas():
    spec = next(
        s
        for s in build_registry(_ctx([], is_admin=True))
        if s.name == "generate_financial_report"
    )
    definition = spec.definition()
    text = str(definition.parameters)
    assert "$ref" not in text and "$defs" not in text
    assert definition.parameters["type"] == "object"
