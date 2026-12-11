from datetime import UTC, datetime, timedelta


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _create_event(client, headers, **overrides) -> dict:
    start = overrides.pop("start_at", datetime(2028, 3, 1, 9, 0, tzinfo=UTC))
    end = overrides.pop("end_at", start + timedelta(hours=1))
    payload = {
        "title": "Test Event",
        "start_at": _iso(start),
        "end_at": _iso(end),
        **overrides,
    }
    response = client.post("/calendar/", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_can_create_and_get_event(client, admin_auth_headers):
    event = _create_event(client, admin_auth_headers, title="  Planning Sync  ")
    assert event["title"] == "Planning Sync"  # whitespace stripped
    assert event["is_cancelled"] is False
    assert len(event["attendees"]) == 1
    assert event["attendees"][0]["is_organizer"] is True
    assert event["attendees"][0]["status"] == "accepted"

    response = client.get(f"/calendar/{event['id']}", headers=admin_auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["id"] == event["id"]


def test_list_events_by_date_range(client, admin_auth_headers):
    start = datetime(2028, 4, 1, 9, 0, tzinfo=UTC)
    _create_event(client, admin_auth_headers, start_at=start)

    in_range = client.get(
        "/calendar/",
        params={
            "start": _iso(start - timedelta(days=1)),
            "end": _iso(start + timedelta(days=1)),
        },
        headers=admin_auth_headers,
    )
    assert in_range.status_code == 200, in_range.text
    assert any(e["title"] == "Test Event" for e in in_range.json())

    out_of_range = client.get(
        "/calendar/",
        params={
            "start": _iso(start + timedelta(days=10)),
            "end": _iso(start + timedelta(days=11)),
        },
        headers=admin_auth_headers,
    )
    assert out_of_range.status_code == 200, out_of_range.text
    assert not any(e["title"] == "Test Event" for e in out_of_range.json())


def test_overlapping_event_is_hard_blocked_then_allowed_with_override(
    client, admin_auth_headers
):
    start = datetime(2028, 5, 1, 9, 0, tzinfo=UTC)
    _create_event(client, admin_auth_headers, start_at=start)

    conflict_start = start + timedelta(minutes=30)
    blocked = client.post(
        "/calendar/",
        json={
            "title": "Conflicting",
            "start_at": _iso(conflict_start),
            "end_at": _iso(conflict_start + timedelta(hours=1)),
        },
        headers=admin_auth_headers,
    )
    assert blocked.status_code == 409, blocked.text
    body = blocked.json()
    assert body["code"] == "calendar_conflict"
    assert "details" in body
    assert len(body["details"]["conflicts"]) == 1

    overridden = client.post(
        "/calendar/",
        json={
            "title": "Conflicting",
            "start_at": _iso(conflict_start),
            "end_at": _iso(conflict_start + timedelta(hours=1)),
            "allow_overtime": True,
        },
        headers=admin_auth_headers,
    )
    assert overridden.status_code == 201, overridden.text


def test_respond_to_invite(client, admin_auth_headers):
    event = _create_event(client, admin_auth_headers)
    response = client.post(
        f"/calendar/{event['id']}/respond",
        params={"status": "tentative"},
        headers=admin_auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["attendees"][0]["status"] == "tentative"


def test_delete_event_soft_cancels(client, admin_auth_headers):
    event = _create_event(client, admin_auth_headers)
    response = client.delete(f"/calendar/{event['id']}", headers=admin_auth_headers)
    assert response.status_code == 204, response.text

    # Cancelled events drop out of range-scoped listing.
    start = datetime.fromisoformat(event["start_at"])
    listing = client.get(
        "/calendar/",
        params={
            "start": _iso(start - timedelta(hours=1)),
            "end": _iso(start + timedelta(hours=2)),
        },
        headers=admin_auth_headers,
    )
    assert listing.status_code == 200, listing.text
    assert not any(e["id"] == event["id"] for e in listing.json())


def test_recurring_event_materializes_occurrences_and_this_and_following_edit(
    client, admin_auth_headers, db
):
    from api.v1.calendar.models import CalendarEvent

    start = datetime(2028, 6, 5, 10, 0, tzinfo=UTC)  # a Monday
    event = _create_event(
        client,
        admin_auth_headers,
        title="Weekly Standup",
        start_at=start,
        end_at=start + timedelta(minutes=30),
        recurrence={"freq": "weekly", "interval": 1, "count": 4},
    )

    siblings = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.recurrence_id == event["recurrence_id"])
        .order_by(CalendarEvent.recurrence_seq.asc())
        .all()
    )
    assert len(siblings) == 4

    third = siblings[2]
    response = client.put(
        f"/calendar/{third.id}",
        json={
            "title": "Weekly Standup (renamed)",
            "recurrence_update": "this_and_following",
        },
        headers=admin_auth_headers,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    refreshed = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.recurrence_id == event["recurrence_id"])
        .order_by(CalendarEvent.recurrence_seq.asc())
        .all()
    )
    titles = [e.title for e in refreshed]
    assert titles == [
        "Weekly Standup",
        "Weekly Standup",
        "Weekly Standup (renamed)",
        "Weekly Standup (renamed)",
    ]


