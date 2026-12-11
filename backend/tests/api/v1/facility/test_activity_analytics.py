"""Reservation Activity Analytics — Sprint 10 (ERP-532)."""

from datetime import UTC, date, datetime, timedelta

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_room,
    _make_task_type,
    _task_type_name,
)


def _make_task(db, company, reservation, task_type, room, *, start, minutes=60):
    """One activity: a FacilityTask occurrence with an explicit duration."""
    from api.v1.facility.models import FacilityTask

    task = FacilityTask(
        company_id=company.id,
        reservation_id=reservation.id,
        task_type_id=task_type.id,
        room_id=room.id,
        scheduled_start=start,
        scheduled_end=start + timedelta(minutes=minutes),
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _seed(db, company, *, checkin, study_number, study_type=None, partner=None):
    partner = partner or _make_partner(db, company)
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=checkin,
        checkout_date=checkin + timedelta(days=2),
        study_number=study_number,
        study_type=study_type,
    )
    return reservation, partner


def _rows_by_label(body):
    return {row["group_label"]: row for row in body["rows"]}


def test_group_by_study_sums_hours_and_counts(
    client, db, fresh_company, other_tenant_headers
):
    # fresh_company: analytics aggregates every reservation in the tenant, and
    # the shared seeded_company accumulates rows from every other test module.
    from api.v1.facility.models import StudyType

    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)

    res_a, _ = _seed(
        db,
        fresh_company,
        checkin=date(2026, 3, 2),
        study_number="STU-A",
        study_type=StudyType.in_life,
    )
    res_b, _ = _seed(
        db,
        fresh_company,
        checkin=date(2026, 3, 3),
        study_number="STU-B",
        study_type=StudyType.histo,
    )

    _make_task(
        db,
        fresh_company,
        res_a,
        task_type,
        room,
        start=datetime(2026, 3, 2, 9, tzinfo=UTC),
        minutes=90,
    )
    _make_task(
        db,
        fresh_company,
        res_a,
        task_type,
        room,
        start=datetime(2026, 3, 2, 13, tzinfo=UTC),
        minutes=30,
    )
    _make_task(
        db,
        fresh_company,
        res_b,
        task_type,
        room,
        start=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=60,
    )

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={
            "date_from": "2026-03-01",
            "date_to": "2026-03-31",
            "group_by": "study",
        },
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["group_by"] == "study"
    rows = _rows_by_label(body)
    assert rows["STU-A"]["activity_count"] == 2
    assert float(rows["STU-A"]["duration_hours"]) == 2.0
    assert rows["STU-B"]["activity_count"] == 1
    assert float(rows["STU-B"]["duration_hours"]) == 1.0
    assert body["total_activity_count"] == 3
    assert float(body["total_duration_hours"]) == 3.0


