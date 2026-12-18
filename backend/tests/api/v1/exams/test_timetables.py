"""Exam timetables (Phase 12): the room register, timetables and sittings,
the rules a sitting is saved under, clashes, warnings, assessments,
publishing to invigilators' calendars, the closure veto and the PDFs.

The world is Primary 3A (2025/26) with Mathematics, English and French (an
elective Ama takes), Term 2 running 5 Jan to 1 Apr 2026. Monday 16 March
2026 is the usual exam day here.
"""

import uuid

import pytest

from tests.api.v1.exams.conftest import (
    E,
    new_assessment,
    new_student,
    post,
    subject,
    thread,
    types,
)

T = f"{E}/exam-timetables"
MON = "2026-03-16"
TUE = "2026-03-17"


# ── Helpers ───────────────────────────────────────────────────────────────────


def room(client, headers, name, seats=None, status=201):
    r = client.post(
        "/school/rooms", headers=headers, json={"name": name, "seats": seats}
    )
    assert r.status_code == status, r.text
    return r.json()


def new_timetable(client, headers, world, status=201, **extra):
    body = {
        "term_id": world["term"],
        "name": "End of term examinations",
        "start_date": "2026-03-09",
        "end_date": "2026-03-27",
        **extra,
    }
    r = client.post(T, headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def sitting(
    client,
    headers,
    tt_id,
    subject_id,
    classes,
    *,
    day=MON,
    start="08:30",
    end="10:00",
    invigilators=(),
    paper=None,
    notes=None,
    status=201,
    sitting_id=None,
):
    body = {
        "subject_id": subject_id,
        "paper": paper,
        "notes": notes,
        "date": day,
        "start_time": start,
        "end_time": end,
        "classes": list(classes),
        "invigilators": list(invigilators),
    }
    if sitting_id is None:
        r = client.post(f"{T}/{tt_id}/sittings", headers=headers, json=body)
    else:
        r = client.put(f"{T}/{tt_id}/sittings/{sitting_id}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def get_tt(client, headers, tt_id):
    r = client.get(f"{T}/{tt_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def fields(response) -> dict:
    return response.json()["details"]["fields"]


@pytest.fixture
def place(client, manager, world, exm_manager):
    """A Hall seating 2 and Room 6 seating 30, and Primary 3B (this year,
    Mathematics, one student)."""
    h = manager["headers"]
    hall = room(client, h, "Hall", seats=2)
    room6 = room(client, h, "Room 6", seats=30)
    p3a = client.get(f"/school/classes/{world['class_id']}", headers=h).json()
    p3b = post(
        client,
        h,
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": p3a["academic_year"]["id"],
            "grade_level_id": p3a["grade_level"]["id"],
        },
    )
    r = client.put(
        f"/school/classes/{p3b['id']}/subjects",
        headers=h,
        json=[{"subject_id": world["subjects"]["Mathematics"]["id"]}],
    )
    assert r.status_code == 200, r.text
    new_student(
        client,
        h,
        first_name="Esi",
        last_name="Darko",
        class_id=p3b["id"],
        admission_date="2025-09-01",
    )
    return {"hall": hall, "room6": room6, "p3b": p3b["id"]}


# ── The room register ─────────────────────────────────────────────────────────


def test_rooms_register(client, manager, setup):
    h = manager["headers"]
    made = room(client, h, "  Science   Lab ", seats=40)
    assert made["name"] == "Science Lab" and made["seats"] == 40
    r = client.post("/school/rooms", headers=h, json={"name": "science lab"})
    assert r.status_code == 422
    assert "already exists" in fields(r)["name"]
    r = client.post("/school/rooms", headers=h, json={"name": "Big", "seats": 0})
    assert r.status_code == 422
    r = client.post("/school/rooms", headers=h, json={"name": "Big", "seats": 10_001})
    assert r.status_code == 422

    # A room typed on a class joins the register on request.
    r = client.patch(
        f"/school/classes/{setup['p3a']['id']}", headers=h, json={"room": "Room 12"}
    )
    assert r.status_code == 200, r.text
    r = client.post("/school/rooms/add-in-use", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["names"] == ["Room 12"]
    assert client.post("/school/rooms/add-in-use", headers=h).json()["added"] == 0

    r = client.get("/school/rooms", headers=h, params={"q": "lab", "sort": "-seats"})
    assert [x["name"] for x in r.json()["items"]] == ["Science Lab"]
    opts = client.get("/school/rooms/options", headers=h).json()
    assert "Science Lab" in opts and "Room 12" in opts

    r = client.patch(
        f"/school/rooms/{made['id']}", headers=h, json={"is_active": False}
    )
    assert r.json()["is_active"] is False
    assert "Science Lab" not in client.get("/school/rooms/options", headers=h).json()
    r = client.delete(f"/school/rooms/{made['id']}", headers=h)
    assert r.status_code == 204


def test_only_configure_changes_rooms(client, manager, exm_viewer, setup):
    r = client.post(
        "/school/rooms", headers=exm_viewer["headers"], json={"name": "Hall"}
    )
    assert r.status_code == 403
    # The Exams companion (School Viewer) reads the register.
    room(client, manager["headers"], "Hall")
    r = client.get("/school/rooms", headers=exm_viewer["headers"])
    assert r.status_code == 200 and r.json()["total"] == 1


# ── Timetables ────────────────────────────────────────────────────────────────


def test_timetable_rules_and_who_may_build(
    client, world, exm_manager, exm_viewer, maths_teacher
):
    h = exm_manager["headers"]
    new_timetable(client, exm_viewer["headers"], world, status=403)
    new_timetable(client, maths_teacher["headers"], world, status=403)
    r = client.post(
        T,
        headers=h,
        json={
            "term_id": world["term"],
            "name": "Mocks",
            "start_date": "2026-03-20",
            "end_date": "2026-04-10",
        },
    )
    assert r.status_code == 422
    assert "within Term 2" in fields(r)["end_date"]
    r = client.post(
        T,
        headers=h,
        json={
            "term_id": world["term"],
            "name": "Mocks",
            "start_date": "2026-03-20",
            "end_date": "2026-03-10",
        },
    )
    assert r.status_code == 422 and "end_date" in fields(r)

    tt = new_timetable(client, h, world)
    assert tt["status"] == "draft" and tt["sittings"] == 0 and tt["can_schedule"]
    r = client.post(
        T,
        headers=h,
        json={
            "term_id": world["term"],
            "name": "END OF TERM  examinations",
            "start_date": "2026-03-09",
            "end_date": "2026-03-27",
        },
    )
    assert r.status_code == 422 and "already has" in fields(r)["name"]

    seen = client.get(T, headers=exm_viewer["headers"], params={"q": "end of"})
    assert seen.status_code == 200 and seen.json()["total"] == 1
    as_viewer = get_tt(client, exm_viewer["headers"], tt["id"])
    assert as_viewer["can_schedule"] is False
    assert "Exam timetable created for Term 2" in thread(
        client, h, "exm_timetables", tt["id"]
    )


def test_sitting_rules(client, manager, world, exm_manager, place):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    maths = world["subjects"]["Mathematics"]["id"]
    english = world["subjects"]["English"]["id"]
    p3a = world["class_id"]

    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": maths,
            "date": "2026-03-07",
            "start_time": "10:00",
            "end_time": "09:00",
            "classes": [],
        },
    )
    assert r.status_code == 422 and "end_time" in fields(r)

    # Outside the timetable, on a Saturday, on a closure.
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": maths,
            "date": "2026-03-30",
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": p3a}],
        },
    )
    assert "within the timetable's dates" in fields(r)["date"]
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": maths,
            "date": "2026-03-14",
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": p3a}],
        },
    )
    assert fields(r)["date"] == "Saturday is not a school day."
    post(
        client,
        manager["headers"],
        "/closures",
        {"name": "Sports day", "start_date": TUE, "end_date": TUE},
    )
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": maths,
            "date": TUE,
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": p3a}],
        },
    )
    assert "closed" in fields(r)["date"] and "Sports day" in fields(r)["date"]

    # A class not taught the subject; a class twice; an invigilator in a
    # room nobody writes in.
    french_only = subject(client, manager["headers"], "Twi", "TWI")
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": french_only["id"],
            "date": MON,
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": p3a}],
        },
    )
    assert "is not taught Twi" in fields(r)["classes.0.class_id"]
    teachers = client.get("/school/teachers", headers=manager["headers"]).json()
    teacher_id = teachers["items"][0]["id"]
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": english,
            "date": MON,
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [
                {"class_id": p3a, "room_id": place["hall"]["id"]},
                {"class_id": p3a},
            ],
            "invigilators": [
                {"teacher_id": teacher_id, "room_id": place["room6"]["id"]}
            ],
        },
    )
    got = fields(r)
    assert "listed twice" in got["classes.1.class_id"]
    assert "No class of this sitting writes in Room 6" in got["invigilators.0.room_id"]

    # An inactive room is refused on a new line.
    r = client.patch(
        f"/school/rooms/{place['room6']['id']}",
        headers=manager["headers"],
        json={"is_active": False},
    )
    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": english,
            "date": MON,
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": p3a, "room_id": place["room6"]["id"]}],
        },
    )
    assert fields(r)["classes.0.room_id"] == "Room 6 is inactive."


