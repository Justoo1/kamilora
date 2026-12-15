"""Two people on one register, and registers taken with no connection."""

from .conftest import A, get_sheet, marks, new_student, post, save_sheet, thread

DAY = "2026-01-14"  # a Wednesday in Term 2


def _put(client, headers, class_id, day, body, status=200):
    r = client.put(
        f"{A}/sheet",
        headers=headers,
        params={"class_id": class_id, "date": day},
        json=body,
    )
    assert r.status_code == status, r.text
    return r.json()


def _base(sheet):
    return {"base_exists": sheet["exists"], "base_updated_at": sheet["updated_at"]}


def test_second_person_to_take_a_new_register_is_told(
    client, teacher, att_manager, p3a
):
    kids = p3a["kids"]
    mine = get_sheet(client, teacher["headers"], p3a["id"], DAY)
    theirs = get_sheet(client, att_manager["headers"], p3a["id"], DAY)
    assert mine["exists"] is False

    _put(
        client,
        att_manager["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Kofi="absent"), **_base(theirs)},
    )
    r = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Ama="late"), **_base(mine)},
        status=409,
    )
    assert r["code"] == "register_changed"
    assert (
        "has already taken the register for Primary 3A on 14 Jan 2026" in (r["message"])
    )
    server = r["details"]["sheet"]
    assert server["exists"] is True
    by_name = {ln["full_name"]: ln["status"] for ln in server["lines"]}
    assert by_name == {
        "Yaw Boateng": "present",
        "Kofi Mensah": "absent",
        "Ama Owusu": "present",
    }
    # Nothing of the refused save was written.
    now = get_sheet(client, teacher["headers"], p3a["id"], DAY)
    assert {ln["full_name"]: ln["status"] for ln in now["lines"]} == by_name

    # Sent again from the server's copy, it saves.
    saved = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Kofi="absent", Ama="late"), **_base(server)},
    )
    assert saved["counts"]["late"] == 1 and saved["counts"]["absent"] == 1


def test_a_changed_mark_moves_the_register_on(client, teacher, att_manager, p3a):
    kids = p3a["kids"]
    first = save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(kids))
    # Only a line changes: the register must still count as changed.
    second = _put(
        client,
        att_manager["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Yaw="excused"), **_base(first)},
    )
    assert second["updated_at"] != first["updated_at"]
    r = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Kofi="late"), **_base(first)},
        status=409,
    )
    assert r["code"] == "register_changed"
    assert "was saved by someone else while you were working on it" in r["message"]

    # Saving the same marks again changes nothing, so the base stays good.
    same = _put(
        client,
        att_manager["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids, Yaw="excused"), **_base(second)},
    )
    assert same["updated_at"] == second["updated_at"]


def test_register_deleted_meanwhile(client, teacher, att_manager, p3a):
    kids = p3a["kids"]
    first = save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(kids))
    r = client.delete(f"{A}/registers/{first['id']}", headers=att_manager["headers"])
    assert r.status_code == 204, r.text
    r = _put(
        client,
        att_manager["headers"],
        p3a["id"],
        DAY,
        {"lines": marks(kids), **_base(first)},
        status=409,
    )
    assert r["code"] == "register_changed" and "was deleted" in r["message"]
    assert r["details"]["sheet"]["exists"] is False


def test_without_a_base_nothing_is_compared(client, teacher, att_manager, p3a):
    kids = p3a["kids"]
    save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(kids))
    save_sheet(client, att_manager["headers"], p3a["id"], DAY, marks(kids, Ama="late"))
    saved = save_sheet(
        client, teacher["headers"], p3a["id"], DAY, marks(kids, Kofi="absent")
    )
    assert saved["counts"]["absent"] == 1 and saved["counts"]["late"] == 0


def test_offline_register_is_noted_and_keeps_its_time(client, teacher, p3a):
    kids = p3a["kids"]
    saved = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {
            "lines": marks(kids, Kofi="absent"),
            "base_exists": False,
            "recorded_at": "2026-01-14T08:05:00Z",
        },
    )
    assert saved["exists"] is True and saved["dropped"] == []
    assert saved["taken_at"].startswith("2026-01-14T08:05:00")
    notes = thread(client, teacher["headers"], "att_registers", saved["id"])
    assert "Register taken with no connection on 14 Jan 2026 at" in notes
    assert "and sent when the device was back online" in notes

    again = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {
            "lines": marks(kids, Kofi="late"),
            **_base(saved),
            "recorded_at": "2026-01-14T09:00:00Z",
        },
    )
    notes = thread(client, teacher["headers"], "att_registers", again["id"])
    assert "Register changed (taken with no connection on 14 Jan 2026 at" in notes
    assert "Kofi Mensah: Absent → Late" in notes


def test_offline_time_is_never_in_the_future(client, teacher, p3a):
    saved = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {
            "lines": marks(p3a["kids"]),
            "base_exists": False,
            "recorded_at": "2099-01-01T00:00:00Z",
        },
    )
    assert not saved["taken_at"].startswith("2099")


def test_offline_register_drops_students_who_left(client, manager, teacher, p3a, p3b):
    kids = p3a["kids"]
    h = manager["headers"]
    r = client.post(
        f"/school/enrollments/{kids['Yaw']['current_class']['enrollment_id']}/move",
        headers=h,
        json={"target_class_id": p3b["id"], "moved_on": "2026-01-12"},
    )
    assert r.status_code == 204, r.text

    # Online, a mark for a student no longer in the class is refused.
    save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(kids), status=422)
    # From a device that was offline, it is left out and named.
    saved = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {
            "lines": marks(kids, Kofi="absent"),
            "base_exists": False,
            "recorded_at": "2026-01-14T08:05:00Z",
        },
    )
    assert saved["dropped"] == ["Yaw Boateng"]
    assert sorted(ln["full_name"] for ln in saved["lines"]) == [
        "Ama Owusu",
        "Kofi Mensah",
    ]


def test_offline_register_missing_a_new_student_is_sent_back(
    client, manager, teacher, p3a
):
    kids = p3a["kids"]
    joiner = new_student(
        client,
        manager["headers"],
        first_name="Abena",
        last_name="Darko",
        admission_date="2026-01-13",
    )
    post(
        client,
        manager["headers"],
        f"/classes/{p3a['id']}/enrollments",
        {"student_ids": [joiner["id"]], "enrolled_on": "2026-01-13"},
    )
    r = _put(
        client,
        teacher["headers"],
        p3a["id"],
        DAY,
        {
            "lines": marks(kids),
            "base_exists": False,
            "recorded_at": "2026-01-14T08:05:00Z",
        },
        status=409,
    )
    assert r["code"] == "roster_changed"
    assert "Not marked yet: Abena Darko." in r["message"]
    assert r["details"]["missing"] == [
        {"student_id": joiner["id"], "full_name": "Abena Darko"}
    ]
    assert len(r["details"]["sheet"]["lines"]) == 4
    assert get_sheet(client, teacher["headers"], p3a["id"], DAY)["exists"] is False
