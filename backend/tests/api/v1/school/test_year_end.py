"""Year end: next year's classes, their timetables and the whole school's
promotion (``services/year_end.py``), and the electives a student carries."""

import pytest

from .conftest import S, make_user, new_student, post, thread

YE = f"{S}/year-end"


def _year(client, h, name, start, end, terms, current=False):
    return post(
        client,
        h,
        "/academic-years",
        {
            "name": name,
            "start_date": start,
            "end_date": end,
            "is_current": current,
            "terms": terms,
        },
    )


@pytest.fixture
def ye(client, manager, employee):
    """2025/26 (current, three terms) and 2026/27 (two terms); Primary 1–3
    (3 the last); this year's classes Primary 1A, Primary 2A, Primary 2B
    (Business programme) and Primary 3A, with subjects and teachers; one
    teacher is made inactive."""
    h = manager["headers"]
    this = _year(
        client,
        h,
        "2025/26",
        "2025-09-01",
        "2026-07-31",
        [
            {
                "name": "Term 1",
                "sequence": 1,
                "start_date": "2025-09-01",
                "end_date": "2025-12-15",
            },
            {
                "name": "Term 2",
                "sequence": 2,
                "start_date": "2026-01-05",
                "end_date": "2026-04-01",
            },
            {
                "name": "Term 3",
                "sequence": 3,
                "start_date": "2026-04-20",
                "end_date": "2026-07-31",
            },
        ],
        current=True,
    )
    nxt = _year(
        client,
        h,
        "2026/27",
        "2026-09-01",
        "2027-07-31",
        [
            {
                "name": "Term 1",
                "sequence": 1,
                "start_date": "2026-09-01",
                "end_date": "2026-12-15",
            },
            {
                "name": "Term 2",
                "sequence": 2,
                "start_date": "2027-01-05",
                "end_date": "2027-07-31",
            },
        ],
    )
    levels = {
        n: post(
            client, h, "/grade-levels", {"name": f"Primary {n}", "sequence": n * 10}
        )["id"]
        for n in (1, 2, 3)
    }
    teachers = {
        k: post(
            client, h, "/teachers", {"employee_id": str(employee(k, "Teacher").id)}
        )["id"]
        for k in ("Efua", "Kofi", "Gone")
    }
    business = post(client, h, "/programmes", {"name": "Business", "code": "BUS"})["id"]
    subjects = {
        code: post(
            client, h, "/subjects", {"name": name, "code": code, "is_core": core}
        )["id"]
        for code, name, core in (
            ("ENG", "English", True),
            ("MAT", "Maths", True),
            ("FRE", "French", False),
        )
    }

    def cls(name, level, **extra):
        return post(
            client,
            h,
            "/classes",
            {
                "name": name,
                "academic_year_id": this["id"],
                "grade_level_id": levels[level],
                **extra,
            },
        )["id"]

    classes = {
        "P1A": cls("Primary 1A", 1, class_teacher_id=teachers["Efua"], room="Room 1"),
        "P2A": cls("Primary 2A", 2, class_teacher_id=teachers["Gone"], capacity=40),
        "P2B": cls("Primary 2B", 2, programme_id=business),
        "P3A": cls("Primary 3A", 3),
    }
    r = client.put(
        f"{S}/classes/{classes['P2A']}/subjects",
        headers=h,
        json=[
            {
                "subject_id": subjects["ENG"],
                "teacher_id": teachers["Kofi"],
                "periods_per_week": 5,
            },
            {"subject_id": subjects["MAT"], "teacher_id": teachers["Gone"]},
            {"subject_id": subjects["FRE"], "teacher_id": teachers["Efua"]},
        ],
    )
    assert r.status_code == 200, r.text
    r = client.patch(
        f"{S}/teachers/{teachers['Gone']}", headers=h, json={"is_active": False}
    )
    assert r.status_code == 200, r.text
    return {
        "this": this,
        "next": nxt,
        "levels": levels,
        "teachers": teachers,
        "subjects": subjects,
        "classes": classes,
        "business": business,
    }


def _years(ye):
    return {"from_year_id": ye["this"]["id"], "to_year_id": ye["next"]["id"]}