def test_clashes_name_the_other_sitting(
    client, manager, world, exm_manager, maths_teacher, english_teacher, place
):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    s = world["subjects"]
    p3a, p3b = world["class_id"], place["p3b"]
    hall = place["hall"]["id"]
    first = sitting(
        client,
        h,
        tt["id"],
        s["Mathematics"]["id"],
        [{"class_id": p3a, "room_id": hall}, {"class_id": p3b, "room_id": hall}],
        invigilators=[{"teacher_id": maths_teacher["teacher_id"]}],
        paper="Paper 1",
    )
    # Two classes share the Hall in one sitting.
    assert [r["classes"] for r in first["rooms"]] == [["Primary 3A", "Primary 3B"]]

    r = client.post(
        f"{T}/{tt['id']}/sittings",
        headers=h,
        json={
            "subject_id": s["English"]["id"],
            "date": MON,
            "start_time": "09:30",
            "end_time": "11:00",
            "classes": [{"class_id": p3a, "room_id": hall}],
            "invigilators": [{"teacher_id": maths_teacher["teacher_id"]}],
        },
    )
    assert r.status_code == 422
    got = fields(r)
    assert got["classes.0.class_id"] == (
        "Primary 3A writes Mathematics Paper 1 then (08:30–10:00)."
    )
    assert "Hall is used for Mathematics Paper 1" in got["classes.0.room_id"]
    assert "invigilates Mathematics Paper 1" in got["invigilators.0.teacher_id"]

    # Back to back is fine.
    sitting(
        client,
        h,
        tt["id"],
        s["English"]["id"],
        [{"class_id": p3a, "room_id": hall}],
        start="10:00",
        end="11:00",
        invigilators=[{"teacher_id": maths_teacher["teacher_id"]}],
    )


