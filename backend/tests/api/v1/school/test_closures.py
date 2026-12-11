"""School closures: the config list (search, filters, sort, pages, bulk
delete), its rules (dates in order on create and on a PATCH, no overlap,
a name that isn't blank), who may change it, and what a closure does to the
timetable, its calendar and the dashboard. "Today" is Thursday 15 Jan 2026,
in Term 2 (5 Jan – 1 Apr 2026)."""

import uuid

from .conftest import S, make_user, post
from .test_timetable import MON, P1, put_grid, row, tt  # noqa: F401


def _closure(client, headers, name, start, end, status=201, **extra):
    return post(
        client,
        headers,
        "/closures",
        {"name": name, "start_date": start, "end_date": end, **extra},
        status=status,
    )


def _fields(r):
    return r.json()["details"]["fields"]


def _list(client, headers, **params):
    r = client.get(f"{S}/closures", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ── Who may ───────────────────────────────────────────────────────────────────


def test_only_configure_changes_closures_and_a_viewer_reads(
    client, manager, registrar, viewer, outsider
):
    _closure(
        client, registrar["headers"], "Easter", "2026-04-03", "2026-04-10", status=403
    )
    made = _closure(client, manager["headers"], "Easter", "2026-04-03", "2026-04-10")
    assert made["days"] == 8 and made["state"] == "upcoming"
    r = client.get(f"{S}/closures/{made['id']}", headers=viewer["headers"])
    assert r.status_code == 200 and r.json()["name"] == "Easter"
    assert (
        client.patch(
            f"{S}/closures/{made['id']}",
            headers=viewer["headers"],
            json={"name": "Easter break"},
        ).status_code
        == 403
    )
    assert client.get(f"{S}/closures", headers=outsider["headers"]).status_code == 403
    assert (
        client.delete(
            f"{S}/closures/{made['id']}", headers=registrar["headers"]
        ).status_code
        == 403
    )


# ── Rules ─────────────────────────────────────────────────────────────────────


def test_closure_text_is_trimmed_and_a_blank_name_is_required(client, manager):
    h = manager["headers"]
    r = client.post(
        f"{S}/closures",
        headers=h,
        json={"name": "   ", "start_date": "2026-02-02", "end_date": "2026-02-02"},
    )
    assert r.status_code == 422
    assert _fields(r)["name"] == "Name is required."
    r = client.post(
        f"{S}/closures",
        headers=h,
        json={
            "name": "x" * 121,
            "start_date": "2026-02-02",
            "end_date": "2026-02-02",
            "note": "y" * 256,
        },
    )
    assert r.status_code == 422
    assert set(_fields(r)) == {"name", "note"}
    made = _closure(
        client, h, "  Founders'   Day ", "2026-02-02", "2026-02-02", note="   "
    )
    assert made["name"] == "Founders' Day" and made["note"] is None
    assert made["days"] == 1
    r = client.patch(f"{S}/closures/{made['id']}", headers=h, json={"name": "  "})
    assert r.status_code == 422 and _fields(r)["name"] == "Name is required."
    r = client.patch(f"{S}/closures/{made['id']}", headers=h, json={"start_date": None})
    assert (
        r.status_code == 422 and _fields(r)["start_date"] == "Start date is required."
    )


def test_end_date_on_or_after_start_on_create_and_on_a_patch(client, manager):
    h = manager["headers"]
    r = client.post(
        f"{S}/closures",
        headers=h,
        json={"name": "Break", "start_date": "2026-02-10", "end_date": "2026-02-09"},
    )
    assert r.status_code == 422
    assert _fields(r)["end_date"] == "End date must be on or after Start date."
    made = _closure(client, h, "Break", "2026-02-09", "2026-02-13")
    # Only the start sent: compared with the stored end.
    r = client.patch(
        f"{S}/closures/{made['id']}", headers=h, json={"start_date": "2026-02-14"}
    )
    assert r.status_code == 422
    assert _fields(r)["end_date"] == "End date must be on or after Start date."
    r = client.patch(
        f"{S}/closures/{made['id']}", headers=h, json={"end_date": "2026-02-08"}
    )
    assert r.status_code == 422
    assert _fields(r)["end_date"] == "End date must be on or after Start date."
    r = client.patch(
        f"{S}/closures/{made['id']}",
        headers=h,
        json={"start_date": "2026-02-13", "note": "Half term"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["days"] == 1 and r.json()["note"] == "Half term"


def test_closures_may_not_overlap_and_the_message_names_the_other(client, manager):
    h = manager["headers"]
    easter = _closure(client, h, "Easter break", "2026-04-03", "2026-04-10")
    r = client.post(
        f"{S}/closures",
        headers=h,
        json={
            "name": "Sports day",
            "start_date": "2026-04-10",
            "end_date": "2026-04-10",
        },
    )
    assert r.status_code == 409
    assert _fields(r)["start_date"] == (
        "These dates overlap Easter break (3 Apr 2026 – 10 Apr 2026)."
    )
    sports = _closure(client, h, "Sports day", "2026-04-11", "2026-04-11")
    r = client.patch(
        f"{S}/closures/{sports['id']}", headers=h, json={"start_date": "2026-04-09"}
    )
    assert r.status_code == 409
    assert "Easter break" in _fields(r)["start_date"]
    # Moving a closure within its own days is no overlap with itself.
    r = client.patch(
        f"{S}/closures/{easter['id']}", headers=h, json={"end_date": "2026-04-09"}
    )
    assert r.status_code == 200, r.text


def test_a_dependent_app_can_refuse_a_closure(client, manager):
    from api.v1.school.services import closures

    calls = []

    def refuse(db, company_id, start, end):
        calls.append((start.isoformat(), end.isoformat()))
        return "Not on these days." if start.month == 5 else None

    closures.register_closure_check(refuse)
    closures.register_closure_check(refuse)  # once only
    try:
        h = manager["headers"]
        r = client.post(
            f"{S}/closures",
            headers=h,
            json={
                "name": "May Day",
                "start_date": "2026-05-01",
                "end_date": "2026-05-01",
            },
        )
        assert r.status_code == 409
        assert _fields(r)["start_date"] == "Not on these days."
        made = _closure(client, h, "Holiday", "2026-06-01", "2026-06-01")
        assert calls == [("2026-05-01", "2026-05-01"), ("2026-06-01", "2026-06-01")]
        # A rename doesn't change the days: no check.
        r = client.patch(
            f"{S}/closures/{made['id']}", headers=h, json={"name": "Holiday!"}
        )
        assert r.status_code == 200 and len(calls) == 2
        r = client.patch(
            f"{S}/closures/{made['id']}", headers=h, json={"start_date": "2026-05-29"}
        )
        assert r.status_code == 409 and len(calls) == 3
    finally:
        closures._CLOSURE_CHECKS.remove(refuse)


# ── The list ──────────────────────────────────────────────────────────────────


def test_list_searches_filters_sorts_and_pages(client, manager):
    h = manager["headers"]
    _closure(client, h, "Christmas", "2025-12-20", "2026-01-04")
    _closure(client, h, "easter break", "2026-04-03", "2026-04-10", note="Good Friday")
    _closure(client, h, "Founders' Day", "2026-03-06", "2026-03-06", note="100% off")
    _closure(client, h, "Mid-term", "2026-02-12", "2026-02-13")
    current = _closure(client, h, "Strike", "2026-01-14", "2026-01-16")
    assert current["state"] == "current"

    def names(**params):
        return [c["name"] for c in _list(client, h, **params)["items"]]

    # Soonest first by default; "upcoming" keeps the one running today.
    assert names() == [
        "Christmas",
        "Strike",
        "Mid-term",
        "Founders' Day",
        "easter break",
    ]
    assert names(when="upcoming") == [
        "Strike",
        "Mid-term",
        "Founders' Day",
        "easter break",
    ]
    assert names(when="past") == ["Christmas"]
    # A range keeps the closures touching it.
    assert names(date_from="2026-01-01", date_to="2026-02-12") == [
        "Christmas",
        "Strike",
        "Mid-term",
    ]
    # Search reads the name and the note; % is a percent sign.
    assert names(q="good fri") == ["easter break"]
    assert names(q="%") == ["Founders' Day"]
    assert names(q="_") == []
    # Sort by name ignores case; "-" is descending.
    assert names(sort="name") == [
        "Christmas",
        "easter break",
        "Founders' Day",
        "Mid-term",
        "Strike",
    ]
    assert names(sort="-end_date")[0] == "easter break"
    assert names(sort="nonsense")[0] == "Christmas"
    # Pages.
    page = _list(client, h, size=2, page=3)
    assert page["total"] == 5 and page["pages"] == 3
    assert [c["name"] for c in page["items"]] == ["easter break"]


def test_bulk_delete_and_delete(client, manager, registrar):
    h = manager["headers"]
    a = _closure(client, h, "A", "2026-02-02", "2026-02-02")
    b = _closure(client, h, "B", "2026-02-03", "2026-02-03")
    c = _closure(client, h, "C", "2026-02-04", "2026-02-04")
    r = client.post(
        f"{S}/closures/bulk-delete",
        headers=registrar["headers"],
        json={"ids": [a["id"]]},
    )
    assert r.status_code == 403
    r = client.post(
        f"{S}/closures/bulk-delete",
        headers=h,
        json={"ids": [a["id"], b["id"], str(uuid.uuid4())]},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": 2, "failed": []}
    r = client.delete(f"{S}/closures/{c['id']}", headers=h)
    assert r.status_code == 204
    assert client.get(f"{S}/closures/{c['id']}", headers=h).status_code == 404
    assert _list(client, h)["total"] == 0


# ── Timetable, calendar and dashboard ─────────────────────────────────────────


def _publishable(client, db, school, manager, tt):  # noqa: F811
    """Efua (a user) teaches Primary 3A English on Mondays, Period 1, Term 2."""
    efua = make_user(db, school, None)
    emp = tt["emps"]["efua"]
    db.refresh(emp)
    emp.user_id = uuid.UUID(efua["id"])
    db.commit()
    put_grid(
        client,
        manager["headers"],
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1)],
    )


def _lesson_days(db, school):
    from api.v1.calendar.models import CalendarEvent

    db.expire_all()
    events = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.company_id == school.id,
            CalendarEvent.res_model == "sch_timetable_slot",
        )
        .order_by(CalendarEvent.start_at)
        .all()
    )
    return [e.start_at.date().isoformat() for e in events]


