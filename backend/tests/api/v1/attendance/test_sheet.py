"""The sheet for a class and day, taking it, correcting it, and the rules."""

from .conftest import A, get_sheet, marks, new_student, post, save_sheet, thread

DAY = "2026-01-14"  # a Wednesday in Term 2


def _names(sheet):
    return [line["full_name"] for line in sheet["lines"]]


def test_new_sheet_lists_the_class_on_that_day(client, manager, teacher, p3a, p3b):
    h = manager["headers"]
    mover = new_student(
        client,
        h,
        first_name="Esi",
        last_name="Adjei",
        class_id=p3a["id"],
        admission_date="2025-09-01",
    )
    r = client.post(
        f"/school/enrollments/{mover['current_class']['enrollment_id']}/move",
        headers=h,
        json={"target_class_id": p3b["id"], "moved_on": "2026-01-12"},
    )
    assert r.status_code == 204, r.text
    leaver = new_student(
        client,
        h,
        first_name="Kwesi",
        last_name="Appiah",
        class_id=p3a["id"],
        admission_date="2025-09-01",
    )
    r = client.patch(
        f"/school/students/{leaver['id']}",
        headers=h,
        json={"status": "transferred", "left_on": "2026-01-12"},
    )
    assert r.status_code == 200, r.text
    late_joiner = new_student(
        client, h, first_name="Abena", last_name="Darko", admission_date="2026-01-13"
    )
    post(
        client,
        h,
        f"/classes/{p3a['id']}/enrollments",
        {"student_ids": [late_joiner["id"]], "enrolled_on": "2026-01-13"},
    )

    th = teacher["headers"]
    before = get_sheet(client, th, p3a["id"], "2026-01-09")
    assert _names(before) == [
        "Esi Adjei",
        "Kwesi Appiah",
        "Yaw Boateng",
        "Kofi Mensah",
        "Ama Owusu",
    ]
    sheet = get_sheet(client, th, p3a["id"], DAY)
    assert _names(sheet) == ["Yaw Boateng", "Abena Darko", "Kofi Mensah", "Ama Owusu"]
    assert sheet["exists"] is False and sheet["id"] is None
    assert sheet["can_take"] is True and sheet["why_not"] is None
    assert sheet["term"]["name"] == "Term 2" and sheet["weekday"] == "Wednesday"
    assert sheet["class_name"] == "Primary 3A"
    assert sheet["academic_year"]["name"] == "2025/26"
    assert {line["status"] for line in sheet["lines"]} == {"present"}
    assert not any(line["recorded"] for line in sheet["lines"])
    assert sheet["counts"]["total"] == 0
    first = sheet["lines"][0]
    assert first["student_number"] and first["in_class"] is True

    moved = get_sheet(client, th, p3b["id"], "2026-01-12")
    assert _names(moved) == ["Esi Adjei"], "the move day is in the new class"
    assert _names(get_sheet(client, th, p3b["id"], "2026-01-09")) == []


def test_days_a_register_cannot_be_taken(client, teacher, p3a):
    h = teacher["headers"]
    for day, why in (
        ("2026-01-10", "Saturday is not a school day."),
        ("2025-12-17", "17 Dec 2025 is not in a term of 2025/26."),
        ("2026-08-12", "12 Aug 2026 is in the future."),
        ("2026-01-16", "16 Jan 2026 is in the future."),
        ("2025-08-29", "29 Aug 2025 is not in a term of 2025/26."),
    ):
        sheet = get_sheet(client, h, p3a["id"], day)
        assert sheet["can_take"] is False and sheet["why_not"] == why, day
        r = client.put(
            f"{A}/sheet",
            headers=h,
            params={"class_id": p3a["id"], "date": day},
            json={"lines": marks(p3a["kids"])},
        )
        assert r.status_code == 422, day
        assert r.json()["details"]["fields"]["date"] == why
    assert get_sheet(client, h, p3a["id"], "2026-01-05")["can_take"] is True
    assert get_sheet(client, h, p3a["id"], "2025-12-15")["can_take"] is True, (
        "a term includes its last day"
    )


def test_a_class_with_nobody_in_it_cannot_take_a_register(client, teacher, p3b):
    sheet = get_sheet(client, teacher["headers"], p3b["id"], DAY)
    assert sheet["can_take"] is False
    assert sheet["why_not"] == "Primary 3B has no students on 14 Jan 2026."
    save_sheet(client, teacher["headers"], p3b["id"], DAY, [], status=422)


def test_taking_the_register_notes_the_counts(client, teacher, p3a):
    h = teacher["headers"]
    kids = p3a["kids"]
    sheet = save_sheet(
        client,
        h,
        p3a["id"],
        DAY,
        marks(
            kids,
            Ama={"status": "absent", "reason": "  Sick  "},
            Yaw={"status": "late", "minutes_late": 15, "reason": "   "},
        ),
        notes="  Rainy day  ",
    )
    assert sheet["exists"] is True and sheet["id"]
    assert sheet["counts"] == {
        "present": 1,
        "absent": 1,
        "late": 1,
        "excused": 0,
        "total": 3,
    }
    assert sheet["notes"] == "Rainy day"
    assert sheet["taken_by"]["id"] == teacher["id"] and sheet["taken_at"]
    by_name = {line["full_name"]: line for line in sheet["lines"]}
    assert by_name["Ama Owusu"]["reason"] == "Sick"
    assert by_name["Yaw Boateng"]["reason"] is None, "whitespace-only is empty"
    assert by_name["Yaw Boateng"]["minutes_late"] == 15
    assert all(line["recorded"] for line in sheet["lines"])

    trail = thread(client, h, "att_registers", sheet["id"])
    assert "Register taken: 1 present, 1 absent, 1 late." in trail
    assert "Notes: Rainy day" in trail

    again = get_sheet(client, h, p3a["id"], DAY)
    assert again["exists"] is True and again["id"] == sheet["id"]


