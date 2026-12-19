"""Attendance by lesson (Phase 13): settings, the lesson sheet, who may take
it, the day register worked out from the lessons, skipped-lesson emails,
the lists and reports, the closure check and the offline bundle.

"Today" is the pinned Thursday, 15 Jan 2026, in Term 2 (conftest). Primary
3A has three lessons on Thursdays: Period 1 Mathematics (Kofi Mensah, the
teacher with no sign-in), Period 2 English and Period 3 French (an elective
Ama takes), both taught by Efua Sarpong, the Attendance User ``efua``.
"""

from unittest.mock import patch

import pytest

from api.v1.attendance.models import AttLessonRegister, AttRegister
from api.v1.attendance.services import notices
from api.v1.company.models import EmailNotificationSetting
from core.email_settings import ATTENDANCE_ABSENCE_NOTICES, ATTENDANCE_SKIPPED_LESSONS

from .conftest import A, get_sheet, make_att_user, marks, post, save_sheet, thread

TODAY = "2026-01-15"
LAST_THURSDAY = "2026-01-08"
THURSDAY = 3


@pytest.fixture
def efua(db, school):
    return make_att_user(db, school, "Attendance User", teacher_of="Efua Sarpong")


@pytest.fixture
def world(client, db, school, manager, setup, p3a, efua, att_manager):
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.school.models import SchTeacher

    h = manager["headers"]
    kofi_teacher = Employee(
        company_id=school.id,
        first_name="Kofi",
        last_name="Mensah",
        employment_type=EmploymentType.full_time,
        employee_number="EKOFI1",
    )
    db.add(kofi_teacher)
    db.flush()
    kofi_t = SchTeacher(company_id=school.id, employee_id=kofi_teacher.id)
    db.add(kofi_t)
    db.commit()

    periods = {}
    for seq, (name, start, end, brk) in enumerate(
        [
            ("Period 1", "08:00", "08:40", False),
            ("Period 2", "08:40", "09:20", False),
            ("Break", "09:20", "09:40", True),
            ("Period 3", "09:40", "10:20", False),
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
    subjects = {
        name: post(
            client,
            h,
            "/subjects",
            {"name": name, "code": code, "is_core": core},
        )["id"]
        for name, code, core in (
            ("Mathematics", "MATH", True),
            ("English", "ENG", True),
            ("French", "FRE", False),
        )
    }
    r = client.put(
        f"/school/classes/{p3a['id']}/subjects",
        headers=h,
        json=[
            {"subject_id": subjects["Mathematics"], "teacher_id": str(kofi_t.id)},
            {"subject_id": subjects["English"], "teacher_id": efua["teacher_id"]},
            {"subject_id": subjects["French"], "teacher_id": efua["teacher_id"]},
        ],
    )
    assert r.status_code == 200, r.text
    cs = {row["subject"]["name"]: row["id"] for row in r.json()["subjects"]}
    kids = p3a["kids"]
    r = client.put(
        f"/school/classes/{p3a['id']}/electives/{cs['French']}",
        headers=h,
        json={"student_ids": [kids["Ama"]["id"]]},
    )
    assert r.status_code == 200, r.text
    terms = {t["name"]: t["id"] for t in setup["this_year"]["terms"]}
    r = client.put(
        f"/school/classes/{p3a['id']}/timetable",
        headers=h,
        params={"term_id": terms["Term 2"]},
        json=[
            {
                "weekday": THURSDAY,
                "period_id": periods["Period 1"],
                "class_subject_id": cs["Mathematics"],
            },
            {
                "weekday": THURSDAY,
                "period_id": periods["Period 2"],
                "class_subject_id": cs["English"],
            },
            {
                "weekday": THURSDAY,
                "period_id": periods["Period 3"],
                "class_subject_id": cs["French"],
            },
        ],
    )
    assert r.status_code == 200, r.text
    return {
        "class_id": p3a["id"],
        "kids": kids,
        "periods": periods,
        "cs": cs,
        "terms": terms,
        "term": terms["Term 2"],
        "kofi_teacher_id": str(kofi_t.id),
    }


def set_mode(client, headers, mode, status=200):
    r = client.put(f"{A}/settings", headers=headers, json={"mode": mode})
    assert r.status_code == status, r.text
    return r.json()


def lesson_sheet(client, headers, world, period, day=TODAY, status=200):
    r = client.get(
        f"{A}/lesson-sheet",
        headers=headers,
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"][period],
            "date": day,
        },
    )
    assert r.status_code == status, r.text
    return r.json()


def save_lesson(client, headers, world, period, lines, day=TODAY, status=200, **extra):
    r = client.put(
        f"{A}/lesson-sheet",
        headers=headers,
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"][period],
            "date": day,
        },
        json={"lines": lines, **extra},
    )
    assert r.status_code == status, r.text
    return r.json()


