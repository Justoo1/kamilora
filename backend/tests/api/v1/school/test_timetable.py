"""Periods and the timetable: the class grid, clashes, copying between terms,
publishing to teachers' calendars, and who may do what."""

import uuid
from datetime import UTC, datetime

import pytest

from .conftest import S, make_user, post, thread

P1, P2, BRK, P3 = "Period 1", "Period 2", "Break", "Period 3"
MON, TUE, WED, SAT = 0, 1, 2, 5


def _term(setup, name):
    return next(t for t in setup["this_year"]["terms"] if t["name"] == name)


@pytest.fixture
def tt(client, manager, setup, employee):
    """Four periods (one a break), three teachers, three subjects, and two
    classes of 2025/26: Primary 3A (Room 12) and Primary 3B."""
    h = manager["headers"]
    periods = {}
    for seq, (name, start, end, brk) in enumerate(
        [
            (P1, "08:00", "08:40", False),
            (P2, "08:40", "09:20", False),
            (BRK, "09:20", "09:40", True),
            (P3, "09:40", "10:20", False),
        ],
        start=1,
    ):
        periods[name] = post(
            client,
            h,
            "/periods",
            {
                "name": name,
                "sequence": seq,
                "start_time": start,
                "end_time": end,
                "is_break": brk,
            },
        )["id"]
    emps = {
        "efua": employee("Efua", "Owusu"),
        "kofi": employee("Kofi", "Mensah"),
        "ama": employee("Ama", "Boateng"),
    }
    teachers = {
        k: post(client, h, "/teachers", {"employee_id": str(e.id)})["id"]
        for k, e in emps.items()
    }
    subjects = {
        code: post(client, h, "/subjects", {"name": name, "code": code})["id"]
        for code, name in (("ENG", "English"), ("MAT", "Maths"), ("SCI", "Science"))
    }
    p3a = setup["p3a"]["id"]
    r = client.patch(f"{S}/classes/{p3a}", headers=h, json={"room": "Room 12"})
    assert r.status_code == 200, r.text
    p3b = post(
        client,
        h,
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )["id"]

    def _subjects(class_id, rows):
        r = client.put(f"{S}/classes/{class_id}/subjects", headers=h, json=rows)
        assert r.status_code == 200, r.text
        return {s["subject_code"]: s["id"] for s in r.json()["subjects"]}

    cs = {
        "p3a": _subjects(
            p3a,
            [
                {
                    "subject_id": subjects["ENG"],
                    "teacher_id": teachers["efua"],
                    "periods_per_week": 5,
                },
                {
                    "subject_id": subjects["MAT"],
                    "teacher_id": teachers["kofi"],
                    "periods_per_week": 4,
                },
                {"subject_id": subjects["SCI"]},
            ],
        ),
        "p3b": _subjects(
            p3b,
            [
                {"subject_id": subjects["ENG"], "teacher_id": teachers["efua"]},
                {"subject_id": subjects["MAT"], "teacher_id": teachers["ama"]},
            ],
        ),
    }
    return {
        "periods": periods,
        "emps": emps,
        "teachers": teachers,
        "subjects": subjects,
        "p3a": p3a,
        "p3b": p3b,
        "cs": cs,
        "term1": _term(setup, "Term 1")["id"],
        "term2": _term(setup, "Term 2")["id"],
        "term3": _term(setup, "Term 3")["id"],
    }


def put_grid(client, headers, class_id, term_id, rows, status=200):
    r = client.put(
        f"{S}/classes/{class_id}/timetable",
        headers=headers,
        params={"term_id": term_id},
        json=rows,
    )
    assert r.status_code == status, r.text
    return r.json()


def row(tt, cls, code, weekday, period, **extra):
    return {
        "weekday": weekday,
        "period_id": tt["periods"][period],
        "class_subject_id": tt["cs"][cls][code],
        **extra,
    }


def _cells(view):
    return {
        (s["weekday_label"], s["period_name"]): (
            s["subject_name"],
            s["teacher_name"],
            s["room"],
        )
        for s in view["slots"]
    }


# ── Periods ───────────────────────────────────────────────────────────────────


