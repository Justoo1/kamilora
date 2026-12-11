"""Pre-sign checks (get_record check=true) and the report-page context that
lets the assistant explain a report against the previous period."""

import uuid
from datetime import date

from api.v1.ai_assistant.page_context import page_prompt, resolve_page, suggestions
from api.v1.ai_assistant.tool_context import ToolContext, build_tool_context
from api.v1.ai_assistant.tools import execute_tool
from api.v1.ai_assistant.tools.catalog import AutoEntity
from api.v1.ai_assistant.tools.record_checks import check_record

from .conftest import reservation_required_fields

TODAY = date(2026, 12, 1)
ENTITY = AutoEntity(module="nowhere", entity="things", label="Things")


def _rules(record: dict) -> dict[str, str]:
    return {f.field: f.rule for f in check_record(record, ENTITY, TODAY)}


class TestRules:
    def test_end_before_start(self):
        found = _rules({"start_date": "2026-11-10", "end_date": "2026-11-02"})
        assert found == {"end_date": "end_before_start"}
        assert _rules({"date_from": "2026-11-01", "date_to": "2026-11-02"}) == {}

    def test_future_dates_for_things_that_happened(self):
        assert _rules({"received_date": "2026-12-05"}) == {
            "received_date": "future_happened"
        }
        assert _rules({"received_date": "2026-11-30"}) == {}

    def test_past_due_only_while_open(self):
        assert _rules({"due_date": "2026-11-20", "state": "open"}) == {
            "due_date": "past_due"
        }
        assert _rules({"due_date": "2026-11-20", "state": "closed"}) == {}

    def test_empty_narrative_but_not_an_absent_one(self):
        assert _rules({"root_cause": "", "corrective_action": "Retrain staff"}) == {
            "root_cause": "narrative_empty"
        }
        assert _rules({"corrective_action": "Retrain staff"}) == {}

    def test_messages_name_the_field_in_words(self):
        (finding,) = check_record(
            {"start_date": "2026-11-10", "end_date": "2026-11-02"}, ENTITY, TODAY
        )
        assert (
            finding.message
            == "End date (2026-11-02) is before Start date (2026-11-10)."
        )


def test_get_record_with_check_attaches_findings(db, seeded_company, facility_room):
    """End to end through the real route: check=true adds the findings block
    and its instructions; without it the result is unchanged."""
    from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
    from api.v1.facility.services import create_reservation
    from tests.helpers.users import create_verified_user

    created = create_reservation(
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
    user = create_verified_user(db, company_id=seeded_company.id, is_admin=True)
    ctx = build_tool_context(db, user_id=user.id, conversation_id=uuid.uuid4())
    arguments = {
        "module": "facility",
        "entity": "reservations",
        "record": str(created.id),
    }

    checked = execute_tool(
        db, ctx, name="get_record", arguments={**arguments, "check": True}
    )
    assert checked.status == "ok", checked.content
    assert '"findings": [' in checked.content
    assert "Never say the record is ready to sign" in checked.content

    plain = execute_tool(db, ctx, name="get_record", arguments=arguments)
    assert '"checks"' not in plain.content


class TestReportPages:
    def _ctx(self, company_id) -> ToolContext:
        return ToolContext(
            user_id=uuid.uuid4(),
            company_id=company_id,
            is_admin=True,
            conversation_id=uuid.uuid4(),
            groups=[],
        )

    def test_a_report_page_names_the_report_and_compares_periods(self, seeded_company):
        ctx = self._ctx(seeded_company.id)
        page = resolve_page(ctx, "/accounting/reports/trial-balance")
        assert page is not None and page.report == "Trial Balance"
        assert "the period before it" in page_prompt(page)
        assert suggestions(ctx, page)[0].startswith("Explain this report")

    def test_the_reports_index(self, seeded_company):
        page = resolve_page(self._ctx(seeded_company.id), "/accounting/reports")
        assert page is not None and page.report == "Reports"

    def test_a_record_page_offers_the_pre_sign_check(self, seeded_company):
        ctx = self._ctx(seeded_company.id)
        page = resolve_page(ctx, "/qadm/capas/0b6f3c1e-4a57-4d2b-9a43-2f1d5c7e8a90")
        assert any("before it is signed" in s for s in suggestions(ctx, page))
        assert "check=true" in page_prompt(page)


class TestRecordCheckEndpoint:
    """GET /ai_assistant/record-check — the signature dialog's "Check for
    gaps": findings only, through the same permission check and audit."""

    def _reservation(self, db, room):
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

    def test_returns_findings_for_a_record_the_user_can_open(
        self, client, db, facility_ai_user, facility_room
    ):
        from api.v1.ai_assistant.models import AIToolInvocation

        reservation = self._reservation(db, facility_room)
        response = client.get(
            "/ai_assistant/record-check",
            params={
                "module": "facility",
                "entity": "reservations",
                "record_id": str(reservation.id),
            },
            headers=facility_ai_user["headers"],
        )
        assert response.status_code == 200, response.text
        assert isinstance(response.json()["findings"], list)
        audit = (
            db.query(AIToolInvocation)
            .filter(
                AIToolInvocation.user_id == facility_ai_user["id"],
                AIToolInvocation.tool_name == "get_record",
            )
            .order_by(AIToolInvocation.created_at.desc())
            .first()
        )
        assert audit is not None and audit.arguments["check"] is True

    def test_refuses_a_record_the_user_cannot_open(
        self, client, db, ai_user, facility_room
    ):
        reservation = self._reservation(db, facility_room)
        response = client.get(
            "/ai_assistant/record-check",
            params={
                "module": "facility",
                "entity": "reservations",
                "record_id": str(reservation.id),
            },
            headers=ai_user["headers"],
        )
        assert response.status_code in (403, 422)


# The record types whose signature dialogs offer "Check for gaps"
# (frontend: SignatureConfirmDialog checkRecord=…). Each needs a catalog get
# route, or the check would always answer "can't be checked".
SIGNED_RECORD_TYPES = (
    ("qadm", "audits"),
    ("qadm", "capas"),
    ("qadm", "deviations"),
    ("qadm", "document_formats"),
    ("qadm", "findings"),
    ("deviation_tracker", "capas"),
    ("deviation_tracker", "deviations"),
)


def test_every_signed_record_type_can_be_checked():
    from api.v1.ai_assistant.tools.catalog import get_catalog

    catalog = get_catalog()
    for module, entity in SIGNED_RECORD_TYPES:
        assert "get" in catalog.modules[module].entities[entity].operations, (
            module,
            entity,
        )