def test_electives_share_a_time_unless_a_student_takes_both(
    client, manager, world, exm_manager
):
    h = exm_manager["headers"]
    mh = manager["headers"]
    spanish = subject(client, mh, "Spanish", "SPA", is_core=False)
    cs = client.get(f"/school/classes/{world['class_id']}", headers=mh).json()[
        "subjects"
    ]
    body = [
        {
            "subject_id": row["subject"]["id"],
            "teacher_id": (row.get("teacher") or {}).get("id"),
        }
        for row in cs
    ] + [{"subject_id": spanish["id"]}]
    r = client.put(
        f"/school/classes/{world['class_id']}/subjects", headers=mh, json=body
    )
    assert r.status_code == 200, r.text
    spanish_cs = next(
        row["id"] for row in r.json()["subjects"] if row["subject"]["name"] == "Spanish"
    )
    kids = world["kids"]
    r = client.put(
        f"/school/classes/{world['class_id']}/electives/{spanish_cs}",
        headers=mh,
        json={"student_ids": [kids["Kofi"]["id"]]},
    )
    assert r.status_code == 200, r.text

    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["French"]["id"],
        [{"class_id": world["class_id"]}],
    )
    spanish_sitting = sitting(
        client, h, tt["id"], spanish["id"], [{"class_id": world["class_id"]}]
    )
    assert spanish_sitting["classes"][0]["students"] == 1

    # Ama takes Spanish too: now she would sit both.
    r = client.put(
        f"/school/classes/{world['class_id']}/electives/{spanish_cs}",
        headers=mh,
        json={"student_ids": [kids["Kofi"]["id"], kids["Ama"]["id"]]},
    )
    assert r.status_code == 200, r.text
    r = client.put(
        f"{T}/{tt['id']}/sittings/{spanish_sitting['id']}",
        headers=h,
        json={
            "subject_id": spanish["id"],
            "date": MON,
            "start_time": "08:30",
            "end_time": "10:00",
            "classes": [{"class_id": world["class_id"]}],
        },
    )
    assert r.status_code == 422
    assert fields(r)["classes.0.class_id"] == (
        "Ama Owusu also take French, written 08:30–10:00."
    )