def lesson_marks(world, period, **statuses):
    kids = world["kids"]
    if period == "Period 3":
        kids = {"Ama": kids["Ama"]}
    return marks(kids, **statuses)


def _day_line(sheet, kid):
    return next(ln for ln in sheet["lines"] if ln["student_id"] == kid["id"])


# ── Settings ──────────────────────────────────────────────────────────────────


def test_settings_default_and_who_changes_them(
    client, db, school, world, att_manager, efua, att_viewer
):
    r = client.get(f"{A}/settings", headers=att_viewer["headers"])
    assert r.status_code == 200 and r.json()["mode"] == "daily"
    set_mode(client, efua["headers"], "lesson", status=403)
    out = set_mode(client, att_manager["headers"], "lesson")
    assert out["mode"] == "lesson"
    history = thread(client, att_manager["headers"], "att_settings", out["id"])
    assert "By lesson" in history


def test_daily_mode_takes_no_lesson_register(client, world, att_manager):
    sheet = lesson_sheet(client, att_manager["headers"], world, "Period 2")
    assert sheet["mode"] == "daily" and sheet["can_take"] is False
    assert "once a day" in sheet["why_not"]
    r = client.put(
        f"{A}/lesson-sheet",
        headers=att_manager["headers"],
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"]["Period 2"],
            "date": TODAY,
        },
        json={"lines": lesson_marks(world, "Period 2")},
    )
    assert r.status_code == 409 and "once a day" in r.text


# ── The day's lessons and the sheet ──────────────────────────────────────────


def test_the_days_lessons(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    day = client.get(f"{A}/lessons", headers=efua["headers"], params={"date": TODAY})
    assert day.status_code == 200, day.text
    body = day.json()
    assert body["is_school_day"] and body["has_mine"]
    assert body["lessons_total"] == 3 and body["lessons_taken"] == 0
    rows = [(r["period"]["name"], r["subject"], r["mine"]) for r in body["items"]]
    assert rows == [
        ("Period 1", "Mathematics", False),
        ("Period 2", "English", True),
        ("Period 3", "French", True),
    ]
    teachers = [r["teacher"]["name"] for r in body["items"]]
    assert teachers == ["Kofi Mensah", "Efua Sarpong", "Efua Sarpong"]

    mine = client.get(
        f"{A}/lessons", headers=efua["headers"], params={"date": TODAY, "mine": True}
    ).json()
    assert [r["subject"] for r in mine["items"]] == ["English", "French"]
    found = client.get(
        f"{A}/lessons",
        headers=efua["headers"],
        params={"date": TODAY, "q": "fren", "sort": "-subject"},
    ).json()
    assert [r["subject"] for r in found["items"]] == ["French"]
    # A Friday has no lessons; a Saturday is not a school day.
    friday = client.get(
        f"{A}/lessons", headers=efua["headers"], params={"date": "2026-01-09"}
    ).json()
    assert friday["items"] == [] and friday["is_school_day"]
    saturday = client.get(
        f"{A}/lessons", headers=efua["headers"], params={"date": "2026-01-10"}
    ).json()
    assert not saturday["is_school_day"] and "not a school day" in saturday["why_not"]


def test_an_elective_lists_only_who_takes_it(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    french = lesson_sheet(client, efua["headers"], world, "Period 3")
    assert french["is_elective"] and french["subject"] == "French"
    assert [ln["full_name"] for ln in french["lines"]] == ["Ama Owusu"]
    assert french["may_take"] and french["can_take"]
    english = lesson_sheet(client, efua["headers"], world, "Period 2")
    assert len(english["lines"]) == 3
    # Kofi doesn't take French.
    r = client.put(
        f"{A}/lesson-sheet",
        headers=efua["headers"],
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"]["Period 3"],
            "date": TODAY,
        },
        json={"lines": marks(world["kids"])},
    )
    assert r.status_code == 422
    assert "Kofi Mensah doesn't take French in Primary 3A." in r.text


def test_no_lesson_in_a_period_is_404(client, world, att_manager):
    set_mode(client, att_manager["headers"], "lesson")
    lesson_sheet(client, att_manager["headers"], world, "Break", status=404)
    lesson_sheet(
        client, att_manager["headers"], world, "Period 1", day="2026-01-09", status=404
    )


def test_a_teacher_takes_only_their_own_lessons(
    client, world, att_manager, efua, att_viewer
):
    set_mode(client, att_manager["headers"], "lesson")
    maths = lesson_sheet(client, efua["headers"], world, "Period 1")
    assert maths["may_take"] is False
    assert maths["why_not_mine"] == (
        "You can only take the register of the lessons you teach."
    )
    r = client.put(
        f"{A}/lesson-sheet",
        headers=efua["headers"],
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"]["Period 1"],
            "date": TODAY,
        },
        json={"lines": lesson_marks(world, "Period 1")},
    )
    assert r.status_code == 403 and "lessons you teach" in r.text
    # A viewer reads it but can't take it.
    r = client.put(
        f"{A}/lesson-sheet",
        headers=att_viewer["headers"],
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"]["Period 2"],
            "date": TODAY,
        },
        json={"lines": lesson_marks(world, "Period 2")},
    )
    assert r.status_code == 403
    # The manager takes any lesson.
    saved = save_lesson(
        client,
        att_manager["headers"],
        world,
        "Period 1",
        lesson_marks(world, "Period 1"),
    )
    assert saved["exists"] and saved["teacher"]["name"] == "Kofi Mensah"


