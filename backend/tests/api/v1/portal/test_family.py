"""The family pages: what a guardian and a student see, and that one family
can never open another's child by any route."""

from datetime import date

from .conftest import (
    TODAY,
    P,
    family_headers,
    guardian,
    invite_parent,
    last_token,
    pay,
    pget,
    ppost,
    run_billing,
)


def _kid(world, first):
    return world["kids"][first]["id"]


def test_two_families_see_only_their_own_child(client, world, kwame, efua):
    kofi, ama = _kid(world, "Kofi"), _kid(world, "Ama")
    assert [c["id"] for c in pget(client, kwame, "/me")["children"]] == [kofi]
    for suffix in (
        "overview",
        "attendance",
        "reports",
        "fees",
        "timetable",
        "fees/statement/pdf",
        f"reports/{ama}/pdf",
        f"fees/bills/{ama}/pdf",
        f"fees/receipts/{ama}/pdf",
    ):
        r = client.get(f"{P}/my/students/{ama}/{suffix}", headers=kwame)
        assert r.status_code == 404, (suffix, r.status_code)
    assert pget(client, kwame, f"/my/students/{kofi}/overview")["child"]["name"] == (
        "Kofi Mensah"
    )
    assert pget(client, efua, f"/my/students/{ama}/overview")["child"]["name"] == (
        "Ama Owusu"
    )


def test_fees_for_the_primary_guardian_only(
    client, db, ptl_manager, manager, fee_manager, world, kwame, sent
):
    kofi = _kid(world, "Kofi")
    h = fee_manager["headers"]
    run_billing(client, h, world["term"])
    pay(client, h, kofi, 600, world["journals"]["cash"]["id"])

    fees = pget(client, kwame, f"/my/students/{kofi}/fees")
    assert (
        fees["billed"] == 1800.0 and fees["paid"] == 600.0 and fees["balance"] == 1200.0
    )
    assert len(fees["bills"]) == 1 and fees["bills"][0]["description"].startswith(
        "School fees, Term 2"
    )
    assert len(fees["receipts"]) == 1 and fees["receipts"][0]["amount"] == 600.0
    ov = pget(client, kwame, f"/my/students/{kofi}/overview")
    assert ov["fees"]["balance"] == 1200.0

    receipt = fees["receipts"][0]["id"]
    r = client.get(f"{P}/my/students/{kofi}/fees/receipts/{receipt}/pdf", headers=kwame)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    bill = fees["bills"][0]["id"]
    r = client.get(f"{P}/my/students/{kofi}/fees/bills/{bill}/pdf", headers=kwame)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    # A second guardian sees every page but fees.
    email = "akua." + world["emails"]["Kofi"]
    links = guardian(client, manager["headers"], kofi, "Akua Mensah", email)
    akua_partner = next(link for link in links if link["name"] == "Akua Mensah")
    ppost(
        client,
        ptl_manager["headers"],
        "/accounts/invite",
        {"partner_id": akua_partner["partner_id"]},
    )
    akua = family_headers(client, last_token(sent, email))
    child = pget(client, akua, "/me")["children"][0]
    assert child["is_primary"] is False and child["sees_fees"] is False
    assert client.get(f"{P}/my/students/{kofi}/fees", headers=akua).status_code == 404
    assert pget(client, akua, f"/my/students/{kofi}/overview")["fees"] is None


def test_attendance_and_today(client, db, school, world, kwame):
    from datetime import UTC, datetime

    from api.v1.attendance.models import AttendanceStatus, AttLine, AttRegister

    kofi = _kid(world, "Kofi")
    reg = AttRegister(
        company_id=school.id,
        class_id=world["class_id"],
        term_id=world["term"],
        date=TODAY,
        taken_at=datetime.now(UTC),
    )
    db.add(reg)
    db.flush()
    db.add(
        AttLine(
            company_id=school.id,
            register_id=reg.id,
            student_id=kofi,
            status=AttendanceStatus.absent,
            reason="Malaria",
        )
    )
    db.commit()
    page = pget(client, kwame, f"/my/students/{kofi}/attendance")
    assert page["counts"]["absent"] == 1
    assert page["days"][0]["reason"] == "Malaria"
    assert page["days"][0]["term_id"] == world["term"]
    today = pget(client, kwame, f"/my/students/{kofi}/overview")["today"]
    assert today["status"] == "absent" and today["date"] == TODAY.isoformat()