def test_warnings(client, manager, world, exm_manager, maths_teacher, place):
    h = exm_manager["headers"]
    mh = manager["headers"]
    # Maths teacher teaches Primary 3A Mathematics on Mondays 08:00–08:40.
    period = post(
        client,
        mh,
        "/periods",
        {"name": "P1", "sequence": 1, "start_time": "08:00", "end_time": "08:40"},
    )
    r = client.put(
        f"/school/classes/{world['class_id']}/timetable",
        headers=mh,
        params={"term_id": world["term"]},
        json=[
            {
                "weekday": 0,
                "period_id": period["id"],
                "class_subject_id": world["cs"]["Mathematics"],
            }
        ],
    )
    assert r.status_code == 200, r.text

    tt = new_timetable(client, h, world)
    made = sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [
            {"class_id": world["class_id"], "room_id": place["hall"]["id"]},
            {"class_id": place["p3b"]},
        ],
        invigilators=[
            {"teacher_id": maths_teacher["teacher_id"], "room_id": place["hall"]["id"]}
        ],
    )
    w = made["warnings"]
    assert "Hall seats 2 but 3 students write here." in w
    assert "Primary 3B has no room." in w
    assert "Kwame Asante teaches Mathematics to Primary 3A then (P1)." in w
    assert "Primary 3A has no assessment to mark it under." in w
    assert get_tt(client, h, tt["id"])["warnings"] == len(w)

    english = sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["English"]["id"],
        [{"class_id": world["class_id"], "room_id": place["room6"]["id"]}],
        day=TUE,
    )
    assert "No invigilator." in english["warnings"]
    assert "Nobody invigilates Room 6." in english["warnings"]


def test_assessments_link_and_follow_the_sitting(
    client, manager, world, exm_manager, place
):
    h = exm_manager["headers"]
    kind = types(client, h)["End of term exam"]
    tt = new_timetable(client, h, world, assessment_type_id=kind)
    maths_exam = new_assessment(
        client,
        h,
        world["cs"]["Mathematics"],
        world["term"],
        "End of term exam",
        "Maths exam",
    )
    maths = world["subjects"]["Mathematics"]["id"]
    # Linked on save: the class subject's one assessment of the type.
    p2 = sitting(
        client,
        h,
        tt["id"],
        maths,
        [{"class_id": world["class_id"]}],
        day=TUE,
        paper="Paper 2",
    )
    assert p2["classes"][0]["assessment"]["id"] == maths_exam["id"]
    p1 = sitting(
        client,
        h,
        tt["id"],
        maths,
        [{"class_id": world["class_id"]}],
        day=MON,
        paper="Paper 1",
    )
    assert p1["classes"][0]["assessment"]["id"] == maths_exam["id"]
    got = client.get(f"{E}/assessments/{maths_exam['id']}", headers=h).json()
    assert got["date"] == MON  # the earliest paper

    opts = client.get(
        f"{T}/{tt['id']}/class-options", headers=h, params={"subject_id": maths}
    ).json()
    assert {o["class_name"]: o["default_assessment_id"] for o in opts} == {
        "Primary 3A": maths_exam["id"],
        "Primary 3B": None,
    }

    sitting(
        client,
        h,
        tt["id"],
        maths,
        [{"class_id": place["p3b"]}],
        day=MON,
        start="11:00",
        end="12:00",
    )
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["English"]["id"],
        [{"class_id": world["class_id"]}],
        day="2026-03-18",
    )
    r = client.post(f"{T}/{tt['id']}/create-assessments", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 2, "linked": 2, "skipped": []}
    made = client.get(
        f"{E}/assessments",
        headers=h,
        params={"term_id": world["term"], "type_id": kind, "sort": "name"},
    ).json()["items"]
    assert {
        (a["school_class"]["name"], a["subject"]["name"], a["date"]) for a in made
    } == {
        ("Primary 3A", "Mathematics", MON),
        ("Primary 3B", "Mathematics", MON),
        ("Primary 3A", "English", "2026-03-18"),
    }
    assert get_tt(client, h, tt["id"])["warnings"] >= 0


