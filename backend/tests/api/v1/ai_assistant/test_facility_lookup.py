"""get_reservation resolves the human reservation number the user actually
quotes (R/00007) — the lookup the model previously tried, and failed,
to do through search_accounting."""

import json
import uuid

from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools import execute_tool

from .conftest import reservation_required_fields


def _ctx(company_id) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=company_id,
        is_admin=True,
        conversation_id=uuid.uuid4(),
        groups=[],
    )


def _make_reservation(db, room):
    from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
    from api.v1.facility.services import create_reservation

    return create_reservation(
        db,
        ReservationCreate(
            **reservation_required_fields(room),
            checkin_date="2026-11-20",
            checkout_date="2026-11-22",
            is_study_related=False,
            none_study_number=f"NS-{uuid.uuid4().hex[:6]}",
            lines=[
                ReservationLineCreate(
                    room_id=room.id, check_in="2026-11-20", check_out="2026-11-22"
                )
            ],
        ),
        company_id=room.company_id,
    )


def test_get_reservation_by_number_case_insensitive(db, facility_room):
    reservation = _make_reservation(db, facility_room)
    outcome = execute_tool(
        db,
        _ctx(facility_room.company_id),
        name="get_reservation",
        arguments={"reservation_no": f" {reservation.reservation_no.lower()} "},
    )
    assert outcome.status == "ok", outcome.content
    payload = json.loads(outcome.content)
    assert payload["id"] == str(reservation.id)
    assert payload["reservation_no"] == reservation.reservation_no


def test_get_reservation_by_uuid_still_works(db, facility_room):
    reservation = _make_reservation(db, facility_room)
    outcome = execute_tool(
        db,
        _ctx(facility_room.company_id),
        name="get_reservation",
        arguments={"reservation_id": str(reservation.id)},
    )
    assert outcome.status == "ok", outcome.content
    assert json.loads(outcome.content)["reservation_no"] == reservation.reservation_no


def test_unknown_number_is_an_honest_error_result(db, facility_room):
    outcome = execute_tool(
        db,
        _ctx(facility_room.company_id),
        name="get_reservation",
        arguments={"reservation_no": "R/99999999"},
    )
    assert outcome.status == "error"
    assert outcome.is_error
    assert "no reservation numbered 'R/99999999'" in outcome.content


def test_number_from_another_company_is_not_found(db, facility_room):
    reservation = _make_reservation(db, facility_room)
    outcome = execute_tool(
        db,
        _ctx(uuid.uuid4()),  # a different tenant
        name="get_reservation",
        arguments={"reservation_no": reservation.reservation_no},
    )
    assert outcome.status == "error"
    assert "no reservation numbered" in outcome.content


def test_neither_id_nor_number_is_rejected(db, facility_room):
    outcome = execute_tool(
        db, _ctx(facility_room.company_id), name="get_reservation", arguments={}
    )
    assert outcome.status == "error"
    assert "either reservation_id or reservation_no" in outcome.content