def test_periods_are_unique_ordered_and_never_overlap(client, manager, viewer, tt):
    h = manager["headers"]
    listed = client.get(f"{S}/periods", headers=viewer["headers"]).json()
    assert [p["name"] for p in listed] == [P1, P2, BRK, P3]
    assert listed[0]["start_time"] == "08:00:00"

    def new(body, status):
        r = client.post(f"{S}/periods", headers=h, json=body)
        assert r.status_code == status, r.text
        return r.json()

    base = {"start_time": "11:00", "end_time": "11:40"}
    err = new({"name": "  period   1 ", "sequence": 9, **base}, 409)
    assert (
        err["details"]["fields"]["name"] == "A period named 'period 1' already exists."
    )
    err = new({"name": "Period 9", "sequence": 2, **base}, 409)
    assert "already used by Period 2" in err["details"]["fields"]["sequence"]
    err = new(
        {"name": "Period 9", "sequence": 9, "start_time": "10:00", "end_time": "10:30"},
        409,
    )
    assert err["details"]["fields"]["start_time"] == (
        "These times overlap Period 3 (09:40–10:20)."
    )
    err = new(
        {"name": "Period 9", "sequence": 9, "start_time": "11:00", "end_time": "10:00"},
        422,
    )
    assert err["details"]["fields"]["end_time"] == "End time must be after Start time."
    err = new({"name": "Period 9", "sequence": 0, **base}, 422)
    assert "sequence" in err["details"]["fields"]
    # An inactive period doesn't block the time; reactivating it would.
    old = new({"name": "Old 1", "sequence": 20, **base, "is_active": False}, 201)
    new({"name": "Period 4", "sequence": 5, **base}, 201)
    r = client.patch(f"{S}/periods/{old['id']}", headers=h, json={"is_active": True})
    assert r.status_code == 409 and "overlap Period 4" in r.text
    r = client.patch(
        f"{S}/periods/{old['id']}", headers=h, json={"start_time": "12:00"}
    )
    assert r.status_code == 422, "12:00 to 11:40 after the merge"


def test_period_in_use_is_kept_and_a_break_takes_no_lesson(client, manager, tt):
    h = manager["headers"]
    err = put_grid(
        client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", MON, BRK)], 422
    )
    assert err["details"]["fields"]["0.period_id"] == (
        "Break is a break; no lesson can be placed in it."
    )
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", MON, P1)])
    p1 = tt["periods"][P1]
    r = client.delete(f"{S}/periods/{p1}", headers=h)
    assert r.status_code == 409
    assert r.json()["message"] == (
        "Period 1 is used by 1 lesson on the timetable and can't be deleted. "
        "Mark it inactive instead."
    )
    r = client.patch(f"{S}/periods/{p1}", headers=h, json={"is_break": True})
    assert r.status_code == 409 and "can't become a break" in r.text
    r = client.patch(f"{S}/periods/{p1}", headers=h, json={"is_active": False})
    assert r.status_code == 200 and r.json()["lesson_count"] == 1
    # The lesson already there stays; a new one can't go in.
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", MON, P1)])
    err = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1), row(tt, "p3a", "MAT", TUE, P1)],
        422,
    )
    assert err["details"]["fields"] == {"1.period_id": "Period 1 is inactive."}
    r = client.delete(f"{S}/periods/{tt['periods'][P3]}", headers=h)
    assert r.status_code == 204


# ── The class grid ────────────────────────────────────────────────────────────