def test_group_by_sponsor_study_type_week_and_month(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import StudyType

    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    sponsor = _make_partner(db, fresh_company, name="Acme Analytics Labs")

    # Same sponsor, two studies, in two different weeks of the same month.
    res_a, _ = _seed(
        db,
        fresh_company,
        checkin=date(2026, 4, 6),
        study_number="STU-W1",
        study_type=StudyType.in_life,
        partner=sponsor,
    )
    res_b, _ = _seed(
        db,
        fresh_company,
        checkin=date(2026, 4, 14),
        study_number="STU-W2",
        study_type=StudyType.in_life,
        partner=sponsor,
    )
    for reservation, day in ((res_a, 6), (res_b, 14)):
        _make_task(
            db,
            fresh_company,
            reservation,
            task_type,
            room,
            start=datetime(2026, 4, day, 8, tzinfo=UTC),
            minutes=120,
        )

    params = {"date_from": "2026-04-01", "date_to": "2026-04-30"}

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={**params, "group_by": "sponsor"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = _rows_by_label(resp.json())
    assert rows["Acme Analytics Labs"]["activity_count"] == 2
    assert float(rows["Acme Analytics Labs"]["duration_hours"]) == 4.0

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={**params, "group_by": "study_type"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = _rows_by_label(resp.json())
    assert rows["In Life"]["activity_count"] == 2

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={**params, "group_by": "week"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Two check-ins eight days apart land in two distinct ISO weeks.
    assert len(body["rows"]) == 2
    assert body["rows"][0]["group_key"] == "2026-04-06"  # Monday of that week
    assert body["total_activity_count"] == 2

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={**params, "group_by": "month"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["rows"]) == 1
    assert body["rows"][0]["group_key"] == "2026-04-01"
    assert body["rows"][0]["activity_count"] == 2


def test_date_range_filters_on_checkin_date(
    client, db, fresh_company, other_tenant_headers
):
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)

    inside, _ = _seed(
        db, fresh_company, checkin=date(2026, 5, 10), study_number="STU-IN"
    )
    outside, _ = _seed(
        db, fresh_company, checkin=date(2026, 7, 10), study_number="STU-OUT"
    )
    for reservation, month in ((inside, 5), (outside, 7)):
        _make_task(
            db,
            fresh_company,
            reservation,
            task_type,
            room,
            start=datetime(2026, month, 10, 9, tzinfo=UTC),
        )

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={
            "date_from": "2026-05-01",
            "date_to": "2026-05-31",
            "group_by": "study",
        },
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    labels = {row["group_label"] for row in resp.json()["rows"]}
    assert labels == {"STU-IN"}


def test_reservation_without_study_number_falls_into_unspecified_bucket(
    client, db, fresh_company, other_tenant_headers
):
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    reservation, _ = _seed(
        db, fresh_company, checkin=date(2026, 8, 3), study_number=None
    )
    _make_task(
        db,
        fresh_company,
        reservation,
        task_type,
        room,
        start=datetime(2026, 8, 3, 9, tzinfo=UTC),
    )

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={
            "date_from": "2026-08-01",
            "date_to": "2026-08-31",
            "group_by": "study",
        },
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["group_key"] is None
    assert rows[0]["group_label"] == "Unspecified"


def test_analytics_is_company_scoped(
    client,
    db,
    fresh_company,
    seeded_company,
    other_tenant_headers,
    facility_user_headers,
):
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    reservation, _ = _seed(
        db, fresh_company, checkin=date(2026, 9, 7), study_number="STU-TENANT-A"
    )
    _make_task(
        db,
        fresh_company,
        reservation,
        task_type,
        room,
        start=datetime(2026, 9, 7, 9, tzinfo=UTC),
    )

    params = {"date_from": "2026-09-01", "date_to": "2026-09-30", "group_by": "study"}

    resp = client.get(
        "/facility/reports/activity-analytics",
        params=params,
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    assert {r["group_label"] for r in resp.json()["rows"]} == {"STU-TENANT-A"}

    # The other tenant's reader sees none of it.
    resp = client.get(
        "/facility/reports/activity-analytics",
        params=params,
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "STU-TENANT-A" not in {r["group_label"] for r in resp.json()["rows"]}


def test_invalid_group_by_is_422(client, facility_user_headers):
    resp = client.get(
        "/facility/reports/activity-analytics",
        params={
            "date_from": "2026-01-01",
            "date_to": "2026-01-31",
            "group_by": "floor",
        },
        headers=facility_user_headers,
    )
    assert resp.status_code == 422, resp.text


def test_group_by_room_sums_hours_and_counts_per_room(
    client, db, fresh_company, other_tenant_headers
):
    room_a = _make_room(db, fresh_company, name="Vivarium A")
    room_b = _make_room(db, fresh_company, name="Vivarium B")
    task_type = _make_task_type(db, fresh_company)

    res_a, _ = _seed(db, fresh_company, checkin=date(2026, 6, 1), study_number="STU-A")
    res_b, _ = _seed(db, fresh_company, checkin=date(2026, 6, 2), study_number="STU-B")

    # Two occurrences in Vivarium A (different reservations), one in Vivarium B.
    _make_task(
        db,
        fresh_company,
        res_a,
        task_type,
        room_a,
        start=datetime(2026, 6, 1, 8, tzinfo=UTC),
        minutes=60,
    )
    _make_task(
        db,
        fresh_company,
        res_b,
        task_type,
        room_a,
        start=datetime(2026, 6, 2, 8, tzinfo=UTC),
        minutes=90,
    )
    _make_task(
        db,
        fresh_company,
        res_b,
        task_type,
        room_b,
        start=datetime(2026, 6, 2, 10, tzinfo=UTC),
        minutes=30,
    )

    resp = client.get(
        "/facility/reports/activity-analytics",
        params={"date_from": "2026-06-01", "date_to": "2026-06-30", "group_by": "room"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = _rows_by_label(body)
    assert rows["Vivarium A"]["activity_count"] == 2
    assert float(rows["Vivarium A"]["duration_hours"]) == 2.5
    assert rows["Vivarium B"]["activity_count"] == 1
    assert float(rows["Vivarium B"]["duration_hours"]) == 0.5
    assert body["total_activity_count"] == 3


# ── Detail drill-down (row level beneath the aggregated buckets) ───────────


def _detail(client, headers, **params):
    resp = client.get(
        "/facility/reports/activity-analytics/detail", params=params, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_detail_row_carries_every_field_a_bucket_needs_to_explain_itself(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import StudyType

    room = _make_room(db, fresh_company, name="Vivarium C")
    task_type = _make_task_type(db, fresh_company)
    sponsor = _make_partner(db, fresh_company, name="Beta Sponsor Inc.")
    reservation, _ = _seed(
        db,
        fresh_company,
        checkin=date(2026, 7, 6),
        study_number="STU-DETAIL-1",
        study_type=StudyType.in_life,
        partner=sponsor,
    )
    task = _make_task(
        db,
        fresh_company,
        reservation,
        task_type,
        room,
        start=datetime(2026, 7, 6, 9, tzinfo=UTC),
        minutes=90,
    )

    body = _detail(
        client, other_tenant_headers, date_from="2026-07-01", date_to="2026-07-31"
    )
    assert body["total_activity_count"] == 1
    row = body["rows"][0]
    assert row["id"] == str(task.id)
    assert row["reservation_id"] == str(reservation.id)
    assert row["reservation_no"] == reservation.reservation_no
    assert row["study_number"] == "STU-DETAIL-1"
    assert row["sponsor_id"] == str(sponsor.id)
    assert row["sponsor_name"] == "Beta Sponsor Inc."
    assert row["study_type"] == "in_life"
    assert row["room_id"] == str(room.id)
    assert row["room_name"] == "Vivarium C"
    assert row["reservation_checkin"] == "2026-07-06"
    assert row["activity_name"] == _task_type_name(db, task_type)
    assert row["activity_date"] == "2026-07-06"
    assert row["day_of_week"] == "Monday"
    assert float(row["duration_hours"]) == 1.5


def test_detail_row_count_matches_the_aggregates_activity_count(
    client, db, fresh_company, other_tenant_headers
):
    """The whole point of scoping detail rows identically to the aggregate:
    a bucket's activity_count and the number of rows under it never diverge."""
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    res_a, _ = _seed(db, fresh_company, checkin=date(2026, 10, 1), study_number="STU-X")
    res_b, _ = _seed(db, fresh_company, checkin=date(2026, 10, 2), study_number="STU-X")
    for reservation, day in ((res_a, 1), (res_b, 2)):
        _make_task(
            db,
            fresh_company,
            reservation,
            task_type,
            room,
            start=datetime(2026, 10, day, 9, tzinfo=UTC),
        )

    params = {"date_from": "2026-10-01", "date_to": "2026-10-31"}

    analytics = client.get(
        "/facility/reports/activity-analytics",
        params={**params, "group_by": "study"},
        headers=other_tenant_headers,
    )
    assert analytics.status_code == 200, analytics.text
    bucket = _rows_by_label(analytics.json())["STU-X"]

    detail = _detail(client, other_tenant_headers, **params)
    assert detail["total_activity_count"] == bucket["activity_count"] == 2


def test_detail_date_range_filters_on_reservation_checkin_date(
    client, db, fresh_company, other_tenant_headers
):
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    inside, _ = _seed(
        db, fresh_company, checkin=date(2026, 11, 10), study_number="STU-IN"
    )
    outside, _ = _seed(
        db, fresh_company, checkin=date(2026, 12, 10), study_number="STU-OUT"
    )
    for reservation, month in ((inside, 11), (outside, 12)):
        _make_task(
            db,
            fresh_company,
            reservation,
            task_type,
            room,
            start=datetime(2026, month, 10, 9, tzinfo=UTC),
        )

    body = _detail(
        client, other_tenant_headers, date_from="2026-11-01", date_to="2026-11-30"
    )
    assert [row["study_number"] for row in body["rows"]] == ["STU-IN"]


def test_detail_is_company_scoped(
    client,
    db,
    fresh_company,
    seeded_company,
    other_tenant_headers,
    facility_user_headers,
):
    room = _make_room(db, fresh_company)
    task_type = _make_task_type(db, fresh_company)
    reservation, _ = _seed(
        db, fresh_company, checkin=date(2026, 9, 7), study_number="STU-TENANT-DETAIL"
    )
    _make_task(
        db,
        fresh_company,
        reservation,
        task_type,
        room,
        start=datetime(2026, 9, 7, 9, tzinfo=UTC),
    )

    params = {"date_from": "2026-09-01", "date_to": "2026-09-30"}

    body = _detail(client, other_tenant_headers, **params)
    assert {row["study_number"] for row in body["rows"]} == {"STU-TENANT-DETAIL"}

    body = _detail(client, facility_user_headers, **params)
    assert "STU-TENANT-DETAIL" not in {row["study_number"] for row in body["rows"]}