def test_taking_and_correcting_a_lesson_register(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    h = efua["headers"]
    sheet = save_lesson(
        client,
        h,
        world,
        "Period 2",
        lesson_marks(
            world, "Period 2", Kofi="absent", Yaw={"status": "late", "minutes_late": 5}
        ),
        notes="Fire drill",
    )
    assert sheet["counts"] == {
        "present": 1,
        "absent": 1,
        "late": 1,
        "excused": 0,
        "total": 3,
    }
    assert sheet["notes"] == "Fire drill"
    first = sheet["updated_at"]
    # Someone else's base is refused with the register as it is now.
    r = client.put(
        f"{A}/lesson-sheet",
        headers=h,
        params={
            "class_id": world["class_id"],
            "period_id": world["periods"]["Period 2"],
            "date": TODAY,
        },
        json={"lines": lesson_marks(world, "Period 2"), "base_exists": False},
    )
    assert r.status_code == 409 and r.json()["code"] == "register_changed"
    corrected = save_lesson(
        client,
        h,
        world,
        "Period 2",
        lesson_marks(world, "Period 2"),
        base_exists=True,
        base_updated_at=first,
    )
    assert corrected["counts"]["present"] == 3
    history = thread(client, h, "att_lesson_registers", corrected["id"])
    text = history
    assert "Register taken: 1 present, 1 absent, 1 late." in text
    assert "Kofi Mensah: Absent → Present" in text
    assert "Yaw Boateng: Late (5 min) → Present" in text


# ── By lesson: the day's mark ────────────────────────────────────────────────


def test_the_day_register_comes_from_the_first_lesson(
    client, db, school, world, att_manager, efua
):
    set_mode(client, att_manager["headers"], "lesson")
    kids = world["kids"]
    # English (Period 2) first: Kofi absent.
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
    )
    day = get_sheet(client, att_manager["headers"], world["class_id"], TODAY)
    assert day["exists"] and day["from_lessons"] and day["can_take"] is False
    assert _day_line(day, kids["Kofi"])["status"] == "absent"
    # Maths is Period 1, so it sets the day once taken: Kofi came to it.
    save_lesson(
        client,
        att_manager["headers"],
        world,
        "Period 1",
        lesson_marks(world, "Period 1", Yaw="excused"),
    )
    day = get_sheet(client, att_manager["headers"], world["class_id"], TODAY)
    assert _day_line(day, kids["Kofi"])["status"] == "present"
    assert _day_line(day, kids["Yaw"])["status"] == "excused"
    history = thread(client, att_manager["headers"], "att_registers", day["id"])
    assert "Register worked out from the lessons (English, Period 2 saved)" in history
    assert "Kofi Mensah: Absent → Present" in history

    # The day register can't be taken or deleted by hand in this mode.
    r = client.put(
        f"{A}/sheet",
        headers=att_manager["headers"],
        params={"class_id": world["class_id"], "date": TODAY},
        json={"lines": marks(kids)},
    )
    assert r.status_code == 409 and r.json()["code"] == "by_lesson"
    r = client.delete(f"{A}/registers/{day['id']}", headers=att_manager["headers"])
    assert r.status_code == 409 and "lesson registers" in r.text

    # Deleting Maths gives the day back to English; deleting English too
    # deletes the day register.
    maths = (
        db.query(AttLessonRegister)
        .filter(AttLessonRegister.period_id == world["periods"]["Period 1"])
        .one()
    )
    r = client.delete(
        f"{A}/lesson-registers/{maths.id}", headers=att_manager["headers"]
    )
    assert r.status_code == 204, r.text
    day = get_sheet(client, att_manager["headers"], world["class_id"], TODAY)
    assert _day_line(day, kids["Kofi"])["status"] == "absent"
    english = (
        db.query(AttLessonRegister)
        .filter(AttLessonRegister.period_id == world["periods"]["Period 2"])
        .one()
    )
    r = client.post(
        f"{A}/lesson-registers/bulk-delete",
        headers=att_manager["headers"],
        json={"ids": [str(english.id)]},
    )
    assert r.json() == {"deleted": 1, "failed": []}
    db.expire_all()
    assert (
        db.query(AttRegister).filter(AttRegister.company_id == school.id).count() == 0
    )
    notes = thread(client, att_manager["headers"], "sch_classes", world["class_id"])
    assert "Lesson register for English, Period 2 on 15 Jan 2026 deleted" in notes
    assert "deleted with the day's last lesson register" in notes