def test_grid_defaults_summary_and_audit(client, manager, tt):
    h = manager["headers"]
    view = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "ENG", MON, P1),
            row(tt, "p3a", "SCI", TUE, P3, room="  lab   1 "),
            row(tt, "p3a", "MAT", WED, P2, teacher_id=tt["teachers"]["kofi"]),
            row(tt, "p3a", "ENG", WED, P3, teacher_id=None, room=None),
        ],
    )
    assert _cells(view) == {
        ("Monday", P1): ("English", "Efua Owusu", "Room 12"),
        ("Tuesday", P3): ("Science", None, "lab 1"),
        ("Wednesday", P2): ("Maths", "Kofi Mensah", "Room 12"),
        ("Wednesday", P3): ("English", None, None),
    }
    assert [(s["weekday"], s["period_sequence"]) for s in view["slots"]] == [
        (0, 1),
        (1, 4),
        (2, 2),
        (2, 4),
    ]
    assert view["title"] == "Primary 3A" and view["term"]["name"] == "Term 2"
    assert view["school_days"] == [0, 1, 2, 3, 4]
    summary = {
        s["subject_code"]: (s["placed"], s["periods_per_week"]) for s in view["summary"]
    }
    assert summary == {"ENG": (2, 5), "MAT": (1, 4), "SCI": (1, None)}
    assert view["calendar_published"] is False
    assert view["calendar_needs_publish"] is False

    log = thread(client, h, "sch_classes", tt["p3a"])
    assert (
        "Timetable for Term 2 changed:\n"
        "Added Monday Period 1: English (Efua Owusu, Room 12)\n"
        "Added Tuesday Period 3: Science (lab 1)\n"
        "Added Wednesday Period 2: Maths (Kofi Mensah, Room 12)\n"
        "Added Wednesday Period 3: English"
    ) in log

    keep = [
        row(tt, "p3a", "ENG", MON, P1),
        row(tt, "p3a", "MAT", WED, P2, teacher_id=tt["teachers"]["ama"]),
        row(tt, "p3a", "MAT", WED, P3, teacher_id=None, room=None),
    ]
    put_grid(client, h, tt["p3a"], tt["term2"], keep)
    log = thread(client, h, "sch_classes", tt["p3a"])
    assert (
        "Timetable for Term 2 changed:\n"
        "Removed Tuesday Period 3: Science\n"
        "Wednesday Period 2: Maths teacher Kofi Mensah → Ama Boateng\n"
        "Wednesday Period 3: English → Maths"
    ) in log
    assert log.count("Timetable for Term 2 changed") == 2

    # Saving the same grid again changes nothing and writes nothing.
    view = put_grid(client, h, tt["p3a"], tt["term2"], keep)
    assert len(view["slots"]) == 3
    log = thread(client, h, "sch_classes", tt["p3a"])
    assert log.count("Timetable for Term 2 changed") == 2

    # Room changes are logged in words too.
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1, room="Hall")] + keep[1:],
    )
    log = thread(client, h, "sch_classes", tt["p3a"])
    assert "Monday Period 1: English room Room 12 → Hall" in log


def test_every_row_error_is_reported_at_once(client, manager, tt):
    h = manager["headers"]
    r = client.patch(
        f"{S}/teachers/{tt['teachers']['ama']}", headers=h, json={"is_active": False}
    )
    assert r.status_code == 200
    err = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "ENG", SAT, P1),
            row(tt, "p3a", "ENG", MON, BRK),
            {
                "weekday": TUE,
                "period_id": tt["periods"][P1],
                "class_subject_id": tt["cs"]["p3b"]["ENG"],
            },
            row(tt, "p3a", "MAT", WED, P1, teacher_id=tt["teachers"]["ama"]),
            row(tt, "p3a", "MAT", MON, P2, teacher_id=str(uuid.uuid4())),
            {
                "weekday": MON,
                "period_id": str(uuid.uuid4()),
                "class_subject_id": tt["cs"]["p3a"]["SCI"],
            },
        ],
        422,
    )
    assert err["details"]["fields"] == {
        "0.weekday": "Saturday is not a school day.",
        "1.period_id": "Break is a break; no lesson can be placed in it.",
        "2.class_subject_id": "This subject isn't taught in Primary 3A.",
        "3.teacher_id": "Ama Boateng is inactive.",
        "4.teacher_id": "Teacher not found.",
        "5.period_id": "Period not found.",
    }
    assert err["message"].startswith("Saturday Period 1: Saturday is not a school day.")
    assert "Wednesday Period 1: Ama Boateng is inactive." in err["message"]
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    ).json()
    assert view["slots"] == [], "nothing is saved when a row is wrong"

    # A Saturday school can place Saturday lessons.
    r = client.put(f"{S}/profile", headers=h, json={"school_days": [0, 1, 2, 3, 4, 5]})
    assert r.status_code == 200
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", SAT, P1)])