def test_recurring_event_delete_this_event_only_cancels_single_occurrence(
    client, admin_auth_headers, db
):
    from api.v1.calendar.models import CalendarEvent

    start = datetime(2028, 7, 3, 10, 0, tzinfo=UTC)
    event = _create_event(
        client,
        admin_auth_headers,
        title="Weekly Review",
        start_at=start,
        end_at=start + timedelta(minutes=30),
        recurrence={"freq": "weekly", "interval": 1, "count": 3},
    )
    siblings = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.recurrence_id == event["recurrence_id"])
        .order_by(CalendarEvent.recurrence_seq.asc())
        .all()
    )
    assert len(siblings) == 3

    response = client.delete(
        f"/calendar/{siblings[0].id}",
        params={"recurrence_update": "this_event"},
        headers=admin_auth_headers,
    )
    assert response.status_code == 204, response.text

    db.expire_all()
    refreshed = (
        db.query(CalendarEvent)
        .filter(CalendarEvent.recurrence_id == event["recurrence_id"])
        .order_by(CalendarEvent.recurrence_seq.asc())
        .all()
    )
    assert [e.is_cancelled for e in refreshed] == [True, False, False]


def test_user_without_company_cannot_access_calendar(client, auth_headers):
    response = client.get(
        "/calendar/",
        params={
            "start": _iso(datetime(2028, 1, 1, tzinfo=UTC)),
            "end": _iso(datetime(2028, 1, 2, tzinfo=UTC)),
        },
        headers=auth_headers,
    )
    assert response.status_code == 403, response.text


# ── QA common bugs (CAL-BUG-07, CB-01/10/15/18/23) ──────────────────────────


def _post_event(client, headers, **overrides):
    start = datetime(2028, 9, 4, 9, 0, tzinfo=UTC)
    payload = {
        "title": "QA Event",
        "start_at": _iso(start),
        "end_at": _iso(start + timedelta(hours=1)),
        **overrides,
    }
    return client.post("/calendar/", json=payload, headers=headers)


def test_title_too_long_is_a_plain_field_message(client, admin_auth_headers):
    response = _post_event(client, admin_auth_headers, title="x" * 256)
    assert response.status_code == 422, response.text
    fields = response.json()["details"]["fields"]
    assert fields["title"] == "Title must be 255 characters or fewer."


def test_location_and_description_max_length(client, admin_auth_headers):
    response = _post_event(
        client, admin_auth_headers, location="x" * 256, description="y" * 5001
    )
    assert response.status_code == 422, response.text
    fields = response.json()["details"]["fields"]
    assert fields["location"] == "Location must be 255 characters or fewer."
    assert fields["description"] == "Description must be 5000 characters or fewer."


def test_whitespace_only_title_is_required(client, admin_auth_headers):
    response = _post_event(client, admin_auth_headers, title="   ")
    assert response.status_code == 422, response.text
    assert response.json()["details"]["fields"]["title"] == "Title is required."


def test_whitespace_only_location_is_stored_as_empty(client, admin_auth_headers):
    response = _post_event(client, admin_auth_headers, location="   ")
    assert response.status_code == 201, response.text
    assert response.json()["location"] is None


def test_end_before_start_on_create_is_a_field_message(client, admin_auth_headers):
    start = datetime(2028, 9, 5, 9, 0, tzinfo=UTC)
    response = _post_event(
        client,
        admin_auth_headers,
        start_at=_iso(start),
        end_at=_iso(start - timedelta(hours=1)),
    )
    assert response.status_code == 422, response.text
    fields = response.json()["details"]["fields"]
    assert fields["end_at"] == "End time must be after start time."


def test_end_before_start_on_edit_compares_stored_values(client, admin_auth_headers):
    start = datetime(2028, 9, 6, 9, 0, tzinfo=UTC)
    event = _create_event(client, admin_auth_headers, start_at=start)

    # Only the end moves — the schema alone can't see the stored start.
    response = client.put(
        f"/calendar/{event['id']}",
        json={"end_at": _iso(start - timedelta(minutes=30))},
        headers=admin_auth_headers,
    )
    assert response.status_code == 422, response.text
    assert (
        response.json()["details"]["fields"]["end_at"]
        == "End time must be after start time."
    )

    # Both in the payload, end == start.
    response = client.put(
        f"/calendar/{event['id']}",
        json={"start_at": _iso(start), "end_at": _iso(start)},
        headers=admin_auth_headers,
    )
    assert response.status_code == 422, response.text
    assert "end_at" in response.json()["details"]["fields"]