def test_lessons_missed_this_term(client, db, school, world, kwame, admin):
    """Shown once the term has lesson registers: per subject, and the lessons
    the child was not marked present at, with their dates."""
    from datetime import UTC, datetime, time

    from api.v1.attendance.models import (
        AttendanceStatus,
        AttLessonLine,
        AttLessonRegister,
    )
    from api.v1.school.models import SchPeriod

    kofi = _kid(world, "Kofi")
    page = pget(client, kwame, f"/my/students/{kofi}/attendance")
    assert page["lessons_in_use"] is False and page["missed_lessons"] == []

    h = admin["headers"]
    r = client.post(
        "/school/subjects", headers=h, json={"name": "English", "code": "ENG"}
    )
    assert r.status_code == 201, r.text
    r = client.put(
        f"/school/classes/{world['class_id']}/subjects",
        headers=h,
        json=[{"subject_id": r.json()["id"]}],
    )
    cs_id = r.json()["subjects"][0]["id"]
    period = SchPeriod(
        company_id=school.id,
        name="Period 2",
        sequence=2,
        start_time=time(8, 40),
        end_time=time(9, 20),
    )
    db.add(period)
    db.flush()
    for day, status_ in (
        (TODAY.replace(day=8), AttendanceStatus.present),
        (TODAY, AttendanceStatus.absent),
    ):
        reg = AttLessonRegister(
            company_id=school.id,
            class_id=world["class_id"],
            term_id=world["term"],
            period_id=period.id,
            class_subject_id=cs_id,
            date=day,
            taken_at=datetime.now(UTC),
        )
        db.add(reg)
        db.flush()
        db.add(
            AttLessonLine(
                company_id=school.id,
                register_id=reg.id,
                student_id=kofi,
                status=status_,
                reason="Clinic" if status_ == AttendanceStatus.absent else None,
            )
        )
    db.commit()
    page = pget(client, kwame, f"/my/students/{kofi}/attendance")
    assert page["lessons_in_use"] is True and page["lessons_term"] == "Term 2"
    assert page["lesson_subjects"] == [
        {"subject": "English", "missed": 1, "late": 0, "excused": 0, "marked": 2}
    ]
    assert page["missed_lessons"] == [
        {
            "date": TODAY.isoformat(),
            "period": "Period 2",
            "start_time": "08:40:00",
            "subject": "English",
            "status": "absent",
            "minutes_late": None,
            "reason": "Clinic",
        }
    ]


def test_timetable_waits_for_publishing(client, world, kwame):
    kofi = _kid(world, "Kofi")
    tt = pget(client, kwame, f"/my/students/{kofi}/timetable")
    assert tt["class_name"] == "Primary 3A"
    assert tt["cells"] == [] and "hasn't published" in tt["note"]


def test_term_dates(client, world, kwame):
    dates = pget(client, kwame, "/my/term-dates")
    assert [t["name"] for t in dates["terms"]] == ["Term 1", "Term 2", "Term 3"]


def test_a_student_who_left_shows_nothing(client, manager, world, kwame):
    kofi = _kid(world, "Kofi")
    r = client.patch(
        f"/school/students/{kofi}",
        headers=manager["headers"],
        json={"status": "transferred", "left_on": date(2026, 1, 10).isoformat()},
    )
    assert r.status_code == 200, r.text
    assert pget(client, kwame, "/me")["children"] == []
    assert (
        client.get(f"{P}/my/students/{kofi}/overview", headers=kwame).status_code == 404
    )


def test_a_student_sees_themselves_without_fees(
    client, manager, ptl_manager, fee_manager, world, sent
):
    kofi = _kid(world, "Kofi")
    email = "kofi." + world["emails"]["Kofi"]
    r = client.patch(
        f"/school/students/{kofi}", headers=manager["headers"], json={"email": email}
    )
    assert r.status_code == 200, r.text
    run_billing(client, fee_manager["headers"], world["term"])
    ppost(client, ptl_manager["headers"], "/accounts/invite", {"student_id": kofi})
    me = family_headers(client, last_token(sent, email))
    assert pget(client, me, f"/my/students/{kofi}/overview")["fees"] is None
    assert client.get(f"{P}/my/students/{kofi}/fees", headers=me).status_code == 404
    ama = _kid(world, "Ama")
    assert client.get(f"{P}/my/students/{ama}/overview", headers=me).status_code == 404


def test_report_cards_list_published_only(client, db, school, world, kwame):
    """A draft set is never shown; a published card is."""
    from datetime import UTC, datetime

    from api.v1.exams.models import ExmReportSet, ExmStudentReport, ReportStatus

    kofi = _kid(world, "Kofi")
    rs = ExmReportSet(
        company_id=school.id,
        class_id=world["class_id"],
        term_id=world["term"],
        status=ReportStatus.draft,
    )
    db.add(rs)
    db.flush()
    report = ExmStudentReport(
        company_id=school.id,
        report_set_id=rs.id,
        student_id=kofi,
        snapshot={"position": 2, "out_of": 3, "average": 71.5},
    )
    db.add(report)
    db.commit()
    assert pget(client, kwame, f"/my/students/{kofi}/reports") == []
    r = client.get(f"{P}/my/students/{kofi}/reports/{report.id}/pdf", headers=kwame)
    assert r.status_code == 404
    rs.status = ReportStatus.published
    rs.published_at = datetime.now(UTC)
    db.commit()
    rows = pget(client, kwame, f"/my/students/{kofi}/reports")
    assert len(rows) == 1
    assert rows[0]["position"] == "2nd of 3" and rows[0]["average"] == "71.5"
    latest = pget(client, kwame, f"/my/students/{kofi}/overview")["latest_report"]
    assert latest["id"] == str(report.id)