def test_term_must_be_of_the_class_year(client, manager, setup, tt):
    h = manager["headers"]
    err = put_grid(
        client,
        h,
        setup["p3a_next"]["id"],
        tt["term2"],
        [],
        422,
    )
    assert err["details"]["fields"]["term_id"] == (
        "Term 2 is a term of 2025/26, not of Primary 3A's academic year (2026/27)."
    )


def test_teacher_and_room_clashes_name_the_other_class(client, manager, tt):
    h = manager["headers"]
    put_grid(
        client,
        h,
        tt["p3b"],
        tt["term2"],
        [
            row(tt, "p3b", "ENG", MON, P1, room="room  12"),
            row(tt, "p3b", "MAT", TUE, P2),
        ],
    )
    err = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "ENG", MON, P1),
            row(tt, "p3a", "MAT", TUE, P2, teacher_id=tt["teachers"]["ama"]),
            row(tt, "p3a", "MAT", WED, P2),
        ],
        422,
    )
    assert err["details"]["fields"] == {
        "0.teacher_id": "Efua Owusu already teaches Primary 3B then.",
        "0.room": "Room 12 is used by Primary 3B then.",
        "1.teacher_id": "Ama Boateng already teaches Primary 3B then.",
    }
    # Another term is another week: no clash.
    put_grid(client, h, tt["p3a"], tt["term3"], [row(tt, "p3a", "ENG", MON, P1)])
    # Another period: no clash either.
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", MON, P2)])


def test_two_lessons_in_one_cell_of_the_submitted_grid(client, manager, tt):
    err = put_grid(
        client,
        manager["headers"],
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1), row(tt, "p3a", "MAT", MON, P1)],
        422,
    )
    assert err["details"]["fields"] == {
        "1.period_id": "This timetable already has a lesson then."
    }


# ── Views ─────────────────────────────────────────────────────────────────────


def test_teacher_room_and_my_timetable(client, db, school, manager, tt):
    h = manager["headers"]
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", MON, P1)])
    put_grid(
        client,
        h,
        tt["p3b"],
        tt["term2"],
        [row(tt, "p3b", "ENG", TUE, P2), row(tt, "p3b", "MAT", MON, P1)],
    )
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "teacher_id": tt["teachers"]["efua"]},
    ).json()
    assert view["title"] == "Efua Owusu" and view["summary"] == []
    assert [(s["class_name"], s["weekday_label"]) for s in view["slots"]] == [
        ("Primary 3A", "Monday"),
        ("Primary 3B", "Tuesday"),
    ]
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "room": "  ROOM 12 "},
    ).json()
    assert view["title"] == "Room 12"
    assert [s["class_name"] for s in view["slots"]] == ["Primary 3A"]

    for params in ({}, {"class_id": tt["p3a"], "teacher_id": tt["teachers"]["efua"]}):
        r = client.get(
            f"{S}/timetable", headers=h, params={"term_id": tt["term2"], **params}
        )
        assert r.status_code == 422

    efua = make_user(db, school, "School Viewer")
    emp = tt["emps"]["efua"]
    db.refresh(emp)
    emp.user_id = uuid.UUID(efua["id"])
    db.commit()
    mine = client.get(
        f"{S}/timetable/mine", headers=efua["headers"], params={"term_id": tt["term2"]}
    ).json()
    assert mine["title"] == "Efua Owusu"
    assert mine["teacher_id"] == tt["teachers"]["efua"]
    assert [s["subject_name"] for s in mine["slots"]] == ["English", "English"]
    mine = client.get(
        f"{S}/timetable/mine", headers=h, params={"term_id": tt["term2"]}
    ).json()
    assert mine["slots"] == [] and mine["title"] == ""
    assert mine["teacher_id"] is None


# ── Permissions and tenants ───────────────────────────────────────────────────