def test_both_mode_keeps_them_apart(client, db, school, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "both")
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
    )
    assert (
        db.query(AttRegister).filter(AttRegister.company_id == school.id).count() == 0
    )
    day = save_sheet(
        client, att_manager["headers"], world["class_id"], TODAY, marks(world["kids"])
    )
    assert day["exists"] and not day["from_lessons"]


# ── Emails ────────────────────────────────────────────────────────────────────


@pytest.fixture
def sent():
    with patch.object(notices.send_email_task, "delay") as delay:
        yield delay


def _switch(db, company_id, kind, enabled=True):
    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == kind,
    ).delete()
    db.add(
        EmailNotificationSetting(company_id=company_id, category=kind, enabled=enabled)
    )
    db.commit()


@pytest.fixture
def guardians(client, school, manager, world):
    for first, email in (("Kofi", "kofi.home@example.com"), ("Yaw", None)):
        contact = {"name": f"Parent of {first}"}
        if email:
            contact["email"] = email
        post(
            client,
            manager["headers"],
            f"/students/{world['kids'][first]['id']}/guardians",
            {"contact": contact},
        )


def test_a_skipped_lesson_emails_the_guardians_once(
    client, db, school, world, att_manager, efua, guardians, sent
):
    _switch(db, school.id, ATTENDANCE_SKIPPED_LESSONS)
    set_mode(client, att_manager["headers"], "both")
    kids = world["kids"]
    # Kofi and Yaw came to school; Ama did not.
    save_sheet(
        client,
        att_manager["headers"],
        world["class_id"],
        TODAY,
        marks(kids, Ama="absent"),
    )
    sheet = save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent", Yaw="absent", Ama="absent"),
    )
    calls = [(c.args[0], c.args[1], c.kwargs["category"]) for c in sent.call_args_list]
    assert calls == [
        (
            "kofi.home@example.com",
            "Kofi Mensah missed English today",
            ATTENDANCE_SKIPPED_LESSONS,
        )
    ]
    body = sent.call_args_list[0].args[2]
    assert "was at school on" in body and "English (Period 2, 08:40–09:20)" in body
    assert sheet["notices_sent"] == 1 and sheet["notices_students"] == 1
    history = thread(client, efua["headers"], "att_lesson_registers", sheet["id"])
    assert (
        "Skipped-lesson notice emailed to the guardians of 1 student: Kofi Mensah."
        in history
    )
    assert "No guardian email address for: Yaw Boateng." in history
    # Saving again sends nothing new.
    sent.reset_mock()
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent", Yaw="absent", Ama="absent"),
    )
    assert sent.call_count == 0