def test_publish_leaves_closure_days_off_the_calendar(
    client,
    db,
    school,
    manager,
    tt,  # noqa: F811
):
    _publishable(client, db, school, manager, tt)
    h = manager["headers"]
    # Two Mondays of Term 2 closed: 9 Feb, and 16 Mar inside a longer break.
    _closure(client, h, "Mid-term", "2026-02-09", "2026-02-09")
    _closure(client, h, "Spring break", "2026-03-13", "2026-03-18")
    url = f"{S}/terms/{tt['term2']}/timetable/publish"
    r = client.post(url, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["events_created"] == 11 and r.json()["lessons_published"] == 1
    days = _lesson_days(db, school)
    assert len(days) == 11
    assert "2026-02-09" not in days and "2026-03-16" not in days
    assert days[0] == "2026-01-05" and days[-1] == "2026-03-30"

    # The term's views list its closures.
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    ).json()
    assert [(c["name"], c["start_date"]) for c in view["closures"]] == [
        ("Mid-term", "2026-02-09"),
        ("Spring break", "2026-03-13"),
    ]
    assert view["calendar_needs_publish"] is False


def test_a_lesson_whose_every_day_is_closed_is_skipped(
    client,
    db,
    school,
    manager,
    tt,  # noqa: F811
):
    _publishable(client, db, school, manager, tt)
    h = manager["headers"]
    _closure(client, h, "Long closure", "2026-01-01", "2026-04-05")
    r = client.post(f"{S}/terms/{tt['term2']}/timetable/publish", headers=h)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["events_created"] == 0 and result["lessons_published"] == 0
    assert [s["reason"] for s in result["skipped"]] == [
        "Every Monday of Term 2 is a school closure (Long closure)."
    ]


