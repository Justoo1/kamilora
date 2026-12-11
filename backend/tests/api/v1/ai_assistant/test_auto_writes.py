"""Phase 4 — auto-catalog WRITES through the unchanged approval pipeline.

partners is the first (and only) module with auto writes enabled. Under test:
a create/update is only ever PROPOSED in the turn (pending, deterministic
preview, nothing written); approval runs the frozen arguments through the
module's own route as the user; an update's preview is an old → new diff of
only the changed fields with the record's fingerprint frozen on the pending
action; approval refuses a record that changed since proposal, a missing
fingerprint, and a permission revoked in between; read-only modules and
Tier 2 descriptors are untouched.

Rows are seeded with unique names: the test DB is shared-tenant.
"""

import dataclasses
import uuid

import pytest

from api.v1.ai_assistant.llm.types import CompletionResult, ToolCall, Usage
from api.v1.ai_assistant.models import AIPendingAction, PendingActionStatus
from api.v1.ai_assistant.tool_context import build_tool_context
from api.v1.ai_assistant.tools import execute_tool
from api.v1.ai_assistant.tools.entities import _ENTITIES, resolve_write_entity
from api.v1.partners.models import Partner

from .conftest import _make_user


@pytest.fixture
def partners_manager(client, db, seeded_company):
    return _make_user(
        client,
        db,
        seeded_company,
        group_name="AI Assistant User",
        extra_groups=[("partners", "Contact Manager")],
    )


@pytest.fixture
def partners_viewer(client, db, seeded_company):
    return _make_user(
        client,
        db,
        seeded_company,
        group_name="AI Assistant User",
        extra_groups=[("partners", "Contact User")],
    )


@pytest.fixture
def partner(db, seeded_company):
    row = Partner(company_id=seeded_company.id, name=f"AIW-{uuid.uuid4().hex[:10]}")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _ctx(db, user):
    return build_tool_context(db, user_id=user["id"], conversation_id=uuid.uuid4())


def _propose(db, ctx, name, **arguments):
    return execute_tool(db, ctx, name=name, arguments=arguments)


def _approve(db, ctx, outcome, name, fingerprint=None):
    return execute_tool(
        db,
        ctx,
        name=name,
        arguments=outcome.pending_arguments,
        allow_mutating=True,
        expected_fingerprint=fingerprint,
    )


def _fresh(db, partner) -> Partner:
    db.expire_all()
    return db.query(Partner).filter(Partner.id == partner.id).one()


# ── create ───────────────────────────────────────────────────────────────────


def test_create_is_proposed_then_executed_on_approval(
    db, partners_manager, seeded_company
):
    ctx = _ctx(db, partners_manager)
    name = f"AIW-NEW-{uuid.uuid4().hex[:8]}"
    proposed = _propose(
        db,
        ctx,
        "create_record",
        module="partners",
        entity="partner",
        fields_data={"name": name, "partner_type": "company", "city": "Accra"},
    )
    assert proposed.status == "pending", proposed.content
    assert name in proposed.content and "City: Accra" in proposed.content
    assert db.query(Partner).filter(Partner.name == name).count() == 0  # nothing yet

    done = _approve(db, ctx, proposed, "create_record")
    assert done.status == "ok", done.content
    row = db.query(Partner).filter(Partner.name == name).one()
    assert row.company_id == seeded_company.id and row.city == "Accra"


def test_create_validates_against_the_route_schema(db, partners_manager):
    out = _propose(
        db,
        _ctx(db, partners_manager),
        "create_record",
        module="partners",
        entity="partners",
        fields_data={"city": "Accra"},
    )
    assert out.status == "error" and "name" in out.content


def test_viewer_cannot_propose(db, partners_viewer):
    out = _propose(
        db,
        _ctx(db, partners_viewer),
        "create_record",
        module="partners",
        entity="partners",
        fields_data={"name": "x"},
    )
    assert out.status == "denied", out.content


# ── update ───────────────────────────────────────────────────────────────────


def test_update_previews_only_changed_fields_and_freezes_fingerprint(
    db, partners_manager, partner
):
    out = _propose(
        db,
        _ctx(db, partners_manager),
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"name": partner.name, "city": "Kumasi"},
    )
    assert out.status == "pending", out.content
    assert "City: (empty) → Kumasi" in out.content
    assert "Name:" not in out.content  # unchanged → not in the diff
    assert out.target_fingerprint and len(out.target_fingerprint) == 64


def test_update_by_reference_name(db, partners_manager, partner):
    out = _propose(
        db,
        _ctx(db, partners_manager),
        "update_record",
        module="partners",
        entity="partners",
        record_id=partner.name,
        fields_data={"city": "Tamale"},
    )
    assert out.status == "pending", out.content


def test_update_executes_against_unchanged_record(db, partners_manager, partner):
    ctx = _ctx(db, partners_manager)
    proposed = _propose(
        db,
        ctx,
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"city": "Kumasi"},
    )
    done = _approve(db, ctx, proposed, "update_record", proposed.target_fingerprint)
    assert done.status == "ok", done.content
    assert '"changed_fields": ["city"]' in done.content
    assert _fresh(db, partner).city == "Kumasi"