def test_who_may_do_what(client, manager, registrar, viewer, outsider, tt):
    grid = [row(tt, "p3a", "ENG", MON, P1)]
    params = {"term_id": tt["term2"], "class_id": tt["p3a"]}
    put_grid(client, viewer["headers"], tt["p3a"], tt["term2"], grid, 403)
    assert (
        client.get(
            f"{S}/timetable", headers=viewer["headers"], params=params
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{S}/timetable", headers=outsider["headers"], params=params
        ).status_code
        == 403
    )
    assert client.get(f"{S}/periods", headers=outsider["headers"]).status_code == 403

    put_grid(client, registrar["headers"], tt["p3a"], tt["term2"], grid)
    rh = registrar["headers"]
    body = {
        "name": "Period 9",
        "sequence": 9,
        "start_time": "12:00",
        "end_time": "12:40",
    }
    assert client.post(f"{S}/periods", headers=rh, json=body).status_code == 403
    p1 = tt["periods"][P1]
    assert (
        client.patch(f"{S}/periods/{p1}", headers=rh, json={"name": "X"}).status_code
        == 403
    )
    assert client.delete(f"{S}/periods/{p1}", headers=rh).status_code == 403
    term = tt["term3"]
    assert (
        client.post(f"{S}/terms/{term}/timetable/publish", headers=rh).status_code
        == 403
    )
    r = client.post(
        f"{S}/terms/{term}/timetable/copy",
        headers=rh,
        json={"source_term_id": tt["term2"]},
    )
    assert r.status_code == 403


def test_another_schools_timetable_is_not_found(client, db, manager, tt):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:4]}")
    db.add(other)
    db.commit()
    stranger = make_user(db, other, "School Manager")["headers"]
    term = tt["term2"]
    r = client.get(
        f"{S}/timetable",
        headers=stranger,
        params={"term_id": term, "class_id": tt["p3a"]},
    )
    assert r.status_code == 404
    put_grid(client, stranger, tt["p3a"], term, [], 404)
    assert (
        client.post(f"{S}/terms/{term}/timetable/publish", headers=stranger).status_code
        == 404
    )
    r = client.post(
        f"{S}/terms/{term}/timetable/copy",
        headers=stranger,
        json={"source_term_id": tt["term1"]},
    )
    assert r.status_code == 404
    p1 = tt["periods"][P1]
    assert (
        client.patch(
            f"{S}/periods/{p1}", headers=stranger, json={"name": "X"}
        ).status_code
        == 404
    )
    assert client.get(f"{S}/periods", headers=stranger).json() == []
    # The stranger's own term with this school's class: the class is unknown.
    own_year = post(
        client,
        stranger,
        "/academic-years",
        {
            "name": "2025/26",
            "start_date": "2025-09-01",
            "end_date": "2026-07-31",
            "terms": [
                {
                    "name": "Term 1",
                    "sequence": 1,
                    "start_date": "2025-09-01",
                    "end_date": "2025-12-15",
                }
            ],
        },
    )
    own_term = own_year["terms"][0]["id"]
    put_grid(client, stranger, tt["p3a"], own_term, [], 404)
    # And this school's class can't take the stranger's term either.
    put_grid(client, manager["headers"], tt["p3a"], own_term, [], 404)


# ── Copying between terms ─────────────────────────────────────────────────────