def test_a_closure_change_asks_for_publishing_again(
    client,
    db,
    school,
    manager,
    tt,  # noqa: F811
):
    _publishable(client, db, school, manager, tt)
    h = manager["headers"]
    url = f"{S}/terms/{tt['term2']}/timetable/publish"
    params = {"term_id": tt["term2"], "class_id": tt["p3a"]}

    def needs(term="term2"):
        p = {**params, "term_id": tt[term]}
        return client.get(f"{S}/timetable", headers=h, params=p).json()[
            "calendar_needs_publish"
        ]

    client.post(url, headers=h)
    client.post(f"{S}/terms/{tt['term3']}/timetable/publish", headers=h)
    assert needs() is False and needs("term3") is False

    made = _closure(client, h, "Mid-term", "2026-02-09", "2026-02-09")
    assert needs() is True and needs("term3") is False
    client.post(url, headers=h)
    assert needs() is False

    # A rename leaves the calendar as it is.
    client.patch(f"{S}/closures/{made['id']}", headers=h, json={"name": "Half term"})
    assert needs() is False

    # Moving it into Term 3 changes both: the days it left and the new ones.
    client.post(f"{S}/terms/{tt['term3']}/timetable/publish", headers=h)
    r = client.patch(
        f"{S}/closures/{made['id']}",
        headers=h,
        json={"start_date": "2026-05-04", "end_date": "2026-05-04"},
    )
    assert r.status_code == 200, r.text
    assert needs() is True and needs("term3") is True

    client.post(url, headers=h)
    client.post(f"{S}/terms/{tt['term3']}/timetable/publish", headers=h)
    r = client.delete(f"{S}/closures/{made['id']}", headers=h)
    assert r.status_code == 204
    assert needs() is False and needs("term3") is True


def test_dashboard_shows_today_closure_and_the_next_ones(client, manager, viewer):
    h = manager["headers"]
    d = client.get(f"{S}/dashboard", headers=viewer["headers"]).json()
    assert d["closed_today"] is None and d["upcoming_closures"] == []
    _closure(client, h, "Christmas", "2025-12-20", "2026-01-04")
    _closure(client, h, "Strike", "2026-01-15", "2026-01-16")
    for i, name in enumerate(("A", "B", "C", "D")):
        _closure(client, h, name, f"2026-02-0{i + 2}", f"2026-02-0{i + 2}")
    d = client.get(f"{S}/dashboard", headers=viewer["headers"]).json()
    assert d["closed_today"]["name"] == "Strike"
    assert d["closed_today"]["end_date"] == "2026-01-16"
    assert [c["name"] for c in d["upcoming_closures"]] == ["A", "B", "C"]