def test_publish_puts_sittings_on_invigilators_calendars(
    client, db, school, world, exm_manager, maths_teacher, english_teacher, place
):
    from api.v1.calendar.models import CalendarEvent
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.school.models import SchTeacher

    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    r = client.post(f"{T}/{tt['id']}/publish", headers=h, json={})
    assert r.status_code == 409 and "no sittings" in r.json()["message"]

    # A teacher with no sign-in is listed as skipped.
    emp = Employee(
        company_id=school.id,
        employment_type=EmploymentType.full_time,
        first_name="Nana",
        last_name="Yeboah",
        employee_number=f"E{uuid.uuid4().hex[:6]}",
    )
    db.add(emp)
    db.flush()
    nana = SchTeacher(company_id=emp.company_id, employee_id=emp.id)
    db.add(nana)
    db.commit()

    maths = sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
        invigilators=[
            {"teacher_id": maths_teacher["teacher_id"]},
            {"teacher_id": english_teacher["teacher_id"]},
            {"teacher_id": str(nana.id)},
        ],
    )
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["English"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
        day=TUE,
        invigilators=[{"teacher_id": english_teacher["teacher_id"]}],
    )
    r = client.post(f"{T}/{tt['id']}/publish", headers=h, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["events_created"] == 2 and out["invigilators"] == 2
    assert out["skipped"] == [
        {"teacher": "Nana Yeboah", "reason": "Has no user account."}
    ]
    assert out["timetable"]["status"] == "published"

    def events():
        db.expire_all()
        return (
            db.query(CalendarEvent)
            .filter(CalendarEvent.res_model == "exm_sitting")
            .all()
        )

    found = events()
    assert len(found) == 2
    first = next(e for e in found if str(e.res_id) == maths["id"])
    assert {a.user_id for a in first.attendees} == {
        uuid.UUID(maths_teacher["id"]),
        uuid.UUID(english_teacher["id"]),
    }
    assert first.location == "Hall"
    assert first.title.startswith("Invigilation: Mathematics — Primary 3A")

    # Publishing again replaces, never doubles.
    client.post(f"{T}/{tt['id']}/publish", headers=h, json={})
    assert len(events()) == 2

    # A change takes that sitting off the calendars until published again.
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
        start="09:00",
        end="10:30",
        invigilators=[{"teacher_id": maths_teacher["teacher_id"]}],
        sitting_id=maths["id"],
        status=200,
    )
    assert len(events()) == 1
    assert get_tt(client, h, tt["id"])["needs_publish"] is True

    # A published timetable can't be deleted; back to draft needs a reason.
    assert client.delete(f"{T}/{tt['id']}", headers=h).status_code == 409
    r = client.post(f"{T}/{tt['id']}/to-draft", headers=h, json={"reason": " "})
    assert r.status_code == 422
    r = client.post(
        f"{T}/{tt['id']}/to-draft", headers=h, json={"reason": "Dates moved."}
    )
    assert r.status_code == 200 and r.json()["status"] == "draft"
    assert events() == []
    notes = thread(client, h, "exm_timetables", tt["id"])
    assert "Published: 2 sittings, 2 calendar events for 2 invigilators." in notes
    assert "Nana Yeboah (has no user account)" in notes
    assert "Sitting changed:" in notes
    assert (
        "Back to draft: Dates moved. Taken off the portal; 1 calendar event removed."
        in notes
    )
    assert client.delete(f"{T}/{tt['id']}", headers=h).status_code == 204


def test_publish_can_tell_families(client, db, world, exm_manager, place):
    from api.v1.portal.models import PortalAnnouncement

    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"]}, {"class_id": place["p3b"]}],
    )
    assert get_tt(client, h, tt["id"])["portal_on"] is True
    r = client.post(
        f"{T}/{tt['id']}/publish", headers=h, json={"announce": True, "title": "Exams"}
    )
    assert r.status_code == 422 and "message" in fields(r)
    r = client.post(
        f"{T}/{tt['id']}/publish",
        headers=h,
        json={
            "announce": True,
            "title": "End of term exams",
            "message": "Exams start on Monday.\n\nGood luck <all>!",
        },
    )
    assert r.status_code == 200, r.text
    note = "Announcement “End of term exams” posted to the families of 2 classes."
    assert r.json()["announcement_note"] == note
    assert note in thread(client, h, "exm_timetables", tt["id"])
    row = db.get(PortalAnnouncement, uuid.UUID(r.json()["announcement_id"]))
    assert row.status.value == "published"
    assert row.audience.value == "classes"
    assert {str(c.id) for c in row.classes} == {world["class_id"], place["p3b"]}
    assert row.for_guardians and row.for_students
    assert "&lt;all&gt;" in row.body