def test_by_lesson_the_first_lesson_sends_the_absence_notice(
    client, db, school, world, att_manager, efua, guardians, sent
):
    _switch(db, school.id, ATTENDANCE_SKIPPED_LESSONS)
    _switch(db, school.id, ATTENDANCE_ABSENCE_NOTICES)
    set_mode(client, att_manager["headers"], "lesson")
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
    )
    kinds = [c.kwargs["category"] for c in sent.call_args_list]
    # His day mark is this lesson's: absent from school, not a skip.
    assert kinds == [ATTENDANCE_ABSENCE_NOTICES]


def test_a_past_lesson_sends_nothing(
    client, db, school, world, att_manager, guardians, sent
):
    _switch(db, school.id, ATTENDANCE_SKIPPED_LESSONS)
    set_mode(client, att_manager["headers"], "both")
    save_sheet(
        client,
        att_manager["headers"],
        world["class_id"],
        LAST_THURSDAY,
        marks(world["kids"]),
    )
    save_lesson(
        client,
        att_manager["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
        day=LAST_THURSDAY,
    )
    assert sent.call_count == 0


# ── Lists and reports ────────────────────────────────────────────────────────


def test_lesson_register_list(client, world, att_manager, efua, att_viewer):
    set_mode(client, att_manager["headers"], "lesson")
    save_lesson(
        client, efua["headers"], world, "Period 2", lesson_marks(world, "Period 2")
    )
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 3",
        lesson_marks(world, "Period 3", Ama="absent"),
        day=LAST_THURSDAY,
    )
    r = client.get(f"{A}/lesson-registers", headers=att_viewer["headers"])
    assert r.status_code == 200, r.text
    rows = r.json()["items"]
    assert [(x["date"], x["subject"]) for x in rows] == [
        (TODAY, "English"),
        (LAST_THURSDAY, "French"),
    ]
    assert rows[1]["absent"] == 1 and rows[1]["teacher"]["name"] == "Efua Sarpong"
    r = client.get(
        f"{A}/lesson-registers",
        headers=att_viewer["headers"],
        params={"q": "fren", "sort": "subject"},
    )
    assert [x["subject"] for x in r.json()["items"]] == ["French"]
    r = client.get(
        f"{A}/lesson-registers",
        headers=att_viewer["headers"],
        params={"sort": "-absent"},
    )
    assert r.json()["items"][0]["subject"] == "French"
    r = client.post(
        f"{A}/lesson-registers/bulk-delete",
        headers=efua["headers"],
        json={"ids": [rows[0]["id"]]},
    )
    assert r.status_code == 403


def test_lessons_missed_report(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
        day=LAST_THURSDAY,
    )
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2", Kofi="absent"),
    )
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 3",
        lesson_marks(world, "Period 3", Ama="late"),
    )
    r = client.get(
        f"{A}/reports/lessons-missed",
        headers=efua["headers"],
        params={"class_id": world["class_id"], "sort": "-absent"},
    )
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["term"]["name"] == "Term 2" and report["registers_taken"] == 3
    assert [
        (s["subject"], s["registers"], s["is_elective"]) for s in report["subjects"]
    ] == [
        ("English", 2, False),
        ("French", 1, True),
        ("Mathematics", 0, False),
    ]
    kofi = report["students"][0]
    assert kofi["full_name"] == "Kofi Mensah"
    assert [c["absent"] for c in kofi["subjects"]] == [2, 0, 0]
    assert kofi["counts"]["total"] == 2 and kofi["rate"] == 0.0
    ama = next(s for s in report["students"] if s["full_name"] == "Ama Owusu")
    assert ama["subjects"][1]["late"] == 1 and ama["rate"] == 100.0

    pdf = client.get(
        f"{A}/reports/lessons-missed/pdf",
        headers=efua["headers"],
        params={"class_id": world["class_id"]},
    )
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    student = client.get(
        f"{A}/summary/student",
        headers=efua["headers"],
        params={"student_id": world["kids"]["Kofi"]["id"]},
    ).json()
    assert student["lessons_in_use"] is True
    assert [
        (s["subject"], s["counts"]["absent"]) for s in student["lesson_subjects"]
    ] == [("English", 2)]
    assert [m["date"] for m in student["missed_lessons"]] == [TODAY, LAST_THURSDAY]
    # Each one links back to its lesson's register.
    assert {m["class_id"] for m in student["missed_lessons"]} == {world["class_id"]}
    assert all(m["period_id"] for m in student["missed_lessons"])


