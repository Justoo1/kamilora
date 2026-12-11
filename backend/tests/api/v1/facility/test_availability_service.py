"""Room availability & capacity query service (ERP-504)."""

from datetime import date

import pytest
from fastapi import HTTPException

from api.v1.facility.models import ReservationState
from api.v1.facility.services import check_room_capacity, get_room_availability

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def test_no_overlap_returns_empty(db, seeded_company):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 1, 1),
        checkout_date=date(2026, 1, 5),
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 1, 1),
        check_out=date(2026, 1, 5),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 2, 1),
        date_to=date(2026, 2, 5),
    )
    assert result[room.id] == []


def test_exact_overlap_detected(db, seeded_company):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 3, 1),
        checkout_date=date(2026, 3, 5),
    )
    line = _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 3, 1),
        check_out=date(2026, 3, 5),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 3, 1),
        date_to=date(2026, 3, 5),
    )
    assert [conflict.id for conflict in result[room.id]] == [line.id]


def test_partial_overlap_detected(db, seeded_company):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 4, 10),
        checkout_date=date(2026, 4, 20),
    )
    line = _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 4, 10),
        check_out=date(2026, 4, 20),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 4, 15),
        date_to=date(2026, 4, 25),
    )
    assert [conflict.id for conflict in result[room.id]] == [line.id]


def test_adjacent_dates_not_conflicting(db, seeded_company):
    """Half-open interval logic: a line ending exactly where the query window
    starts is NOT a conflict."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 5, 1),
        checkout_date=date(2026, 5, 10),
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 5, 1),
        check_out=date(2026, 5, 10),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 5, 10),
        date_to=date(2026, 5, 15),
    )
    assert result[room.id] == []


def test_cancelled_reservation_excluded(db, seeded_company):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 5),
        state=ReservationState.cancel,
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 6, 1),
        check_out=date(2026, 6, 5),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 5),
    )
    assert result[room.id] == []


def test_exclude_reservation_id_excludes_self(db, seeded_company):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 7, 1),
        checkout_date=date(2026, 7, 5),
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=date(2026, 7, 1),
        check_out=date(2026, 7, 5),
    )

    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[room.id],
        date_from=date(2026, 7, 1),
        date_to=date(2026, 7, 5),
        exclude_reservation_id=reservation.id,
    )
    assert result[room.id] == []


def test_empty_room_ids_returns_empty_dict(db, seeded_company):
    result = get_room_availability(
        db,
        company_id=seeded_company.id,
        room_ids=[],
        date_from=date(2026, 1, 1),
        date_to=date(2026, 1, 5),
    )
    assert result == {}


def test_check_room_capacity_true_when_sufficient(db, seeded_company):
    room = _make_room(db, seeded_company, capacity=10)
    assert check_room_capacity(
        db, company_id=seeded_company.id, room_id=room.id, requested_test_systems=5
    )


def test_check_room_capacity_false_when_insufficient(db, seeded_company):
    room = _make_room(db, seeded_company, capacity=3)
    assert not check_room_capacity(
        db, company_id=seeded_company.id, room_id=room.id, requested_test_systems=5
    )


def test_check_room_capacity_cross_tenant_scoped(db, seeded_company, fresh_company):
    room = _make_room(db, seeded_company, capacity=10)
    with pytest.raises(HTTPException) as exc_info:
        check_room_capacity(
            db,
            company_id=fresh_company.id,
            room_id=room.id,
            requested_test_systems=1,
        )
    assert exc_info.value.status_code == 404