def test_copy_into_empty_grids_of_the_same_year(client, manager, setup, tt):
    h = manager["headers"]
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1), row(tt, "p3a", "MAT", TUE, P2)],
    )
    put_grid(client, h, tt["p3b"], tt["term2"], [row(tt, "p3b", "MAT", WED, P3)])
    put_grid(client, h, tt["p3b"], tt["term3"], [row(tt, "p3b", "ENG", MON, P2)])

    url = f"{S}/terms/{tt['term3']}/timetable/copy"
    r = client.post(url, headers=h, json={"source_term_id": tt["term3"]})
    assert r.status_code == 422 and "another term" in r.text

    r = client.post(url, headers=h, json={"source_term_id": tt["term2"]})
    assert r.status_code == 200, r.text
    result = r.json()
    assert [(c["class_name"], c["lessons"]) for c in result["copied"]] == [
        ("Primary 3A", 2)
    ]
    assert result["skipped"] == [
        {
            "class_id": tt["p3b"],
            "class_name": "Primary 3B",
            "lessons": 0,
            "reason": "Primary 3B already has a timetable for Term 3.",
        }
    ]
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term3"], "class_id": tt["p3a"]},
    ).json()
    assert _cells(view) == {
        ("Monday", P1): ("English", "Efua Owusu", "Room 12"),
        ("Tuesday", P2): ("Maths", "Kofi Mensah", "Room 12"),
    }
    log = thread(client, h, "sch_classes", tt["p3a"])
    assert "Timetable for Term 3 copied from Term 2: 2 lessons." in log

    # Again: everything is now skipped.
    r = client.post(
        url, headers=h, json={"source_term_id": tt["term2"], "class_ids": [tt["p3a"]]}
    )
    assert r.json()["copied"] == []
    assert "already has a timetable" in r.json()["skipped"][0]["reason"]
    r = client.post(
        url,
        headers=h,
        json={"source_term_id": tt["term2"], "class_ids": [str(uuid.uuid4())]},
    )
    assert r.status_code == 422

    # A term of another year is refused.
    r = client.patch(
        f"{S}/academic-years/{setup['next_year']['id']}",
        headers=h,
        json={
            "terms": [
                {
                    "name": "Term 1",
                    "sequence": 1,
                    "start_date": "2026-09-01",
                    "end_date": "2026-12-15",
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    next_term = r.json()["terms"][0]["id"]
    r = client.post(
        f"{S}/terms/{next_term}/timetable/copy",
        headers=h,
        json={"source_term_id": tt["term2"]},
    )
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["source_term_id"] == (
        "Term 2 is a term of 2025/26. Copy from a term of 2026/27."
    )


# ── Publishing to the calendar ────────────────────────────────────────────────


def test_publish_puts_lessons_on_the_teachers_calendar(client, db, school, manager, tt):
    from api.v1.calendar.models import (
        AttendeeStatus,
        CalendarAttendee,
        CalendarEvent,
        CalendarRecurrence,
    )

    school.timezone = "Africa/Nairobi"  # UTC+3, no daylight saving
    db.commit()
    efua = make_user(db, school, None)
    emp = tt["emps"]["efua"]
    db.refresh(emp)
    emp.user_id = uuid.UUID(efua["id"])
    db.commit()

    h = manager["headers"]
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1), row(tt, "p3a", "MAT", WED, P2)],
    )

    def lessons():
        db.expire_all()
        return (
            db.query(CalendarEvent)
            .filter(
                CalendarEvent.company_id == school.id,
                CalendarEvent.res_model == "sch_timetable_slot",
            )
            .order_by(CalendarEvent.start_at)
            .all()
        )

    url = f"{S}/terms/{tt['term2']}/timetable/publish"
    r = client.post(url, headers=h)
    assert r.status_code == 200, r.text
    result = r.json()
    # Term 2 runs Monday 5 January to Wednesday 1 April 2026: 13 Mondays.
    assert result["lessons_published"] == 1
    assert result["events_created"] == 13
    assert result["teachers"] == 1
    assert result["events_removed"] == 0
    assert [
        (s["subject_name"], s["teacher_name"], s["reason"]) for s in result["skipped"]
    ] == [("Maths", "Kofi Mensah", "Kofi Mensah has no user account.")]

    events = lessons()
    assert len(events) == 13
    first, last = events[0], events[-1]
    assert first.start_at == datetime(2026, 1, 5, 5, 0, tzinfo=UTC)
    assert first.end_at == datetime(2026, 1, 5, 5, 40, tzinfo=UTC)
    assert last.start_at == datetime(2026, 3, 30, 5, 0, tzinfo=UTC)
    assert first.title == "English — Primary 3A"
    assert first.location == "Room 12"
    assert first.timezone == "Africa/Nairobi"
    assert first.is_recurrence_base and first.recurrence_id == last.recurrence_id
    attendees = (
        db.query(CalendarAttendee).filter(CalendarAttendee.event_id == first.id).all()
    )
    assert [(str(a.user_id), a.status) for a in attendees] == [
        (efua["id"], AttendeeStatus.accepted)
    ]
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    ).json()
    assert view["calendar_published"] is True

    # Publishing again replaces, never doubles.
    result = client.post(url, headers=h).json()
    assert result["events_removed"] == 13 and result["events_created"] == 13
    assert len(lessons()) == 13
    series = db.query(CalendarRecurrence).filter(
        CalendarRecurrence.company_id == school.id
    )
    assert series.count() == 1

    # Taking the lesson off the grid takes it off the calendar at once.
    view = put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "MAT", WED, P2)])
    assert view["calendar_needs_publish"] is True
    assert lessons() == []
    # Every view of the term says so, for anyone, until it is published again.
    teacher_view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "teacher_id": tt["teachers"]["efua"]},
    ).json()
    assert teacher_view["calendar_needs_publish"] is True
    assert teacher_view["teacher_id"] == tt["teachers"]["efua"]
    result = client.post(url, headers=h).json()
    assert result["events_created"] == 0 and result["lessons_published"] == 0
    assert series.count() == 0
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    ).json()
    assert view["calendar_needs_publish"] is False
    assert view["calendar_published_at"] is not None