def test_staff_parent_opens_the_portal(client, db, manager, world):
    from api.v1.partners.models import Partner

    partner = db.get(Partner, world["parents"]["Ama"]["partner_id"])
    partner.user_id = manager["id"]
    db.commit()
    ama = _kid(world, "Ama")
    assert (
        pget(client, manager["headers"], f"/my/students/{ama}/overview")["child"][
            "name"
        ]
        == "Ama Owusu"
    )
    # A staff sign-in with no children sees an empty portal, nothing else.
    kofi = _kid(world, "Kofi")
    r = client.get(f"{P}/my/students/{kofi}/overview", headers=manager["headers"])
    assert r.status_code == 404


def test_invited_but_not_accepted_cannot_use_the_portal(client, ptl_manager, world):
    invite_parent(client, ptl_manager["headers"], world, "Kofi")
    r = client.post(
        "/auth/token",
        data={"username": world["emails"]["Kofi"], "password": "anything-at-all"},
    )
    assert r.status_code == 400


def test_child_photo_for_the_family_only(
    client, db, monkeypatch, tmp_path, school, world, kwame, efua
):
    import io
    import uuid

    from PIL import Image

    from api.v1.school.services import photos
    from core import storage

    monkeypatch.setattr(storage, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_r2_configured", lambda: False)
    kofi, ama = _kid(world, "Kofi"), _kid(world, "Ama")
    r = client.get(f"{P}/my/students/{kofi}/photo", headers=kwame)
    assert r.status_code == 404, "no photo yet"
    assert pget(client, kwame, "/me")["children"][0]["photo_version"] is None

    buf = io.BytesIO()
    Image.new("RGB", (300, 400), (0, 90, 40)).save(buf, format="JPEG")
    photos.set_photo(
        db, uuid.UUID(kofi), buf.getvalue(), company_id=school.id, actor_id=None
    )
    assert pget(client, kwame, "/me")["children"][0]["photo_version"]
    r = client.get(f"{P}/my/students/{kofi}/photo", headers=kwame)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    r = client.get(f"{P}/my/students/{kofi}/photo", headers=efua)
    assert r.status_code == 404
    r = client.get(f"{P}/my/students/{ama}/photo", headers=efua)
    assert r.status_code == 404, "Ama has no photo"


def test_exam_timetable_for_the_family(client, admin, world, kwame):
    """Only a published timetable shows, with the child's own sittings: an
    elective only for a student who takes it, and the room of their class."""
    h = admin["headers"]
    class_id = world["class_id"]

    def made(path, body, status=201):
        r = client.post(path, headers=h, json=body)
        assert r.status_code == status, r.text
        return r.json()

    maths = made("/school/subjects", {"name": "Mathematics", "code": "MAT"})
    french = made(
        "/school/subjects", {"name": "French", "code": "FRE", "is_core": False}
    )
    r = client.put(
        f"/school/classes/{class_id}/subjects",
        headers=h,
        json=[{"subject_id": maths["id"]}, {"subject_id": french["id"]}],
    )
    assert r.status_code == 200, r.text
    hall = made("/school/rooms", {"name": "Hall", "seats": 200})
    tt = made(
        "/exams/exam-timetables",
        {
            "term_id": world["term"],
            "name": "End of term examinations",
            "start_date": "2026-03-09",
            "end_date": "2026-03-27",
        },
    )
    for subject, day in ((maths, "2026-03-16"), (french, "2026-03-17")):
        made(
            f"/exams/exam-timetables/{tt['id']}/sittings",
            {
                "subject_id": subject["id"],
                "paper": "Paper 1",
                "date": day,
                "start_time": "08:30",
                "end_time": "10:00",
                "classes": [{"class_id": class_id, "room_id": hall["id"]}],
            },
        )
    kofi = _kid(world, "Kofi")
    assert pget(client, kwame, "/me")["sections"]["exams"] is True
    assert pget(client, kwame, f"/my/students/{kofi}/exams") == []

    r = client.post(f"/exams/exam-timetables/{tt['id']}/publish", headers=h, json={})
    assert r.status_code == 200, r.text
    got = pget(client, kwame, f"/my/students/{kofi}/exams")
    assert [t["name"] for t in got] == ["End of term examinations"]
    assert got[0]["sittings"] == [
        {
            "date": "2026-03-16",
            "start_time": "08:30",
            "end_time": "10:00",
            "subject": "Mathematics",
            "paper": "Paper 1",
            "room": "Hall",
        }
    ]