def test_correcting_the_register_notes_each_change(client, teacher, att_manager, p3a):
    kids = p3a["kids"]
    sheet = save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(kids))
    h = att_manager["headers"]
    save_sheet(
        client,
        h,
        p3a["id"],
        DAY,
        marks(
            kids,
            Kofi={"status": "absent", "reason": "Sick"},
            Yaw={"status": "late", "minutes_late": 10},
        ),
        notes="Two out",
    )
    trail = thread(client, h, "att_registers", sheet["id"])
    assert "Register changed:" in trail
    assert "Kofi Mensah: Present → Absent (Sick)" in trail
    assert "Yaw Boateng: Present → Late (10 min)" in trail
    assert "Notes: — → Two out" in trail
    assert "Ama Owusu" not in trail, "unchanged students are not listed"

    again = get_sheet(client, h, p3a["id"], DAY)
    assert again["taken_by"]["id"] == teacher["id"], "who first took it stays"


def test_saving_without_changes_writes_no_note(client, teacher, p3a):
    h = teacher["headers"]
    lines = marks(p3a["kids"], Ama={"status": "excused", "reason": "Funeral"})
    sheet = save_sheet(client, h, p3a["id"], DAY, lines, notes="Calm")
    before = client.get(f"/chatter/att_registers/{sheet['id']}/messages", headers=h)
    save_sheet(client, h, p3a["id"], DAY, lines, notes=" Calm ")
    after = client.get(f"/chatter/att_registers/{sheet['id']}/messages", headers=h)
    assert len(_items(after.json())) == len(_items(before.json()))


def _items(body):
    return body["items"] if isinstance(body, dict) and "items" in body else body


def test_every_problem_with_the_lines_at_once(client, manager, teacher, p3a):
    stranger = new_student(
        client, manager["headers"], first_name="Efua", last_name="Asare"
    )
    kids = p3a["kids"]
    lines = [
        {"student_id": kids["Kofi"]["id"], "status": "present", "minutes_late": 5},
        {"student_id": stranger["id"], "status": "present"},
    ]
    r = client.put(
        f"{A}/sheet",
        headers=teacher["headers"],
        params={"class_id": p3a["id"], "date": DAY},
        json={"lines": lines},
    )
    assert r.status_code == 422
    fields = r.json()["details"]["fields"]
    assert fields["lines.0.minutes_late"] == (
        "Minutes late can only be given when the student is marked Late."
    )
    assert (
        fields["lines.1.student_id"]
        == "Efua Asare is not in Primary 3A on 14 Jan 2026."
    )
    assert fields["lines"] == "Missing from the register: Yaw Boateng, Ama Owusu."

    one_missing = marks(kids)[:2]
    r = client.put(
        f"{A}/sheet",
        headers=teacher["headers"],
        params={"class_id": p3a["id"], "date": DAY},
        json={"lines": one_missing + [dict(one_missing[0])]},
    )
    fields = r.json()["details"]["fields"]
    assert fields["lines.2.student_id"] == "This student is listed twice."
    assert fields["lines"] == "Yaw Boateng is missing from the register."


def test_minutes_late_has_bounds(client, teacher, p3a):
    for minutes in (-1, 601):
        r = client.put(
            f"{A}/sheet",
            headers=teacher["headers"],
            params={"class_id": p3a["id"], "date": DAY},
            json={
                "lines": marks(
                    p3a["kids"], Kofi={"status": "late", "minutes_late": minutes}
                )
            },
        )
        assert r.status_code == 422, minutes
        assert "lines.0.minutes_late" in r.json()["details"]["fields"]


def test_a_student_taken_off_the_class_drops_off_on_the_next_save(
    client, manager, teacher, p3a
):
    h = teacher["headers"]
    kids = p3a["kids"]
    sheet = save_sheet(client, h, p3a["id"], DAY, marks(kids, Ama="absent"))
    enrollment_id = kids["Ama"]["current_class"]["enrollment_id"]
    r = client.delete(
        f"/school/enrollments/{enrollment_id}", headers=manager["headers"]
    )
    assert r.status_code == 204, r.text

    shown = get_sheet(client, h, p3a["id"], DAY)
    assert [(ln["full_name"], ln["in_class"]) for ln in shown["lines"]] == [
        ("Yaw Boateng", True),
        ("Kofi Mensah", True),
        ("Ama Owusu", False),
    ]
    resent = [ln for ln in marks(kids) if ln["student_id"] != kids["Ama"]["id"]]
    saved = save_sheet(client, h, p3a["id"], DAY, resent)
    assert saved["counts"]["total"] == 2
    assert "Ama Owusu: removed (not in Primary 3A on 14 Jan 2026)" in thread(
        client, h, "att_registers", sheet["id"]
    )
