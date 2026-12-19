"""The School bundle a device keeps for working with no connection."""

import uuid

from .conftest import S, new_student, post
from .test_timetable import P1, put_grid, row, tt  # noqa: F401


def _bundle(client, headers, scope=None, status=200):
    params = {"scope": scope} if scope else {}
    r = client.get(f"{S}/offline/bundle", headers=headers, params=params)
    assert r.status_code == status, r.text
    return r.json()


def test_whole_school_bundle(client, db, manager, viewer, tt, setup):  # noqa: F811
    h = manager["headers"]
    kofi = new_student(
        client,
        h,
        first_name="Kofi",
        last_name="Mensah",
        class_id=tt["p3a"],
        admission_date="2025-09-01",
        medical_notes="Asthma",
    )
    ama = new_student(
        client,
        h,
        first_name="Ama",
        last_name="Adjei",
        class_id=tt["p3a"],
        admission_date="2025-09-01",
    )
    post(
        client,
        h,
        f"/students/{kofi['id']}/guardians",
        {
            "contact": {"name": "Yaa Mensah", "phone": "+233 24 000 0000"},
            "relationship_type": "mother",
        },
    )
    r = client.post(
        f"{S}/enrollments/{ama['current_class']['enrollment_id']}/move",
        headers=h,
        json={"target_class_id": tt["p3b"], "moved_on": "2026-01-12"},
    )
    assert r.status_code == 204, r.text
    post(
        client,
        h,
        "/closures",
        {"name": "Founders' Day", "start_date": "2026-02-02", "end_date": "2026-02-02"},
    )
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "ENG", 0, P1)])

    b = _bundle(client, viewer["headers"], "all")
    assert b["scope"] == "all" and b["today"] == "2026-01-15"
    assert b["time_zone"] == "Africa/Accra"
    assert b["year"]["name"] == "2025/26"
    assert [t["name"] for t in b["terms"]] == ["Term 1", "Term 2", "Term 3"]
    assert b["school_days"] == [0, 1, 2, 3, 4]
    assert b["closures"] == [
        {"name": "Founders' Day", "start_date": "2026-02-02", "end_date": "2026-02-02"}
    ]
    assert len(b["periods"]) == 4 and b["periods"][2]["is_break"] is True
    # Only this year's classes, none of them the viewer's.
    assert [(c["name"], c["mine"]) for c in b["classes"]] == [
        ("Primary 3A", False),
        ("Primary 3B", False),
    ]
    assert b["classes"][0]["room"] == "Room 12"
    assert b["classes"][0]["grade_level"] == "Primary 3"

    by_student = {}
    for e in b["enrollments"]:
        by_student.setdefault(e["student_id"], []).append(e)
    assert len(by_student[kofi["id"]]) == 1
    moved = sorted(by_student[ama["id"]], key=lambda e: e["enrolled_on"])
    assert [(e["class_id"], e["enrolled_on"], e["ended_on"]) for e in moved] == [
        (tt["p3a"], "2025-09-01", "2026-01-12"),
        (tt["p3b"], "2026-01-12", None),
    ]
    assert [s["full_name"] for s in b["students"]] == ["Ama Adjei", "Kofi Mensah"]
    k = b["students"][1]
    assert k["student_number"] == kofi["student_number"]
    assert k["medical_notes"] == "Asthma" and k["status"] == "active"
    assert k["guardians"] == [
        {
            "name": "Yaa Mensah",
            "relationship": "mother",
            "is_primary": True,
            "is_emergency_contact": k["guardians"][0]["is_emergency_contact"],
            "phone": "+233 24 000 0000",
            "mobile": None,
            "email": None,
        }
    ]
    assert b["timetable"] == [
        {
            "class_id": tt["p3a"],
            "term_id": tt["term2"],
            "weekday": 0,
            "period_id": tt["periods"][P1],
            "subject": "English",
            "teacher": "Efua Owusu",
            "room": "Room 12",
            "class_subject_id": tt["cs"]["p3a"]["ENG"],
            "teacher_id": tt["teachers"]["efua"],
            "teacher_name": "Efua Owusu",
            "is_elective": False,
        }
    ]
    assert b["electives"] == []


def test_my_classes_bundle(client, db, manager, viewer, tt):  # noqa: F811
    h = manager["headers"]
    new_student(client, h, class_id=tt["p3a"], admission_date="2025-09-01")
    new_student(client, h, class_id=tt["p3b"], admission_date="2025-09-01")
    # Not a teacher: nothing is theirs, and "mine" is the default.
    b = _bundle(client, viewer["headers"])
    assert b["scope"] == "mine" and b["classes"] == [] and b["students"] == []
    assert b["year"]["name"] == "2025/26" and len(b["terms"]) == 3

    # Kofi teaches Maths in 3A only; as class teacher of 3B he has both.
    tt["emps"]["kofi"].user_id = uuid.UUID(viewer["id"])
    db.commit()
    b = _bundle(client, viewer["headers"], "mine")
    assert [(c["name"], c["mine"]) for c in b["classes"]] == [("Primary 3A", True)]
    assert len(b["students"]) == 1 and len(b["enrollments"]) == 1
    r = client.patch(
        f"{S}/classes/{tt['p3b']}",
        headers=h,
        json={"class_teacher_id": tt["teachers"]["kofi"]},
    )
    assert r.status_code == 200, r.text
    b = _bundle(client, viewer["headers"], "mine")
    assert [c["name"] for c in b["classes"]] == ["Primary 3A", "Primary 3B"]
    everything = _bundle(client, viewer["headers"], "all")
    assert [c["mine"] for c in everything["classes"]] == [True, True]


def test_bundle_needs_school_read_and_a_known_scope(client, outsider, viewer, setup):
    _bundle(client, outsider["headers"], status=403)
    _bundle(client, viewer["headers"], "everyone", status=422)


def test_bundle_with_no_current_year(client, viewer):
    b = _bundle(client, viewer["headers"], "all")
    assert b["year"] is None and b["classes"] == [] and b["terms"] == []