def test_update_refused_when_record_changed_since_proposal(
    db, partners_manager, partner
):
    ctx = _ctx(db, partners_manager)
    proposed = _propose(
        db,
        ctx,
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"city": "Kumasi"},
    )
    row = _fresh(db, partner)
    row.phone = "+233000000"  # someone else edits it in between
    db.commit()

    done = _approve(db, ctx, proposed, "update_record", proposed.target_fingerprint)
    assert done.status == "error"
    assert "record changed since proposal, re-preview" in done.content
    assert _fresh(db, partner).city is None


def test_update_refused_without_fingerprint(db, partners_manager, partner):
    ctx = _ctx(db, partners_manager)
    proposed = _propose(
        db,
        ctx,
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"city": "Kumasi"},
    )
    done = _approve(db, ctx, proposed, "update_record", fingerprint=None)
    assert done.status == "error" and "fingerprint" in done.content
    assert _fresh(db, partner).city is None


def test_update_refused_when_permission_revoked_before_approval(
    db, partners_manager, partner
):
    ctx = _ctx(db, partners_manager)
    proposed = _propose(
        db,
        ctx,
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"city": "Kumasi"},
    )
    revoked = dataclasses.replace(
        ctx,
        groups=[g for g in ctx.groups if g["app_name"] != "partners"]
        + [{"app_name": "partners", "permissions": "read"}],
    )
    done = _approve(db, revoked, proposed, "update_record", proposed.target_fingerprint)
    assert done.status == "denied", done.content
    assert _fresh(db, partner).city is None


def test_no_op_update_is_rejected_before_approval(db, partners_manager, partner):
    out = _propose(
        db,
        _ctx(db, partners_manager),
        "update_record",
        module="partners",
        entity="partners",
        record_id=str(partner.id),
        fields_data={"name": partner.name},
    )
    assert out.status == "error" and "nothing would change" in out.content


# ── policy + precedence ──────────────────────────────────────────────────────


def test_read_only_module_has_no_auto_writes(db, client, seeded_company):
    user = _make_user(
        client,
        db,
        seeded_company,
        group_name="AI Assistant User",
        extra_groups=[("deviation_tracker", "Deviation Reporter")],
    )
    out = _propose(
        db,
        _ctx(db, user),
        "create_record",
        module="deviation_tracker",
        entity="deviations",
        fields_data={"title": "x"},
    )
    # Read-only for the assistant: the plain sentence for the user, not a
    # list of record types to try.
    assert out.status == "error"
    assert (
        "I can look up Deviation Tracker records, but I can't create or change them"
        in (out.content)
    )


def test_tier2_descriptor_wins_over_auto():
    from api.v1.ai_assistant.tools.discovery import ensure_discovered

    ensure_discovered()
    assert (
        resolve_write_entity("facility", "reservation")
        is _ENTITIES[("facility", "reservation")]
    )
    with pytest.raises(ValueError):  # no auto twin under the plural spelling
        resolve_write_entity("facility", "reservations")


# ── end to end: card persisted with fingerprint, approve, stale refusal ──────


def _call(name: str, arguments: dict) -> CompletionResult:
    return CompletionResult(
        tool_calls=[
            ToolCall(id=f"call_{uuid.uuid4().hex[:6]}", name=name, arguments=arguments)
        ],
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


@pytest.mark.parametrize("edited_in_between", [False, True])
def test_end_to_end_approval(
    client, db, partners_manager, partner, fake_llm, monkeypatch, edited_in_between
):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
    fake_llm.reset(
        [
            _call(
                "update_record",
                {
                    "module": "partners",
                    "entity": "partners",
                    "record_id": str(partner.id),
                    "fields_data": {"city": "Ho"},
                },
            ),
            _text("Finished."),
        ]
    )
    headers = partners_manager["headers"]
    conversation_id = client.post(
        "/ai_assistant/conversations", json={}, headers=headers
    ).json()["id"]
    client.post(
        f"/ai_assistant/conversations/{conversation_id}/messages",
        json={"content": f"set {partner.name}'s city to Ho"},
        headers=headers,
    )
    action = (
        db.query(AIPendingAction)
        .filter(AIPendingAction.conversation_id == conversation_id)
        .one()
    )
    assert action.target_fingerprint and "City: (empty) → Ho" in action.preview

    if edited_in_between:
        row = _fresh(db, partner)
        row.mobile = "+233111111"
        db.commit()

    approved = client.post(
        f"/ai_assistant/pending-actions/{action.id}/approve", headers=headers
    )
    assert approved.status_code == 202, approved.text
    db.expire_all()
    action = db.query(AIPendingAction).filter(AIPendingAction.id == action.id).one()
    if edited_in_between:
        assert action.status == PendingActionStatus.failed
        assert "record changed since proposal" in action.result["summary"]
        assert _fresh(db, partner).city is None
    else:
        assert action.status == PendingActionStatus.executed, action.result
        assert _fresh(db, partner).city == "Ho"
