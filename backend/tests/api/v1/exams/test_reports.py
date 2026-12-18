"""Term reports: the set follows the class while a draft, comments and the
comment bank, publishing (problems, the frozen card, the lock), reopening,
the report-card PDFs and emailing them to guardians."""

from unittest.mock import patch

import pytest

from api.v1.company.models import EmailNotificationSetting
from api.v1.exams.models import ExmStudentReport
from core.email_settings import EXAMS_REPORT_CARDS

from .conftest import (
    E,
    broadsheet,
    fill_term,
    mark,
    new_assessment,
    new_student,
    post,
    save_scores,
    thread,
)


def _create(client, headers, world, status=201, term=None):
    r = client.post(
        f"{E}/report-sets",
        headers=headers,
        json={"class_id": world["class_id"], "term_id": term or world["term"]},
    )
    assert r.status_code == status, r.text
    return r.json()


def _get(client, headers, set_id):
    r = client.get(f"{E}/report-sets/{set_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _publish(client, headers, set_id, status=200):
    r = client.post(f"{E}/report-sets/{set_id}/publish", headers=headers)
    assert r.status_code == status, r.text
    return r.json()


def _report(rs, first_name):
    return next(r for r in rs["reports"] if r["student"]["name"].startswith(first_name))


def _patch(client, headers, rs, first_name, body, status=200):
    report = _report(rs, first_name)
    r = client.patch(
        f"{E}/report-sets/{rs['id']}/reports/{report['id']}", headers=headers, json=body
    )
    assert r.status_code == status, r.text
    return r.json()


def _make_class_teacher(client, manager, world, teacher):
    r = client.patch(
        f"/school/classes/{world['class_id']}",
        headers=manager["headers"],
        json={"class_teacher_id": teacher["teacher_id"]},
    )
    assert r.status_code == 200, r.text


# ── Creating and the roster ───────────────────────────────────────────────────


def test_create_lists_the_class_and_refuses_a_second(client, exm_manager, world):
    h = exm_manager["headers"]
    rs = _create(client, h, world)
    assert rs["status"] == "draft"
    assert [r["student"]["name"] for r in rs["reports"]] == [
        "Yaw Boateng",
        "Kofi Mensah",
        "Ama Owusu",
    ]
    assert rs["is_last_term"] is False and rs["next_term_begins"] == "2026-04-20"
    assert rs["can_edit_comments"] and rs["can_edit_head_comment"] and rs["can_publish"]
    assert "Mathematics has no assessments." in rs["publish_problems"]
    assert "Term reports started for 3 students." in thread(
        client, h, "exm_report_sets", rs["id"]
    )
    r = client.post(
        f"{E}/report-sets",
        headers=h,
        json={"class_id": world["class_id"], "term_id": world["term"]},
    )
    assert r.status_code == 409
    assert "Primary 3A already has term reports for Term 2." in r.text


def test_draft_follows_the_class(client, manager, exm_manager, world):
    h = exm_manager["headers"]
    rs = _create(client, h, world)
    _patch(client, h, rs, "Kofi", {"conduct": "Respectful"})
    # Esi joins; Yaw (untouched report) and Kofi (written on) leave.
    new_student(
        client,
        manager["headers"],
        first_name="Esi",
        last_name="Adjei",
        class_id=world["class_id"],
        admission_date="2026-01-12",
    )
    for first in ("Yaw", "Kofi"):
        enrollment = world["kids"][first]["current_class"]["enrollment_id"]
        r = client.post(
            f"/school/enrollments/{enrollment}/end",
            headers=manager["headers"],
            json={"ended_on": "2026-01-14"},
        )
        assert r.status_code == 204, r.text
    rs = _get(client, h, rs["id"])
    rows = {r["student"]["name"]: r["in_class"] for r in rs["reports"]}
    assert rows == {"Esi Adjei": True, "Kofi Mensah": False, "Ama Owusu": True}


def test_bulk_create_and_list(
    client, manager, exm_manager, maths_teacher, world, setup
):
    h = exm_manager["headers"]
    post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    r = client.post(
        f"{E}/report-sets/bulk-create", headers=h, json={"term_id": world["term"]}
    )
    assert r.status_code == 200 and r.json() == {"created": 2}
    r = client.post(
        f"{E}/report-sets/bulk-create", headers=h, json={"term_id": world["term"]}
    )
    assert r.json() == {"created": 0}
    r = client.post(
        f"{E}/report-sets/bulk-create",
        headers=maths_teacher["headers"],
        json={"term_id": world["term"]},
    )
    assert r.status_code == 403

    r = client.get(f"{E}/report-sets", headers=h, params={"sort": "class"})
    items = r.json()["items"]
    assert [i["school_class"]["name"] for i in items] == ["Primary 3A", "Primary 3B"]
    assert items[0]["students"] == 3 and items[1]["students"] == 0
    r = client.get(f"{E}/report-sets", headers=h, params={"q": "3b"})
    assert [i["school_class"]["name"] for i in r.json()["items"]] == ["Primary 3B"]
    r = client.get(f"{E}/report-sets", headers=h, params={"status": "published"})
    assert r.json()["items"] == []

    r = client.post(
        f"{E}/report-sets/bulk-delete",
        headers=h,
        json={"ids": [i["id"] for i in items]},
    )
    assert r.json() == {"deleted": 2, "failed": []}
    assert "Draft term reports for Term 2 deleted (3 students)." in thread(
        client, h, "sch_classes", world["class_id"]
    )


# ── Comments ──────────────────────────────────────────────────────────────────


def test_class_teacher_writes_comments_and_head_needs_publish(
    client, manager, exm_manager, maths_teacher, english_teacher, world
):
    _make_class_teacher(client, manager, world, maths_teacher)
    th = maths_teacher["headers"]
    rs = _create(client, th, world)
    assert rs["can_edit_comments"] is True and rs["can_edit_head_comment"] is False
    row = _patch(
        client,
        th,
        rs,
        "Ama",
        {"conduct": "  Very good ", "class_teacher_comment": "A pleasure to teach."},
    )
    assert row["conduct"] == "Very good"
    r = _patch(client, th, rs, "Ama", {"head_comment": "Well done."}, status=403)
    assert "publishes term reports" in r["message"]
    # Another teacher is not the class teacher.
    r = _patch(
        client, english_teacher["headers"], rs, "Ama", {"conduct": "Good"}, status=403
    )
    assert "class teacher" in r["message"]
    _create(
        client,
        english_teacher["headers"],
        world,
        status=403,
        term=world["terms"]["Term 1"],
    )
    # The head teacher (a manager) writes the head's comment.
    _patch(client, exm_manager["headers"], rs, "Ama", {"head_comment": "Well done."})
    _patch(client, th, rs, "Ama", {"conduct": None})
    trail = thread(client, th, "exm_report_sets", rs["id"])
    assert "Report for Ama Owusu:\nConduct: — → Very good" in trail
    assert "Class teacher's comment: — → A pleasure to teach." in trail
    assert "Head teacher's comment: — → Well done." in trail
    assert "Conduct: Very good → —" in trail


def test_fill_comments_rotates_through_the_bank(client, exm_manager, world):
    h = exm_manager["headers"]
    fill_term(client, h, world)  # averages: Yaw 43, Kofi 64.5, Ama 83
    for t in client.get(f"{E}/comment-templates", headers=h).json():
        r = client.patch(
            f"{E}/comment-templates/{t['id']}", headers=h, json={"is_active": False}
        )
        assert r.status_code == 200, r.text
    for body in ("First remark.", "Second remark."):
        post_r = client.post(
            f"{E}/comment-templates",
            headers=h,
            json={
                "kind": "class_teacher",
                "min_average": 50,
                "max_average": 100,
                "body": body,
            },
        )
        assert post_r.status_code == 201, post_r.text
    rs = _create(client, h, world)
    r = client.post(
        f"{E}/report-sets/{rs['id']}/fill-comments",
        headers=h,
        json={"kind": "class_teacher"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["filled"], out["no_template"]) == (2, 1)
    comments = {
        x["student"]["name"]: x["class_teacher_comment"]
        for x in out["report_set"]["reports"]
    }
    # Roster order Yaw (0), Kofi (1), Ama (2): index modulo the matches.
    assert comments == {
        "Yaw Boateng": None,
        "Kofi Mensah": "Second remark.",
        "Ama Owusu": "First remark.",
    }
    _patch(client, h, out["report_set"], "Ama", {"class_teacher_comment": "Mine."})
    r = client.post(
        f"{E}/report-sets/{rs['id']}/fill-comments",
        headers=h,
        json={"kind": "class_teacher"},
    )
    assert r.json()["filled"] == 0
    assert _report(r.json()["report_set"], "Ama")["class_teacher_comment"] == "Mine."
    r = client.post(
        f"{E}/report-sets/{rs['id']}/fill-comments",
        headers=h,
        json={"kind": "class_teacher", "overwrite": True},
    )
    assert r.json()["filled"] == 2
    assert "comments filled from the comment bank for 2 students." in thread(
        client, h, "exm_report_sets", rs["id"]
    )


# ── Publishing ────────────────────────────────────────────────────────────────


def test_publish_problems(client, manager, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    rs = _create(client, h, world)
    r = client.post(f"{E}/report-sets/{rs['id']}/publish", headers=h)
    assert r.status_code == 409
    assert r.json()["message"].startswith("Can't publish yet: ")
    assert "English has no assessments." in r.text
    # French has a taker (Ama) so needs assessments too.
    assert "French has no assessments." in r.text

    fill_term(client, h, world)
    t = new_assessment(client, h, maths, term, "Homework", "HW 1", 10)
    save_scores(client, h, maths, term, [mark(t, kids["Kofi"], 5)])
    rs = _get(client, h, rs["id"])
    assert rs["publish_problems"] == ["Mathematics: 2 scores not entered."]
    save_scores(
        client,
        h,
        maths,
        term,
        [mark(t, kids["Ama"], status="absent"), mark(t, kids["Yaw"], status="exempt")],
    )
    assert _get(client, h, rs["id"])["publish_problems"] == []


def test_empty_class_cannot_publish(client, manager, exm_manager, world, setup):
    h = exm_manager["headers"]
    p3b = post(
        client,
        manager["headers"],
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    r = client.post(
        f"{E}/report-sets",
        headers=h,
        json={"class_id": p3b["id"], "term_id": world["term"]},
    )
    r = client.post(f"{E}/report-sets/{r.json()['id']}/publish", headers=h)
    assert r.status_code == 409
    assert "There are no students in Primary 3B for Term 2." in r.text


def test_publish_freezes_cards_and_locks_scores(
    client, db, exm_manager, maths_teacher, world
):
    h = exm_manager["headers"]
    marks = fill_term(client, h, world)
    rs = _create(client, h, world)
    _patch(client, h, rs, "Kofi", {"class_teacher_comment": "Keep it up."})
    rs = _publish(client, h, rs["id"])
    assert rs["status"] == "published" and rs["published_by"] is not None
    assert rs["can_edit_comments"] is False and rs["can_edit_head_comment"] is False
    ama = _report(rs, "Ama")
    assert (ama["total"], ama["average"], ama["position"]) == (249.0, 83.0, 1)
    assert "Term reports published for 3 students. Scores for Term 2 are locked." in (
        thread(client, h, "exm_report_sets", rs["id"])
    )

    stored = db.query(ExmStudentReport).filter_by(id=ama["id"]).one()
    card = stored.snapshot
    assert card["student"]["name"] == "Ama Owusu" and card["class"] == "Primary 3A"
    assert [s["name"] for s in card["subjects"]] == ["English", "French", "Mathematics"]
    french = next(s for s in card["subjects"] if s["name"] == "French")
    assert french["is_elective"] is True and french["grade"] == "A1"
    assert card["out_of"] == 3 and card["next_term_begins"] == "2026-04-20"
    assert card["promotion"] is None and card["is_last_term"] is False
    assert card["attendance"]["marked"] == 0
    assert card["bands"][0]["grade"] == "A1" and card["bands"][0]["max"] == "100"

    # Scores and assessments are locked; so is the sheet for a teacher.
    maths, term = world["cs"]["Mathematics"], world["term"]
    locked = "Term reports for Primary 3A are published. Reopen them to change scores."
    r = client.put(
        f"{E}/sheet",
        headers=h,
        params={"class_subject_id": maths, "term_id": term},
        json={"scores": [mark(marks["Mathematics"]["test"], world["kids"]["Kofi"], 1)]},
    )
    assert r.status_code == 409 and locked in r.text
    r = client.get(
        f"{E}/sheet",
        headers=maths_teacher["headers"],
        params={"class_subject_id": maths, "term_id": term},
    )
    assert r.json()["locked"] is True and r.json()["read_only_reason"] == locked
    new_assessment(client, h, maths, term, "Homework", "Late HW", 10, status=409)
    test_id = marks["Mathematics"]["test"]["id"]
    r = client.patch(f"{E}/assessments/{test_id}", headers=h, json={"name": "Renamed"})
    assert r.status_code == 409
    r = client.delete(f"{E}/assessments/{test_id}", headers=h)
    assert r.status_code == 409
    r = client.post(f"{E}/assessments/bulk-delete", headers=h, json={"ids": [test_id]})
    assert r.json()["deleted"] == 0 and r.json()["failed"][0]["reason"] == locked
    a = client.get(f"{E}/assessments/{test_id}", headers=h).json()
    assert a["locked"] is True and a["can_edit"] is False

    # The set itself is read-only.
    r = client.patch(
        f"{E}/report-sets/{rs['id']}/reports/{ama['id']}",
        headers=h,
        json={"conduct": "Good"},
    )
    assert r.status_code == 409
    assert "Published reports can't be changed. Reopen them first." in r.text
    r = client.post(
        f"{E}/report-sets/{rs['id']}/fill-comments", headers=h, json={"kind": "head"}
    )
    assert r.status_code == 409
    r = client.delete(f"{E}/report-sets/{rs['id']}", headers=h)
    assert r.status_code == 409
    r = client.post(f"{E}/report-sets/bulk-delete", headers=h, json={"ids": [rs["id"]]})
    assert r.json()["deleted"] == 0
    _publish(client, h, rs["id"], status=409)


def test_broadsheet_uses_the_snapshot_once_published(client, exm_manager, world):
    h = exm_manager["headers"]
    fill_term(client, h, world)
    live = broadsheet(client, h, world["class_id"], world["term"])
    assert live["published"] is False
    kofi = next(s for s in live["students"] if s["full_name"] == "Kofi Mensah")
    assert kofi["total"] == 129.0 and kofi["average"] == 64.5
    rs = _create(client, h, world)
    _publish(client, h, rs["id"])
    # Change the weights after publishing: the published figures stay.
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={"class_score_weight": 50, "exam_weight": 50, "pass_mark": 50},
    )
    assert r.status_code == 200, r.text
    frozen = broadsheet(client, h, world["class_id"], world["term"])
    assert frozen["published"] is True and frozen["report_set_id"] == rs["id"]
    assert (frozen["class_score_weight"], frozen["exam_weight"]) == (30, 70)
    kofi = next(s for s in frozen["students"] if s["full_name"] == "Kofi Mensah")
    assert kofi["average"] == 64.5 and kofi["position"] == 2
    r = client.get(
        f"{E}/results/student",
        headers=h,
        params={"student_id": world["kids"]["Kofi"]["id"]},
    )
    assert r.status_code == 200, r.text
    term2 = next(t for t in r.json()["terms"] if t["term"]["name"] == "Term 2")
    assert term2["average"] == 64.5 and term2["report_status"] == "published"


def test_reopen_needs_a_reason_and_unlocks(client, db, exm_manager, world):
    h = exm_manager["headers"]
    marks = fill_term(client, h, world)
    rs = _create(client, h, world)
    _publish(client, h, rs["id"])
    r = client.post(
        f"{E}/report-sets/{rs['id']}/reopen", headers=h, json={"reason": "  "}
    )
    assert r.status_code == 422
    r = client.post(
        f"{E}/report-sets/{rs['id']}/reopen",
        headers=h,
        json={"reason": "Yaw's exam was marked wrongly."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "draft" and r.json()["published_at"] is None
    assert (
        db.query(ExmStudentReport)
        .filter(
            ExmStudentReport.report_set_id == rs["id"],
            ExmStudentReport.snapshot.isnot(None),
        )
        .count()
        == 0
    )
    save_scores(
        client,
        h,
        world["cs"]["Mathematics"],
        world["term"],
        [mark(marks["Mathematics"]["exam"], world["kids"]["Yaw"], 45)],
    )
    assert "Reopened: Yaw's exam was marked wrongly." in thread(
        client, h, "exm_report_sets", rs["id"]
    )
    r = client.post(
        f"{E}/report-sets/{rs['id']}/reopen", headers=h, json={"reason": "again"}
    )
    assert r.status_code == 409


def test_last_term_card_shows_the_promotion(client, db, exm_manager, world):
    h = exm_manager["headers"]
    term3 = world["terms"]["Term 3"]
    for subj in ("Mathematics", "English", "French"):
        cs = world["cs"][subj]
        a = new_assessment(client, h, cs, term3, "End of term exam", "Final", 100)
        takers = ["Ama"] if subj == "French" else ["Kofi", "Ama", "Yaw"]
        save_scores(
            client, h, cs, term3, [mark(a, world["kids"][k], 50) for k in takers]
        )
    rs = _create(client, h, world, term=term3)
    assert rs["is_last_term"] is True
    rs = _publish(client, h, rs["id"])
    card = (
        db.query(ExmStudentReport).filter_by(id=rs["reports"][0]["id"]).one().snapshot
    )
    assert card["is_last_term"] is True and card["promotion"] == "Decision pending"
    # Three students with equal averages share first place.
    assert {r["position"] for r in rs["reports"]} == {1}


# ── PDFs ──────────────────────────────────────────────────────────────────────


def _is_pdf(r):
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")


def test_pdfs(client, manager, exm_manager, world):
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _create(client, h, world)
    _patch(client, h, rs, "Ama", {"class_teacher_comment": "Brilliant <work> & more"})
    _is_pdf(client.get(f"{E}/report-sets/{rs['id']}/pdf", headers=h))  # draft
    _is_pdf(
        client.get(
            f"{E}/results/class/pdf",
            headers=h,
            params={"class_id": world["class_id"], "term_id": world["term"]},
        )
    )
    r = client.get(
        f"{E}/results/class/xlsx",
        headers=h,
        params={"class_id": world["class_id"], "term_id": world["term"]},
    )
    assert r.status_code == 200 and r.content[:2] == b"PK"
    rs = _publish(client, h, rs["id"])
    _is_pdf(client.get(f"{E}/report-sets/{rs['id']}/pdf", headers=h))
    ama = _report(rs, "Ama")
    r = client.get(
        f"{E}/report-sets/{rs['id']}/reports/{ama['id']}/pdf",
        headers=h,
        params={"inline": False},
    )
    _is_pdf(r)
    assert "attachment" in r.headers["content-disposition"]
    _is_pdf(
        client.get(
            f"{E}/results/class/pdf",
            headers=h,
            params={"class_id": world["class_id"], "term_id": world["term"]},
        )
    )


def test_a_report_kept_for_a_leaver_has_no_card(client, manager, exm_manager, world):
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _create(client, h, world)
    _patch(client, h, rs, "Yaw", {"conduct": "Quiet"})
    r = client.post(
        f"/school/enrollments/{world['kids']['Yaw']['current_class']['enrollment_id']}/end",
        headers=manager["headers"],
        json={"ended_on": "2026-01-14"},
    )
    assert r.status_code == 204, r.text
    rs = _publish(client, h, rs["id"])
    yaw = _report(rs, "Yaw")
    assert yaw["in_class"] is False and yaw["total"] is None
    r = client.get(f"{E}/report-sets/{rs['id']}/reports/{yaw['id']}/pdf", headers=h)
    assert r.status_code == 409


# ── Emailing report cards ─────────────────────────────────────────────────────


def _switch(db, company_id, enabled):
    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == EXAMS_REPORT_CARDS,
    ).delete()
    db.add(
        EmailNotificationSetting(
            company_id=company_id, category=EXAMS_REPORT_CARDS, enabled=enabled
        )
    )
    db.commit()


def _guardian(client, headers, student_id, name, email=None):
    contact = {"name": name}
    if email:
        contact["email"] = email
    return post(
        client, headers, f"/students/{student_id}/guardians", {"contact": contact}
    )


@pytest.fixture
def sent():
    with patch("core.mail_engines.send_email") as send:
        yield send


@pytest.fixture
def family(client, db, school, manager, world):
    """Kofi: two guardians sharing one address (typed in two cases) and a
    grandmother with her own; Ama: a guardian with no email; Yaw: one."""
    h = manager["headers"]
    kids = world["kids"]
    _guardian(client, h, kids["Kofi"]["id"], "Kwame Mensah", "dad@example.com")
    _guardian(client, h, kids["Kofi"]["id"], "Akua <Mensah>", "DAD@example.com")
    _guardian(client, h, kids["Kofi"]["id"], "Nana Mensah", "nana@example.com")
    _guardian(client, h, kids["Ama"]["id"], "Efua Owusu")
    _guardian(client, h, kids["Yaw"]["id"], "Kojo Boateng", "kojo@example.com")
    return kids


def test_publishing_emails_each_guardian_address_once(
    client, db, school, manager, exm_manager, world, family, sent
):
    _switch(db, school.id, True)
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _create(client, h, world)
    assert rs["emails_enabled"] is True
    rs = _publish(client, h, rs["id"])
    calls = [
        (c.kwargs["to"], c.kwargs["subject"], c.kwargs) for c in sent.call_args_list
    ]
    assert sorted(to.lower() for to, _, _ in calls) == [
        "dad@example.com",
        "kojo@example.com",
        "nana@example.com",
    ]
    dad = next(k for to, _, k in calls if to.lower() == "dad@example.com")
    assert dad["subject"] == "Kofi Mensah: report card for Term 2 2025/26"
    assert "Akua &lt;Mensah&gt;" in dad["html_body"]
    attachment = dad["attachments"][0]
    assert attachment["filename"] == "report-card-kofi-mensah-term-2.pdf"
    assert bytes(attachment["content"]).startswith(b"%PDF")

    rs = _get(client, h, rs["id"])
    assert _report(rs, "Kofi")["emailed_at"] is not None
    assert _report(rs, "Ama")["emailed_at"] is None
    trail = thread(client, h, "exm_report_sets", rs["id"])
    assert "No guardian email address for: Ama Owusu." in trail
    assert (
        "Report cards emailed to the guardians of 2 students: Kofi Mensah, Yaw Boateng."
        in trail
    )

    # Emailing again sends only what hasn't gone: Ama, once she has an address.
    sent.reset_mock()
    r = client.post(f"{E}/report-sets/{rs['id']}/email", headers=h)
    assert r.json() == {"queued": 0, "no_address": 1}
    assert sent.call_count == 0
    _guardian(
        client, manager["headers"], family["Ama"]["id"], "Yaa Owusu", "yaa@example.com"
    )
    r = client.post(f"{E}/report-sets/{rs['id']}/email", headers=h)
    assert r.json() == {"queued": 1, "no_address": 0}
    assert [c.kwargs["to"] for c in sent.call_args_list] == ["yaa@example.com"]

    # Reopening and publishing again doesn't email the cards a second time.
    sent.reset_mock()
    r = client.post(
        f"{E}/report-sets/{rs['id']}/reopen", headers=h, json={"reason": "Fix"}
    )
    assert r.status_code == 200
    _publish(client, h, rs["id"])
    assert sent.call_count == 0


def test_switched_off_sends_nothing(
    client, db, school, exm_manager, world, family, sent
):
    _switch(db, school.id, False)
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _create(client, h, world)
    assert rs["emails_enabled"] is False
    r = client.post(f"{E}/report-sets/{rs['id']}/email", headers=h)
    assert r.status_code == 409 and "Publish the term reports" in r.text
    rs = _publish(client, h, rs["id"])
    assert sent.call_count == 0
    assert all(r["emailed_at"] is None for r in rs["reports"])
    r = client.post(f"{E}/report-sets/{rs['id']}/email", headers=h)
    assert r.status_code == 409 and "switched off" in r.text


def test_the_task_skips_a_card_already_sent(
    db, school, client, exm_manager, world, family, sent
):
    from api.v1.exams.services.notices import send_report_cards

    _switch(db, school.id, True)
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _publish(client, h, _create(client, h, world)["id"])
    assert sent.call_count == 3
    sent.reset_mock()
    ids = [r["id"] for r in rs["reports"]]
    assert send_report_cards(db, ids, school.id) == 0
    assert sent.call_count == 0


def test_the_email_body_escapes_every_value():
    from api.v1.exams.services.notices import card_email

    body = card_email(
        student="<b>Kofi</b>",
        term="Term 2",
        school="St Mary's & Co",
        guardians=["A <B>"],
    )
    assert "<b>Kofi</b>" not in body and "&lt;b&gt;Kofi&lt;/b&gt;" in body
    assert "St Mary&#x27;s &amp; Co" in body and "A &lt;B&gt;" in body


def test_report_cards_carry_the_school_photo(
    client, db, monkeypatch, tmp_path, school, exm_manager, world
):
    """A student's School photo prints on the card unless the Exams setting
    turns photos off. It is read at printing time, not frozen."""
    import io
    import uuid

    from PIL import Image

    from api.v1.exams.models import ExmReportSet
    from api.v1.exams.report_contexts import card_pdf_ctx
    from api.v1.school.services import photos
    from core import storage

    monkeypatch.setattr(storage, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_r2_configured", lambda: False)
    h = exm_manager["headers"]
    fill_term(client, h, world)
    rs = _create(client, h, world)
    ama = _report(rs, "Ama")
    buf = io.BytesIO()
    Image.new("RGB", (400, 500), (10, 120, 200)).save(buf, format="JPEG")
    photos.set_photo(
        db,
        uuid.UUID(ama["student"]["id"]),
        buf.getvalue(),
        company_id=school.id,
        actor_id=None,
    )

    def cards():
        row = db.get(ExmReportSet, uuid.UUID(rs["id"]))
        db.refresh(row)
        ctx = card_pdf_ctx(db, company_id=school.id, rs=row, reports=row.reports)
        return {c["data"]["student"]["name"]: c.get("photo") for c in ctx["cards"]}

    printed = cards()
    assert printed[ama["student"]["name"]].startswith("data:image/jpeg;base64,")
    assert sum(1 for p in printed.values() if p) == 1
    _is_pdf(client.get(f"{E}/report-sets/{rs['id']}/pdf", headers=h))

    settings = client.get(f"{E}/settings", headers=h).json()
    assert settings["report_card_photos"] is True
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={
            "class_score_weight": settings["class_score_weight"],
            "exam_weight": settings["exam_weight"],
            "pass_mark": settings["pass_mark"],
            "report_card_photos": False,
        },
    )
    assert r.status_code == 200 and r.json()["report_card_photos"] is False, r.text
    assert not any(cards().values())
    # Leaving the field out keeps it as it is.
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={
            "class_score_weight": settings["class_score_weight"],
            "exam_weight": settings["exam_weight"],
            "pass_mark": settings["pass_mark"],
        },
    )
    assert r.json()["report_card_photos"] is False