def test_unmarked_lessons(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    params = {"date_from": "2026-01-05", "date_to": "2026-01-14"}
    r = client.get(
        f"{A}/reports/unmarked-lessons", headers=efua["headers"], params=params
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Thursday 8 Jan is the only Thursday in that span: three lessons.
    assert body["expected"] == 3 and body["unmarked_total"] == 3
    assert [(x["date"], x["subject"]) for x in body["items"]] == [
        (LAST_THURSDAY, "Mathematics"),
        (LAST_THURSDAY, "English"),
        (LAST_THURSDAY, "French"),
    ]
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2"),
        day=LAST_THURSDAY,
    )
    body = client.get(
        f"{A}/reports/unmarked-lessons",
        headers=efua["headers"],
        params={**params, "teacher_id": efua["teacher_id"]},
    ).json()
    assert body["unmarked_total"] == 2
    assert [x["subject"] for x in body["items"]] == ["French"]
    r = client.get(
        f"{A}/reports/unmarked-lessons",
        headers=efua["headers"],
        params={"date_from": "2026-01-14", "date_to": "2026-01-05"},
    )
    assert r.status_code == 422


def test_board_counts_lessons(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    save_lesson(
        client, efua["headers"], world, "Period 2", lesson_marks(world, "Period 2")
    )
    board = client.get(
        f"{A}/day", headers=efua["headers"], params={"date": TODAY}
    ).json()
    assert board["mode"] == "lesson"
    assert board["lessons_total"] == 3 and board["lessons_taken"] == 1
    assert board["classes_taken"] == 1


# ── Other apps ────────────────────────────────────────────────────────────────


def test_a_closure_cant_cover_a_lesson_register(
    client, world, manager, att_manager, efua
):
    set_mode(client, att_manager["headers"], "both")
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2"),
        day=LAST_THURSDAY,
    )
    r = client.post(
        "/school/closures",
        headers=manager["headers"],
        json={"name": "Storm", "start_date": LAST_THURSDAY, "end_date": LAST_THURSDAY},
    )
    assert r.status_code == 409, r.text
    assert "Primary 3A on 8 Jan 2026" in r.text


def test_offline_bundle_and_offline_save(client, world, att_manager, efua):
    set_mode(client, att_manager["headers"], "lesson")
    save_lesson(
        client,
        efua["headers"],
        world,
        "Period 2",
        lesson_marks(world, "Period 2"),
        day=LAST_THURSDAY,
    )
    r = client.get(f"{A}/offline/bundle", headers=efua["headers"])
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["mode"] == "lesson" and b["any_lesson"] is False
    assert b["teacher_ids"] == [efua["teacher_id"]]
    assert [(x["date"], x["subject"]) for x in b["lesson_registers"]] == [
        (LAST_THURSDAY, "English")
    ]
    english = b["lesson_registers"][0]
    assert english["teacher"] == "Efua Sarpong" and english["is_elective"] is False
    school = client.get("/school/offline/bundle", headers=efua["headers"]).json()
    french = next(x for x in school["timetable"] if x["subject"] == "French")
    assert french["is_elective"] and french["teacher_id"] == efua["teacher_id"]
    assert french["teacher_name"] == "Efua Sarpong"
    assert school["electives"] == [
        {
            "class_subject_id": world["cs"]["French"],
            "student_id": world["kids"]["Ama"]["id"],
        }
    ]
    # A register taken with no connection, naming a student who left since:
    # their mark is dropped and named.
    lines = lesson_marks(world, "Period 3") + [
        {"student_id": world["kids"]["Kofi"]["id"], "status": "present"}
    ]
    saved = save_lesson(
        client,
        efua["headers"],
        world,
        "Period 3",
        lines,
        recorded_at="2026-01-15T09:45:00Z",
    )
    assert saved["dropped"] == ["Kofi Mensah"]
    history = thread(client, efua["headers"], "att_lesson_registers", saved["id"])
    assert "taken with no connection" in history