def test_publish_clears_lessons_of_a_deleted_class(client, db, school, manager, tt):
    from api.v1.calendar.models import CalendarEvent

    efua = make_user(db, school, None)
    emp = tt["emps"]["efua"]
    db.refresh(emp)
    emp.user_id = uuid.UUID(efua["id"])
    db.commit()
    h = manager["headers"]
    put_grid(client, h, tt["p3b"], tt["term2"], [row(tt, "p3b", "ENG", MON, P1)])
    client.post(f"{S}/terms/{tt['term2']}/timetable/publish", headers=h)
    r = client.delete(f"{S}/classes/{tt['p3b']}", headers=h)
    assert r.status_code == 204, r.text
    db.expire_all()
    left = (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.company_id == school.id,
            CalendarEvent.res_model == "sch_timetable_slot",
        )
        .count()
    )
    assert left == 0


# ── What the timetable keeps in use ───────────────────────────────────────────


def test_placed_subjects_teachers_and_terms_are_not_removed(client, manager, setup, tt):
    h = manager["headers"]
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "ENG", MON, P1), row(tt, "p3a", "ENG", TUE, P1)],
    )
    r = client.put(
        f"{S}/classes/{tt['p3a']}/subjects",
        headers=h,
        json=[
            {"subject_id": tt["subjects"]["MAT"], "teacher_id": tt["teachers"]["kofi"]},
            {"subject_id": tt["subjects"]["SCI"]},
        ],
    )
    assert r.status_code == 409
    assert r.json()["details"]["fields"]["subjects"] == (
        "English is on the timetable in 2 periods and can't be removed. Take it "
        "off the timetable first."
    )

    # A teacher who only appears on the timetable keeps their record.
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "SCI", WED, P1, teacher_id=tt["teachers"]["ama"])],
    )
    r = client.put(
        f"{S}/classes/{tt['p3b']}/subjects",
        headers=h,
        json=[{"subject_id": tt["subjects"]["ENG"]}],
    )
    assert r.status_code == 200
    r = client.delete(f"{S}/teachers/{tt['teachers']['ama']}", headers=h)
    assert r.status_code == 409
    assert "timetabled for 1 lesson" in r.json()["message"]
    r = client.patch(
        f"{S}/teachers/{tt['teachers']['ama']}", headers=h, json={"is_active": False}
    )
    assert r.status_code == 200

    # Term 2 has lessons: it can't be dropped from the year.
    year = setup["this_year"]
    terms = [
        {k: t[k] for k in ("id", "name", "sequence", "start_date", "end_date")}
        for t in year["terms"]
        if t["name"] != "Term 2"
    ]
    r = client.patch(
        f"{S}/academic-years/{year['id']}", headers=h, json={"terms": terms}
    )
    assert r.status_code == 409
    assert r.json()["details"]["fields"]["terms"] == (
        "Term 2 has 1 lesson on the timetable and can't be removed. Clear its "
        "timetables first."
    )