def test_a_closure_over_a_sitting_is_refused(client, manager, world, exm_manager):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"]}],
    )
    r = client.post(
        "/school/closures",
        headers=manager["headers"],
        json={"name": "Holiday", "start_date": "2026-03-13", "end_date": MON},
    )
    assert r.status_code == 409
    assert "Mathematics (End of term examinations) is on 16 Mar 2026" in r.text


def test_timetable_dates_keep_their_sittings(client, world, exm_manager):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"]}],
    )
    r = client.patch(f"{T}/{tt['id']}", headers=h, json={"start_date": "2026-03-17"})
    assert r.status_code == 422
    assert "would fall outside" in fields(r)["start_date"]
    r = client.patch(f"{T}/{tt['id']}", headers=h, json={"name": "Mock exams"})
    assert r.status_code == 200 and r.json()["name"] == "Mock exams"


def test_a_room_in_use_cannot_be_deleted(client, manager, world, exm_manager, place):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
    )
    mh = manager["headers"]
    r = client.delete(f"/school/rooms/{place['hall']['id']}", headers=mh)
    assert r.status_code == 409
    assert r.json()["message"] == (
        "Hall is used by 1 exam sitting and can't be deleted. Make it inactive instead."
    )
    r = client.post(
        "/school/rooms/bulk-delete",
        headers=mh,
        json={"ids": [place["hall"]["id"], place["room6"]["id"]]},
    )
    assert r.json()["deleted"] == 1 and r.json()["failed"][0]["label"] == "Hall"
    listed = client.get("/school/rooms", headers=mh).json()["items"]
    assert [(x["name"], x["used_by"]) for x in listed] == [("Hall", 1)]


def test_bulk_delete_keeps_published(client, world, exm_manager):
    h = exm_manager["headers"]
    draft = new_timetable(client, h, world)
    published = new_timetable(client, h, world, name="Mocks")
    sitting(
        client,
        h,
        published["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"]}],
    )
    assert (
        client.post(f"{T}/{published['id']}/publish", headers=h, json={}).status_code
        == 200
    )
    r = client.post(
        f"{T}/bulk-delete", headers=h, json={"ids": [draft["id"], published["id"]]}
    )
    assert r.json()["deleted"] == 1
    assert r.json()["failed"][0]["label"] == "Mocks"


@pytest.mark.parametrize("by", ["overview", "class", "room", "invigilator"])
def test_pdfs(client, world, exm_manager, maths_teacher, place, by):
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
        invigilators=[{"teacher_id": maths_teacher["teacher_id"]}],
    )
    r = client.get(f"{T}/{tt['id']}/pdf", headers=h, params={"by": by})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:4] == b"%PDF"


def test_pdf_prints_the_sitting_notes(client, world, exm_manager, place, monkeypatch):
    """A sitting's notes go under its paper, on every arrangement."""
    from api.v1.exams import timetable_controllers

    seen = []

    def fake_render(template, ctx):
        seen.append(ctx)
        return b"%PDF-1.7 fake"

    monkeypatch.setattr(timetable_controllers, "render_pdf", fake_render)
    h = exm_manager["headers"]
    tt = new_timetable(client, h, world)
    sitting(
        client,
        h,
        tt["id"],
        world["subjects"]["Mathematics"]["id"],
        [{"class_id": world["class_id"], "room_id": place["hall"]["id"]}],
        paper="Paper 1",
        notes="Bring a ruler.",
    )
    for by in ("overview", "class", "room"):
        r = client.get(f"{T}/{tt['id']}/pdf", headers=h, params={"by": by})
        assert r.status_code == 200, r.text
        row = seen[-1]["sections"][0]["rows"][0]
        assert {"text": "Mathematics Paper 1", "note": "Bring a ruler."} in row