def test_edit_with_blank_title_is_refused(client, admin_auth_headers):
    event = _create_event(client, admin_auth_headers)
    response = client.put(
        f"/calendar/{event['id']}", json={"title": "  "}, headers=admin_auth_headers
    )
    assert response.status_code == 422, response.text
    assert response.json()["details"]["fields"]["title"] == "Title is required."


def test_search_matches_title_and_treats_percent_literally(client, admin_auth_headers):
    start = datetime(2028, 10, 2, 9, 0, tzinfo=UTC)
    _create_event(
        client, admin_auth_headers, start_at=start, title="Budget 100% review"
    )
    _create_event(
        client,
        admin_auth_headers,
        start_at=start + timedelta(hours=2),
        title="Plain sync",
        location="Room_B",
    )
    params = {
        "start": _iso(start - timedelta(days=1)),
        "end": _iso(start + timedelta(days=1)),
    }

    def titles(q):
        response = client.get(
            "/calendar/", params={**params, "q": q}, headers=admin_auth_headers
        )
        assert response.status_code == 200, response.text
        return {e["title"] for e in response.json()}

    assert titles("%") == {"Budget 100% review"}
    assert titles("budget") == {"Budget 100% review"}
    # "_" is a literal underscore, not a one-character wildcard.
    assert titles("m_b") == {"Plain sync"}
    assert titles("room b") == set()
    assert {"Budget 100% review", "Plain sync"} <= titles("")


def test_cancelled_event_reads_as_not_found(client, admin_auth_headers):
    event = _create_event(
        client, admin_auth_headers, start_at=datetime(2028, 11, 1, 9, 0, tzinfo=UTC)
    )
    assert (
        client.delete(
            f"/calendar/{event['id']}", headers=admin_auth_headers
        ).status_code
        == 204
    )
    assert (
        client.get(f"/calendar/{event['id']}", headers=admin_auth_headers).status_code
        == 404
    )
    assert (
        client.put(
            f"/calendar/{event['id']}",
            json={"title": "Ghost"},
            headers=admin_auth_headers,
        ).status_code
        == 404
    )


def test_recurrence_count_and_until_is_a_plain_message(client, admin_auth_headers):
    response = _post_event(
        client,
        admin_auth_headers,
        recurrence={
            "freq": "daily",
            "count": 3,
            "until": _iso(datetime(2028, 12, 1, tzinfo=UTC)),
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["details"]["fields"]["recurrence.until"] == (
        "Set either a number of occurrences or an end date, not both."
    )


def test_report_to_before_from_is_refused(client, admin_auth_headers):
    response = client.get(
        "/calendar/reports/events",
        params={"date_from": "2028-03-10", "date_to": "2028-03-01"},
        headers=admin_auth_headers,
    )
    assert response.status_code == 422, response.text
    assert response.json()["details"]["fields"]["date_to"] == (
        "To must be on or after From."
    )


def _company_user(db, seeded_company):
    import uuid

    from tests.helpers.users import create_verified_user

    user = create_verified_user(
        db,
        email=f"cal_people_{uuid.uuid4().hex[:8]}@example.com",
        company_id=seeded_company.id,
    )
    return user.id


def test_people_filter_shows_only_their_calendars(
    client, db, admin_auth_headers, seeded_company
):
    """The sidebar's "People" filter: only events the picked people organize
    or are invited to, whatever the "Show" scope says."""
    bob = _company_user(db, seeded_company)
    cara = _company_user(db, seeded_company)
    start = datetime(2028, 6, 1, 9, 0, tzinfo=UTC)
    with_bob = _create_event(
        client,
        admin_auth_headers,
        title="With Bob",
        start_at=start,
        attendee_user_ids=[str(bob)],
    )
    _create_event(
        client,
        admin_auth_headers,
        title="Admin alone",
        start_at=start + timedelta(hours=2),
    )
    window = {
        "start": _iso(start - timedelta(hours=1)),
        "end": _iso(start + timedelta(hours=5)),
    }

    def titles(**params):
        resp = client.get(
            "/calendar/", params={**window, **params}, headers=admin_auth_headers
        )
        assert resp.status_code == 200, resp.text
        return {e["title"] for e in resp.json()}

    assert titles(user_ids=[str(bob)]) == {"With Bob"}
    assert titles(user_ids=[str(bob)], include_all="true") == {"With Bob"}
    assert titles(user_ids=[str(cara)]) == set()
    assert titles(user_ids=[str(bob), str(cara)]) == {"With Bob"}
    # Without people, the scope applies as before.
    assert {"With Bob", "Admin alone"} <= titles()
    assert with_bob["id"]


def test_people_filter_is_capped(client, admin_auth_headers):
    import uuid

    start = datetime(2028, 6, 2, 9, 0, tzinfo=UTC)
    resp = client.get(
        "/calendar/",
        params={
            "start": _iso(start),
            "end": _iso(start + timedelta(days=1)),
            "user_ids": [str(uuid.uuid4()) for _ in range(21)],
        },
        headers=admin_auth_headers,
    )
    assert resp.status_code == 422
