"""restart_number: a sequence's counter can restart daily, monthly, yearly,
or never — the plain running counter every sequence had before this existed.

Generalises what used to be a single hardcoded yearly-only `use_date_range`
boolean. These tests pin the period-rollover behaviour the old field never
had a test of at all (confirmed before writing these: zero backend tests
touched `use_date_range`, date ranges, or restart behaviour).
"""

from __future__ import annotations

import uuid
from datetime import date

from api.v1.sequences import services
from api.v1.sequences.models import SequenceRestartPeriod
from api.v1.sequences.schemas import SequenceCreate, SequenceUpdate
from api.v1.sequences.services import _period_bounds

# ── Pure: _period_bounds ──────────────────────────────────────────────────


def test_period_bounds_daily_is_a_single_day():
    assert _period_bounds(SequenceRestartPeriod.daily, date(2026, 5, 4)) == (
        date(2026, 5, 4),
        date(2026, 5, 4),
    )


def test_period_bounds_monthly_spans_the_whole_month():
    assert _period_bounds(SequenceRestartPeriod.monthly, date(2026, 5, 4)) == (
        date(2026, 5, 1),
        date(2026, 5, 31),
    )


def test_period_bounds_monthly_handles_leap_february():
    assert _period_bounds(SequenceRestartPeriod.monthly, date(2024, 2, 10)) == (
        date(2024, 2, 1),
        date(2024, 2, 29),
    )


def test_period_bounds_monthly_handles_non_leap_february():
    assert _period_bounds(SequenceRestartPeriod.monthly, date(2026, 2, 10)) == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )


def test_period_bounds_yearly_spans_the_whole_calendar_year():
    assert _period_bounds(SequenceRestartPeriod.yearly, date(2026, 5, 4)) == (
        date(2026, 1, 1),
        date(2026, 12, 31),
    )


# ── Service: drawing across periods ───────────────────────────────────────


def _make_sequence(db, company_id, *, restart_number):
    data = SequenceCreate(
        name=f"Probe {uuid.uuid4().hex[:8]}",
        code=None,
        implementation="no_gap",
        prefix="P-",
        suffix="",
        number_next=1,
        padding=4,
        company_id=company_id,
        restart_number=restart_number,
    )
    sequence = services.create_sequence(db, data)
    db.commit()
    db.refresh(sequence)
    return sequence


def _draw(db, sequence, company_id, draw_date):
    result = services.next_by_id(
        db, sequence.id, company_id=company_id, draw_date=draw_date
    )
    db.commit()
    return result


def test_false_never_restarts(db, seeded_company):
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.false
    )

    first = _draw(db, sequence, seeded_company.id, date(2026, 1, 1))
    second = _draw(db, sequence, seeded_company.id, date(2027, 6, 15))

    assert first.number == 1
    assert second.number == 2


def test_daily_restarts_each_day(db, seeded_company):
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.daily
    )

    day1_first = _draw(db, sequence, seeded_company.id, date(2026, 5, 4))
    day1_second = _draw(db, sequence, seeded_company.id, date(2026, 5, 4))
    day2_first = _draw(db, sequence, seeded_company.id, date(2026, 5, 5))

    assert (day1_first.number, day1_second.number) == (1, 2)
    assert day2_first.number == 1


def test_monthly_restarts_each_month_not_each_day(db, seeded_company):
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.monthly
    )

    may_4 = _draw(db, sequence, seeded_company.id, date(2026, 5, 4))
    may_20 = _draw(db, sequence, seeded_company.id, date(2026, 5, 20))
    june_1 = _draw(db, sequence, seeded_company.id, date(2026, 6, 1))

    assert (may_4.number, may_20.number) == (1, 2)
    assert june_1.number == 1


def test_yearly_restarts_each_year_not_each_month(db, seeded_company):
    """Preserves the exact behaviour the old use_date_range=true had."""
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.yearly
    )

    jan = _draw(db, sequence, seeded_company.id, date(2026, 1, 1))
    dec = _draw(db, sequence, seeded_company.id, date(2026, 12, 31))
    next_jan = _draw(db, sequence, seeded_company.id, date(2027, 1, 1))

    assert (jan.number, dec.number) == (1, 2)
    assert next_jan.number == 1


def _switch_restart(db, sequence, company_id, restart_number):
    services.update_sequence(
        db,
        sequence.id,
        SequenceUpdate(restart_number=restart_number),
        company_id=company_id,
    )
    db.commit()


def test_switching_yearly_to_daily_restarts_each_day_from_then_on(db, seeded_company):
    """The Substance Tracker bug: its sequences were yearly, an administrator
    put the date in the format and set them to daily, and the counter still
    ran on (R261204-15, R261205-16, ...) because the [Jan 1, Dec 31] row kept
    matching every date."""
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.yearly
    )
    _draw(db, sequence, seeded_company.id, date(2026, 12, 4))
    _draw(db, sequence, seeded_company.id, date(2026, 12, 4))

    _switch_restart(db, sequence, seeded_company.id, SequenceRestartPeriod.daily)

    dec_5 = [
        _draw(db, sequence, seeded_company.id, date(2026, 12, 5)) for _ in range(2)
    ]
    dec_6 = _draw(db, sequence, seeded_company.id, date(2026, 12, 6))

    assert [d.number for d in dec_5] == [1, 2]
    assert dec_6.number == 1


def test_switching_daily_to_yearly_runs_one_counter_from_then_on(db, seeded_company):
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.daily
    )
    _draw(db, sequence, seeded_company.id, date(2026, 12, 4))

    _switch_restart(db, sequence, seeded_company.id, SequenceRestartPeriod.yearly)

    dec_5 = _draw(db, sequence, seeded_company.id, date(2026, 12, 5))
    dec_6 = _draw(db, sequence, seeded_company.id, date(2026, 12, 6))

    assert (dec_5.number, dec_6.number) == (1, 2)


def test_each_period_gets_a_date_range_row_sized_to_it(db, seeded_company):
    """Confirms the SequenceDateRange this creates is actually period-sized,
    not still hardcoded to a full calendar year."""
    sequence = _make_sequence(
        db, seeded_company.id, restart_number=SequenceRestartPeriod.monthly
    )
    _draw(db, sequence, seeded_company.id, date(2026, 5, 4))

    db.refresh(sequence)
    [range_] = sequence.date_ranges
    assert (range_.date_from, range_.date_to) == (date(2026, 5, 1), date(2026, 5, 31))


# ── API: create / read / update surface ────────────────────────────────────


def test_create_and_update_restart_number_via_the_api(client, admin_auth_headers):
    created = client.post(
        "/sequences/",
        headers=admin_auth_headers,
        json={
            "name": f"Daily Probe {uuid.uuid4().hex[:8]}",
            "implementation": "no_gap",
            "prefix": "DP-",
            "padding": 3,
            "restart_number": "daily",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["restart_number"] == "daily"
    assert "use_date_range" not in created.json()

    updated = client.patch(
        f"/sequences/{created.json()['id']}",
        headers=admin_auth_headers,
        json={"restart_number": "monthly"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["restart_number"] == "monthly"


def test_restart_number_defaults_to_false_when_omitted(client, admin_auth_headers):
    created = client.post(
        "/sequences/",
        headers=admin_auth_headers,
        json={
            "name": f"Plain Probe {uuid.uuid4().hex[:8]}",
            "implementation": "no_gap",
            "prefix": "PP-",
            "padding": 3,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["restart_number"] == "false"