def _copy_all(client, h, ye):
    r = client.post(
        f"{YE}/classes",
        headers=h,
        json={**_years(ye), "class_ids": list(ye["classes"].values())},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_classes_preview_and_copy(client, manager, ye):
    h = manager["headers"]
    r = client.get(f"{YE}/classes", headers=h, params=_years(ye))
    assert r.status_code == 200, r.text
    preview = {c["name"]: c for c in r.json()["classes"]}
    assert list(preview) == ["Primary 1A", "Primary 2A", "Primary 2B", "Primary 3A"]
    assert all(c["status"] == "create" for c in preview.values())
    notes = preview["Primary 2A"]["notes"]
    assert "Class teacher Gone Teacher is inactive: left off." in notes
    assert "Maths teacher Gone Teacher is inactive: no teacher." in notes

    out = _copy_all(client, h, ye)
    assert sorted(c["name"] for c in out["created"]) == [
        "Primary 1A",
        "Primary 2A",
        "Primary 2B",
        "Primary 3A",
    ]
    by_name = {c["name"]: c["class_id"] for c in out["created"]}

    p2a = client.get(f"{S}/classes/{by_name['Primary 2A']}", headers=h).json()
    assert p2a["academic_year"]["name"] == "2026/27"
    assert p2a["grade_level"]["name"] == "Primary 2"
    assert p2a["class_teacher"] is None
    assert p2a["capacity"] == 40
    subjects = {s["subject"]["name"]: s for s in p2a["subjects"]}
    assert set(subjects) == {"English", "Maths", "French"}
    assert subjects["English"]["teacher"]["name"] == "Kofi Teacher"
    assert subjects["English"]["periods_per_week"] == 5
    assert subjects["Maths"]["teacher"] is None
    p1a = client.get(f"{S}/classes/{by_name['Primary 1A']}", headers=h).json()
    assert p1a["class_teacher"]["name"] == "Efua Teacher" and p1a["room"] == "Room 1"
    p2b = client.get(f"{S}/classes/{by_name['Primary 2B']}", headers=h).json()
    assert p2b["programme"]["name"] == "Business"

    trail = thread(client, h, "sch_classes", by_name["Primary 2A"])
    assert "copied from Primary 2A (2025/26): 3 subjects." in trail
    assert "Class teacher Gone Teacher is inactive: left off." in trail

    # Running again skips what is there.
    again = _copy_all(client, h, ye)
    assert again["created"] == []
    assert {s["reason"] for s in again["skipped"]} == {"Already copied."}
    preview = client.get(f"{YE}/classes", headers=h, params=_years(ye)).json()
    assert {c["status"] for c in preview["classes"]} == {"exists"}


def test_a_name_already_used_next_year_is_skipped(client, manager, ye):
    h = manager["headers"]
    post(
        client,
        h,
        "/classes",
        {
            "name": "primary 3a",
            "academic_year_id": ye["next"]["id"],
            "grade_level_id": ye["levels"][3],
        },
    )
    out = _copy_all(client, h, ye)
    assert len(out["created"]) == 3
    assert out["skipped"] == [
        {
            "name": "Primary 3A",
            "reason": "Next year already has a class named primary 3a.",
        }
    ]


def test_year_checks_and_permissions(client, db, school, manager, registrar, ye):
    h = manager["headers"]
    backwards = {"from_year_id": ye["next"]["id"], "to_year_id": ye["this"]["id"]}
    r = client.get(f"{YE}/classes", headers=h, params=backwards)
    assert r.status_code == 422 and "must start after" in r.text
    for step in ("classes", "timetables", "promotion"):
        r = client.get(f"{YE}/{step}", headers=registrar["headers"], params=_years(ye))
        assert r.status_code == 403, step
    r = client.post(
        f"{YE}/classes",
        headers=registrar["headers"],
        json={**_years(ye), "class_ids": [ye["classes"]["P1A"]]},
    )
    assert r.status_code == 403
    # A class of another year can't be picked.
    other = post(
        client,
        h,
        "/classes",
        {
            "name": "Odd",
            "academic_year_id": ye["next"]["id"],
            "grade_level_id": ye["levels"][1],
        },
    )
    r = client.post(
        f"{YE}/classes", headers=h, json={**_years(ye), "class_ids": [other["id"]]}
    )
    assert r.status_code == 422


def _periods(client, h):
    out = {}
    for seq, (name, start, end) in enumerate(
        [("Period 1", "08:00", "08:40"), ("Period 2", "08:40", "09:20")], start=1
    ):
        out[name] = post(
            client,
            h,
            "/periods",
            {"name": name, "sequence": seq, "start_time": start, "end_time": end},
        )["id"]
    return out


def test_timetables_follow_the_copy(client, manager, ye):
    h = manager["headers"]
    periods = _periods(client, h)
    p2a = ye["classes"]["P2A"]
    view = client.get(f"{S}/classes/{p2a}", headers=h).json()
    cs = {s["subject"]["name"]: s["id"] for s in view["subjects"]}
    term3 = next(t["id"] for t in ye["this"]["terms"] if t["name"] == "Term 3")
    term1 = next(t["id"] for t in ye["this"]["terms"] if t["name"] == "Term 1")

    def grid(term, rows):
        r = client.put(
            f"{S}/classes/{p2a}/timetable",
            headers=h,
            params={"term_id": term},
            json=rows,
        )
        assert r.status_code == 200, r.text

    grid(
        term1,
        [
            {
                "weekday": 0,
                "period_id": periods["Period 1"],
                "class_subject_id": cs["English"],
            }
        ],
    )
    grid(
        term3,
        [
            {
                "weekday": 0,
                "period_id": periods["Period 1"],
                "class_subject_id": cs["English"],
            },
            {
                "weekday": 1,
                "period_id": periods["Period 2"],
                "class_subject_id": cs["French"],
            },
            # Given to Efua for this one lesson (not the subject's teacher).
            {
                "weekday": 2,
                "period_id": periods["Period 1"],
                "class_subject_id": cs["English"],
                "teacher_id": ye["teachers"]["Efua"],
            },
        ],
    )

    r = client.get(f"{YE}/timetables", headers=h, params=_years(ye))
    assert r.json()["classes"] == [], "nothing copied yet"
    out = _copy_all(client, h, ye)
    new_p2a = next(c["class_id"] for c in out["created"] if c["name"] == "Primary 2A")

    preview = client.get(f"{YE}/timetables", headers=h, params=_years(ye)).json()
    assert preview["term"] == "Term 1"
    items = {c["name"]: c for c in preview["classes"]}
    assert items["Primary 2A"]["status"] == "copy"
    assert items["Primary 2A"]["source_term"] == "Term 3"
    assert items["Primary 2A"]["lessons"] == 3
    assert items["Primary 1A"]["status"] == "skip"

    copies = [c["class_id"] for c in preview["classes"]]
    r = client.post(
        f"{YE}/timetables", headers=h, json={**_years(ye), "class_ids": copies}
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["copied"] == [
        {"class_id": new_p2a, "name": "Primary 2A", "lessons": 3}
    ]
    assert {s["name"] for s in result["skipped"]} == {
        "Primary 1A",
        "Primary 2B",
        "Primary 3A",
    }

    next_term1 = preview["term_id"]
    r = client.get(
        f"{S}/timetable", headers=h, params={"term_id": next_term1, "class_id": new_p2a}
    )
    lessons = {
        (s["weekday"], s["subject_name"], s["teacher_name"]) for s in r.json()["slots"]
    }
    assert lessons == {
        (0, "English", "Kofi Teacher"),
        (1, "French", "Efua Teacher"),
        (2, "English", "Efua Teacher"),
    }
    trail = thread(client, h, "sch_classes", new_p2a)
    assert (
        "Timetable for Term 1 copied from Primary 2A (Term 3, 2025/26): 3 lessons."
        in trail
    )

    again = client.post(
        f"{YE}/timetables", headers=h, json={**_years(ye), "class_ids": [new_p2a]}
    ).json()
    assert again["copied"] == []
    assert again["skipped"][0]["reason"] == "Already has a timetable for Term 1."


def _enrol(client, h, class_id, n, **names):
    return [
        new_student(
            client,
            h,
            first_name=f"Kid{i}",
            admission_date="2025-09-01",
            class_id=class_id,
        )["id"]
        for i in range(n)
    ]


def test_promotion_preview_defaults(client, manager, ye):
    h = manager["headers"]
    for key in ("P1A", "P2A", "P2B", "P3A"):
        _enrol(client, h, ye["classes"][key], 1)
    out = _copy_all(client, h, ye)
    new = {c["name"]: c["class_id"] for c in out["created"]}

    r = client.get(f"{YE}/promotion", headers=h, params=_years(ye))
    assert r.status_code == 200, r.text
    preview = r.json()
    classes = {c["name"]: c for c in preview["classes"]}
    assert classes["Primary 1A"]["action"] == "promote"
    assert classes["Primary 1A"]["target_class_id"] == new["Primary 2A"]
    assert classes["Primary 1A"]["repeat_class_id"] == new["Primary 1A"]
    assert classes["Primary 2A"]["target_class_id"] == new["Primary 3A"]
    # Primary 2B → "Primary 3B" doesn't exist; the only Primary 3 class has no
    # programme while 2B is Business, but it is the only one, so it is picked.
    assert classes["Primary 2B"]["target_class_id"] == new["Primary 3A"]
    assert classes["Primary 3A"]["action"] == "complete"
    assert classes["Primary 3A"]["next_grade_level"] is None
    assert {t["name"] for t in preview["targets"]} == set(new)


def test_promotion_note_says_what_to_do(client, manager, ye):
    """Copying fixes a missing class only when this year has one at that level."""
    h = manager["headers"]
    post(client, h, "/grade-levels", {"name": "Primary 4", "sequence": 40})
    for key in ("P1A", "P3A"):
        _enrol(client, h, ye["classes"][key], 1)

    def notes():
        r = client.get(f"{YE}/promotion", headers=h, params=_years(ye))
        assert r.status_code == 200, r.text
        return {c["name"]: c["note"] for c in r.json()["classes"]}

    before = notes()
    assert before["Primary 1A"].endswith(
        "no Primary 2 class yet: copy the classes first."
    )
    assert before["Primary 3A"].endswith(
        "no Primary 4 class: add one in Classes, or pick another outcome."
    )
    _copy_all(client, h, ye)
    after = notes()
    assert after["Primary 1A"] is None
    assert after["Primary 3A"] == before["Primary 3A"]


def test_promote_the_school(client, db, manager, ye):
    h = manager["headers"]
    p1 = _enrol(client, h, ye["classes"]["P1A"], 3)
    p2 = _enrol(client, h, ye["classes"]["P2A"], 2)
    p3 = _enrol(client, h, ye["classes"]["P3A"], 2)
    # Kid0 of Primary 2A takes French.
    french_cs = next(
        s["id"]
        for s in client.get(f"{S}/classes/{ye['classes']['P2A']}", headers=h).json()[
            "subjects"
        ]
        if s["subject"]["name"] == "French"
    )
    r = client.put(
        f"{S}/classes/{ye['classes']['P2A']}/electives/{french_cs}",
        headers=h,
        json={"student_ids": [p2[0]]},
    )
    assert r.status_code == 200, r.text
    new = {c["name"]: c["class_id"] for c in _copy_all(client, h, ye)["created"]}

    moves = [
        {
            "student_id": p1[0],
            "class_id": ye["classes"]["P1A"],
            "action": "promote",
            "target_class_id": new["Primary 2A"],
        },
        {
            "student_id": p1[1],
            "class_id": ye["classes"]["P1A"],
            "action": "repeat",
            "target_class_id": new["Primary 1A"],
        },
        # p1[2] is left as is.
        {
            "student_id": p2[0],
            "class_id": ye["classes"]["P2A"],
            "action": "promote",
            "target_class_id": new["Primary 3A"],
        },
        {
            "student_id": p2[1],
            "class_id": ye["classes"]["P2A"],
            "action": "promote",
            "target_class_id": new["Primary 2A"],
        },
        {"student_id": p3[0], "class_id": ye["classes"]["P3A"], "action": "complete"},
        {
            "student_id": p3[1],
            "class_id": ye["classes"]["P3A"],
            "action": "promote",
            "target_class_id": None,
        },
    ]
    r = client.post(f"{YE}/promotion", headers=h, json={**_years(ye), "moves": moves})
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["moved"] == 4
    reasons = {f["id"]: f["reason"] for f in result["failed"]}
    assert "higher grade level" in reasons[p2[1]], (
        "Primary 2 → Primary 2 is not a promotion"
    )
    assert reasons[p3[1]] == "Pick the class they go to."

    def classes_of(sid):
        return {
            (e["class_name"], e["academic_year"], e["status"])
            for e in client.get(f"{S}/students/{sid}", headers=h).json()["enrollments"]
        }

    assert ("Primary 2A", "2026/27", "active") in classes_of(p1[0])
    assert ("Primary 1A", "2025/26", "promoted") in classes_of(p1[0])
    assert ("Primary 1A", "2026/27", "active") in classes_of(p1[1])
    assert ("Primary 1A", "2025/26", "repeated") in classes_of(p1[1])
    assert classes_of(p1[2]) == {("Primary 1A", "2025/26", "active")}
    graduate = client.get(f"{S}/students/{p3[0]}", headers=h).json()
    assert graduate["status"] == "graduated"

    # Kid0 keeps French in next year's Primary 3A? Primary 3A doesn't teach
    # French, so nothing is carried; the note says only "Promoted".
    trail = thread(client, h, "sch_students", p2[0])
    assert "Promoted from Primary 2A to Primary 3A (2026/27)." in trail
    assert "Electives carried" not in trail
    trail = thread(client, h, "sch_classes", ye["classes"]["P1A"])
    assert "Promoted to Primary 2A (2026/27): 1 student." in trail
    assert "Repeating to Primary 1A (2026/27): 1 student." in trail


def test_electives_carry_on_repeat_and_class_promote(client, manager, ye):
    h = manager["headers"]
    kid, other = _enrol(client, h, ye["classes"]["P2A"], 2)
    french_cs = next(
        s["id"]
        for s in client.get(f"{S}/classes/{ye['classes']['P2A']}", headers=h).json()[
            "subjects"
        ]
        if s["subject"]["name"] == "French"
    )
    client.put(
        f"{S}/classes/{ye['classes']['P2A']}/electives/{french_cs}",
        headers=h,
        json={"student_ids": [kid]},
    )
    new = {c["name"]: c["class_id"] for c in _copy_all(client, h, ye)["created"]}
    # The class page's Promote (repeat) carries the elective too.
    r = client.post(
        f"{S}/classes/{ye['classes']['P2A']}/promote",
        headers=h,
        json={
            "action": "repeat",
            "student_ids": [kid, other],
            "target_class_id": new["Primary 2A"],
        },
    )
    assert r.status_code == 200 and r.json()["moved"] == 2, r.text
    electives = client.get(
        f"{S}/classes/{new['Primary 2A']}/electives", headers=h
    ).json()
    french = next(e for e in electives if e["subject"]["name"] == "French")
    assert [s["id"] for s in french["students"]] == [kid]
    assert "Electives carried: French." in thread(client, h, "sch_students", kid)


def test_a_full_class_refuses_its_group_only(client, manager, ye):
    h = manager["headers"]
    p1 = _enrol(client, h, ye["classes"]["P1A"], 2)
    p2 = _enrol(client, h, ye["classes"]["P2A"], 1)
    new = {c["name"]: c["class_id"] for c in _copy_all(client, h, ye)["created"]}
    r = client.patch(
        f"{S}/classes/{new['Primary 2A']}", headers=h, json={"capacity": 1}
    )
    assert r.status_code == 200, r.text
    moves = [
        {
            "student_id": sid,
            "class_id": ye["classes"]["P1A"],
            "action": "promote",
            "target_class_id": new["Primary 2A"],
        }
        for sid in p1
    ] + [
        {
            "student_id": p2[0],
            "class_id": ye["classes"]["P2A"],
            "action": "promote",
            "target_class_id": new["Primary 3A"],
        }
    ]
    result = client.post(
        f"{YE}/promotion", headers=h, json={**_years(ye), "moves": moves}
    ).json()
    assert result["moved"] == 1
    assert {f["id"] for f in result["failed"]} == set(p1)
    assert all("is full" in f["reason"] for f in result["failed"])


def test_viewer_cannot_promote_the_school(client, db, school, ye):
    viewer = make_user(db, school, "School Viewer")
    r = client.post(
        f"{YE}/promotion",
        headers=viewer["headers"],
        json={
            **_years(ye),
            "moves": [
                {
                    "student_id": ye["this"]["id"],
                    "class_id": ye["classes"]["P1A"],
                    "action": "complete",
                }
            ],
        },
    )
    assert r.status_code == 403


def test_doubles_and_rooms_follow_the_copy(client, manager, ye):
    """Phase 14: a class subject's double periods and room go with the copied
    class."""
    h = manager["headers"]
    p2a = ye["classes"]["P2A"]
    view = client.get(f"{S}/classes/{p2a}", headers=h).json()
    rows = []
    for s in view["subjects"]:
        row = {
            "subject_id": s["subject"]["id"],
            "teacher_id": s["teacher"]["id"] if s["teacher"] else None,
            "periods_per_week": s["periods_per_week"],
        }
        if s["subject"]["name"] == "English":
            row.update(double_periods=2, room="Science Lab")
        rows.append(row)
    r = client.put(f"{S}/classes/{p2a}/subjects", headers=h, json=rows)
    assert r.status_code == 200, r.text

    out = _copy_all(client, h, ye)
    copy_id = next(c["class_id"] for c in out["created"] if c["name"] == "Primary 2A")
    copy = client.get(f"{S}/classes/{copy_id}", headers=h).json()
    english = next(s for s in copy["subjects"] if s["subject"]["name"] == "English")
    assert (english["double_periods"], english["room"]) == (2, "Science Lab")