def test_room_options_fold_spelling_and_follow_the_term(client, manager, viewer, tt):
    h = manager["headers"]
    # p3a's home room is "Room 12"; p3b gets one spelled differently.
    r = client.patch(f"{S}/classes/{tt['p3b']}", headers=h, json={"room": "ROOM  12"})
    assert r.status_code == 200, r.text
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "ENG", MON, P1),
            row(tt, "p3a", "SCI", TUE, P3, room="Lab 1"),
            row(tt, "p3a", "MAT", WED, P2, room="100% Hall_A"),
        ],
    )

    def rooms(**params):
        r = client.get(f"{S}/rooms/options", headers=viewer["headers"], params=params)
        assert r.status_code == 200, r.text
        return r.json()

    assert rooms(term_id=tt["term2"]) == ["100% Hall_A", "Lab 1", "Room 12"]
    # Another term of the year has the classes' rooms but not term 2's lessons.
    assert rooms(term_id=tt["term1"]) == ["Room 12"]
    assert rooms(term_id=tt["term2"], q="lab") == ["Lab 1"]
    # % and _ are themselves, not wildcards.
    assert rooms(q="%") == ["100% Hall_A"]
    assert rooms(q="1_0") == []
    assert rooms(term_id=tt["term2"], limit=1) == ["100% Hall_A"]


def test_lessons_follow_a_new_subject_teacher_in_terms_not_ended(client, manager, tt):
    """Today is in Term 2: Term 1 has ended and keeps who taught it; Terms 2
    and 3 move the lessons that had the subject's teacher, not one given its
    own teacher, and a clash refuses the change naming the other class."""
    h = manager["headers"]
    efua, kofi, ama = (tt["teachers"][k] for k in ("efua", "kofi", "ama"))
    s = tt["subjects"]

    def set_subjects(sci_teacher, mat_teacher, status=200):
        r = client.put(
            f"{S}/classes/{tt['p3a']}/subjects",
            headers=h,
            json=[
                {"subject_id": s["ENG"], "teacher_id": efua, "periods_per_week": 5},
                {
                    "subject_id": s["MAT"],
                    "teacher_id": mat_teacher,
                    "periods_per_week": 4,
                },
                {"subject_id": s["SCI"], "teacher_id": sci_teacher},
            ],
        )
        assert r.status_code == status, r.text
        return r.json()

    def grid(term):
        view = client.get(
            f"{S}/timetable",
            headers=h,
            params={"term_id": tt[term], "class_id": tt["p3a"]},
        ).json()
        return view, _cells(view)

    for term in ("term1", "term2", "term3"):
        put_grid(client, h, tt["p3a"], tt[term], [row(tt, "p3a", "SCI", MON, P1)])
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "SCI", MON, P1),
            row(tt, "p3a", "MAT", TUE, P1),
            row(tt, "p3a", "MAT", WED, P1, teacher_id=ama),
        ],
    )
    r = client.post(f"{S}/terms/{tt['term2']}/timetable/publish", headers=h)
    assert r.status_code == 200, r.text
    # Efua already teaches Primary 3B in Term 3 when 3A has Science.
    put_grid(client, h, tt["p3b"], tt["term3"], [row(tt, "p3b", "ENG", MON, P1)])

    err = set_subjects(efua, kofi, 409)
    assert err["details"]["fields"] == {
        "2.teacher_id": "Efua Owusu already teaches Primary 3B on Monday Period 1 in "
        "Term 3, when this class has Science. Change one of the two lessons on the "
        "timetable first."
    }
    assert grid("term2")[1][("Monday", P1)][1] is None  # nothing was moved

    put_grid(client, h, tt["p3b"], tt["term3"], [row(tt, "p3b", "ENG", MON, P2)])
    set_subjects(efua, None)

    assert grid("term1")[1][("Monday", P1)] == ("Science", None, "Room 12")
    view, cells = grid("term2")
    assert cells[("Monday", P1)][1] == "Efua Owusu"
    assert cells[("Tuesday", P1)][1] is None  # followed Maths to no teacher
    assert cells[("Wednesday", P1)][1] == "Ama Boateng"  # had its own teacher
    assert view["calendar_needs_publish"] is True
    assert grid("term3")[1][("Monday", P1)][1] == "Efua Owusu"

    notes = thread(client, h, "sch_classes", tt["p3a"])
    assert "Timetable for Term 2: 1 Science lesson now with Efua Owusu" in notes
    assert "Timetable for Term 3: 1 Science lesson now with Efua Owusu" in notes
    assert "Timetable for Term 2: 1 Maths lesson now with no teacher" in notes
    assert "Term 1:" not in notes
