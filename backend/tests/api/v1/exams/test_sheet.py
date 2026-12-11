"""The score sheet: who is on it, validation, saving and the audit trail."""

from datetime import date

from .conftest import (
    E,
    broadsheet,
    get_sheet,
    mark,
    new_assessment,
    post,
    save_scores,
    thread,
)


def _names(sheet, in_class=True):
    return [s["full_name"] for s in sheet["students"] if s["in_class"] is in_class]


def test_sheet_lists_the_roster_and_computes_results(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    x = new_assessment(client, h, maths, term, "End of term exam", "Exam", 100)
    sheet = save_scores(
        client,
        h,
        maths,
        term,
        [
            mark(t, kids["Kofi"], 15),
            mark(x, kids["Kofi"], 60),
            mark(t, kids["Ama"], 18, remark="Neat work"),
            mark(x, kids["Ama"], 80),
            mark(t, kids["Yaw"], status="absent"),
        ],
    )
    assert _names(sheet) == ["Yaw Boateng", "Kofi Mensah", "Ama Owusu"]  # by surname
    assert [c["name"] for c in sheet["assessments"]] == ["Test 1", "Exam"]
    assert sheet["can_edit"] is True and sheet["read_only_reason"] is None
    assert (sheet["class_score_weight"], sheet["exam_weight"]) == (30, 70)
    by = {s["full_name"]: s for s in sheet["students"]}
    kofi = by["Kofi Mensah"]["result"]
    # 15/20 → 22.5 of 30; 60/100 → 42 of 70.
    assert (kofi["class_score"], kofi["exam_score"], kofi["total"]) == (
        22.5,
        42.0,
        64.5,
    )
    ama = by["Ama Owusu"]["result"]
    assert (ama["class_score"], ama["exam_score"], ama["total"]) == (27.0, 56.0, 83.0)
    assert ama["grade"] == "A1" and ama["position"] == 1 and kofi["position"] == 2
    yaw = by["Yaw Boateng"]["result"]
    assert (
        yaw["class_score"] == 0.0 and yaw["exam_score"] is None and yaw["missing"] == 1
    )
    assert by["Ama Owusu"]["scores"][t["id"]] == {
        "status": "scored",
        "score": 18.0,
        "remark": "Neat work",
    }
    assert by["Yaw Boateng"]["scores"][t["id"]]["status"] == "absent"


def test_elective_sheet_has_only_its_takers(client, exm_manager, world):
    h = exm_manager["headers"]
    french, term, kids = world["cs"]["French"], world["term"], world["kids"]
    a = new_assessment(client, h, french, term, "Class test", "Dictée", 10)
    sheet = get_sheet(client, h, french, term)
    assert sheet["is_elective"] is True
    assert _names(sheet) == ["Ama Owusu"]
    r = client.put(
        f"{E}/sheet",
        headers=h,
        params={"class_subject_id": french, "term_id": term},
        json={"scores": [mark(a, kids["Kofi"], 5)]},
    )
    assert r.status_code == 422
    assert "Kofi Mensah doesn't take French in Primary 3A in Term 2." in r.text


def test_validation_lists_every_problem_at_once(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, english, term, kids = (
        world["cs"]["Mathematics"],
        world["cs"]["English"],
        world["term"],
        world["kids"],
    )
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    other = new_assessment(client, h, english, term, "Class test", "Spelling", 20)
    r = client.put(
        f"{E}/sheet",
        headers=h,
        params={"class_subject_id": maths, "term_id": term},
        json={
            "scores": [
                mark(t, kids["Kofi"], 21),
                mark(t, kids["Ama"], 5),
                mark(t, kids["Ama"], 6),
                mark(other, kids["Yaw"], 3),
            ]
        },
    )
    assert r.status_code == 422
    fields = r.json()["details"]["fields"]
    assert fields["scores.0.score"] == "Kofi Mensah, Test 1: score can't be above 20."
    assert fields["scores.2"] == "This score is listed twice."
    assert fields["scores.3.assessment_id"] == "That assessment is not on this sheet."
    # Nothing was saved.
    assert all(not s["scores"] for s in get_sheet(client, h, maths, term)["students"])


def test_score_shape_rules(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kofi = world["cs"]["Mathematics"], world["term"], world["kids"]["Kofi"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    for cell in (
        {**mark(t, kofi, 5), "score": None},  # scored needs a score
        {**mark(t, kofi, status="absent"), "score": 3},  # absent has none
        mark(t, kofi, -1),
        mark(t, kofi, 5.555),
    ):
        r = client.put(
            f"{E}/sheet",
            headers=h,
            params={"class_subject_id": maths, "term_id": term},
            json={"scores": [cell]},
        )
        assert r.status_code == 422, cell


def test_changes_are_noted_and_cleared_cells_removed(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    save_scores(client, h, maths, term, [mark(t, kids["Kofi"], 12)])
    save_scores(client, h, maths, term, [mark(t, kids["Kofi"], 12)])  # no change
    save_scores(
        client,
        h,
        maths,
        term,
        [mark(t, kids["Kofi"], 14.5), mark(t, kids["Ama"], status="exempt")],
    )
    sheet = save_scores(client, h, maths, term, [mark(t, kids["Kofi"], status=None)])
    kofi = next(s for s in sheet["students"] if s["full_name"] == "Kofi Mensah")
    assert kofi["scores"] == {}
    trail = thread(client, h, "exm_assessments", t["id"])
    assert "Scores (Test 1):\nKofi Mensah — → 12" in trail
    assert "Kofi Mensah 12 → 14.5" in trail
    assert "Ama Owusu — → Exempt" in trail
    assert "Kofi Mensah 14.5 → cleared" in trail
    assert trail.count("Scores (Test 1)") == 3  # the unchanged save wrote nothing


def test_moved_student_leaves_the_sheet_but_keeps_scores(
    client, manager, exm_manager, world, setup
):
    h = exm_manager["headers"]
    maths, term, yaw = world["cs"]["Mathematics"], world["term"], world["kids"]["Yaw"]
    t1 = world["terms"]["Term 1"]
    old = new_assessment(client, h, maths, t1, "Class test", "Autumn test", 20)
    a = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    save_scores(client, h, maths, t1, [mark(old, yaw, 11)])
    save_scores(client, h, maths, term, [mark(a, yaw, 9)])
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
        f"/school/enrollments/{yaw['current_class']['enrollment_id']}/move",
        headers=manager["headers"],
        json={"target_class_id": p3b["id"], "moved_on": "2026-01-10"},
    )
    assert r.status_code == 204, r.text

    sheet = get_sheet(client, h, maths, term)
    assert "Yaw Boateng" not in _names(sheet)
    assert _names(sheet, in_class=False) == ["Yaw Boateng"]
    off = next(s for s in sheet["students"] if not s["in_class"])
    assert off["result"]["position"] is None and off["scores"][a["id"]]["score"] == 9.0
    r = client.put(
        f"{E}/sheet",
        headers=h,
        params={"class_subject_id": maths, "term_id": term},
        json={"scores": [mark(a, yaw, 10)]},
    )
    assert r.status_code == 422
    assert "Yaw Boateng doesn't take Mathematics in Primary 3A in Term 2." in r.text
    # Term 1 ended before the move: he is still on that sheet.
    assert "Yaw Boateng" in _names(get_sheet(client, h, maths, t1))
    # The broadsheet leaves him out of Term 2.
    sheet = broadsheet(client, h, world["class_id"], term)
    assert [s["full_name"] for s in sheet["students"]] == ["Kofi Mensah", "Ama Owusu"]


def test_student_who_left_or_was_promoted(client, db, manager, exm_manager, world):
    from api.v1.school.models import EnrollmentStatus, SchEnrollment

    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    r = client.post(
        f"/school/enrollments/{kids['Kofi']['current_class']['enrollment_id']}/end",
        headers=manager["headers"],
        json={"ended_on": "2026-01-12"},
    )
    assert r.status_code == 204, r.text
    # Ama finished the year with the class during the term (promoted early):
    # she stays on the class's roster for it.
    enr = db.get(SchEnrollment, kids["Ama"]["current_class"]["enrollment_id"])
    enr.status = EnrollmentStatus.promoted
    enr.ended_on = date(2026, 3, 1)
    db.commit()
    sheet = get_sheet(client, h, maths, term)
    assert _names(sheet) == ["Yaw Boateng", "Ama Owusu"]
    # A student who joins after the term ended is not on it.
    late = post(
        client,
        manager["headers"],
        "/students",
        {"first_name": "Esi", "last_name": "Adjei"},
    )
    assert "Esi Adjei" not in _names(
        get_sheet(client, h, maths, world["terms"]["Term 1"])
    )
    assert late["id"]


def test_term_and_class_subject_must_match(client, exm_manager, world, setup):
    r = client.get(
        f"{E}/sheet",
        headers=exm_manager["headers"],
        params={
            "class_subject_id": world["cs"]["Mathematics"],
            "term_id": world["term"],
        },
    )
    assert r.status_code == 200
    import uuid

    r = client.get(
        f"{E}/sheet",
        headers=exm_manager["headers"],
        params={"class_subject_id": str(uuid.uuid4()), "term_id": world["term"]},
    )
    assert r.status_code == 404
