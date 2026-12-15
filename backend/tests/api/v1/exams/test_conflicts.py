"""Two people on one score sheet, and scores entered with no connection."""

from .conftest import E, fill_term, get_sheet, mark, new_assessment, post, thread


def _put(client, headers, cs_id, term_id, body, status=200):
    r = client.put(
        f"{E}/sheet",
        headers=headers,
        params={"class_subject_id": cs_id, "term_id": term_id},
        json=body,
    )
    assert r.status_code == status, r.text
    return r.json()


def _with_base(cell, base):
    return {**cell, "base": base}


def _cell(sheet, kid, assessment):
    student = next(s for s in sheet["students"] if s["id"] == kid["id"])
    return student["scores"].get(assessment["id"])


def test_only_the_cells_somebody_else_changed_are_held_back(
    client, exm_manager, maths_teacher, world
):
    h, th = exm_manager["headers"], maths_teacher["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    _put(
        client,
        h,
        maths,
        term,
        {"scores": [mark(t, kids["Kofi"], 10), mark(t, kids["Ama"], 12)]},
    )
    # The teacher reads the sheet; the manager then changes Kofi's score.
    seen = get_sheet(client, th, maths, term)
    _put(client, h, maths, term, {"scores": [mark(t, kids["Kofi"], 11)]})

    out = _put(
        client,
        th,
        maths,
        term,
        {
            "check_base": True,
            "scores": [
                _with_base(mark(t, kids["Kofi"], 15), _cell(seen, kids["Kofi"], t)),
                _with_base(mark(t, kids["Ama"], 16), _cell(seen, kids["Ama"], t)),
                _with_base(mark(t, kids["Yaw"], 9), _cell(seen, kids["Yaw"], t)),
            ],
        },
    )
    assert out["saved"] == 2
    assert out["conflicts"] == [
        {
            "assessment_id": t["id"],
            "assessment_name": "Test 1",
            "student_id": kids["Kofi"]["id"],
            "student_name": "Kofi Mensah",
            "yours": {"status": "scored", "score": 15.0, "remark": None},
            "theirs": {"status": "scored", "score": 11.0, "remark": None},
        }
    ]
    assert _cell(out, kids["Kofi"], t)["score"] == 11.0
    assert _cell(out, kids["Ama"], t)["score"] == 16.0
    assert _cell(out, kids["Yaw"], t)["score"] == 9.0
    notes = thread(client, h, "exm_assessments", t["id"])
    assert "Kofi Mensah 11 → 15" not in notes

    # Settled by sending the cell again from what is stored now.
    out = _put(
        client,
        th,
        maths,
        term,
        {
            "check_base": True,
            "scores": [
                _with_base(mark(t, kids["Kofi"], 15), out["conflicts"][0]["theirs"])
            ],
        },
    )
    assert out["conflicts"] == [] and _cell(out, kids["Kofi"], t)["score"] == 15.0


def test_same_value_or_a_first_entry_is_no_conflict(
    client, exm_manager, maths_teacher, world
):
    h, th = exm_manager["headers"], maths_teacher["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    # Both entered the same mark for Kofi with nothing there before.
    _put(client, h, maths, term, {"scores": [mark(t, kids["Kofi"], 14)]})
    out = _put(
        client,
        th,
        maths,
        term,
        {
            "check_base": True,
            "scores": [
                _with_base(mark(t, kids["Kofi"], 14), None),
                _with_base(mark(t, kids["Ama"], 13), None),
            ],
        },
    )
    assert out["conflicts"] == [] and out["saved"] == 1

    # Entered by somebody else where the sender saw an empty cell, and a
    # cleared cell the sender still had a mark for.
    _put(client, h, maths, term, {"scores": [mark(t, kids["Yaw"], 5)]})
    _put(client, h, maths, term, {"scores": [mark(t, kids["Ama"], status=None)]})
    out = _put(
        client,
        th,
        maths,
        term,
        {
            "check_base": True,
            "scores": [
                _with_base(mark(t, kids["Yaw"], 8), None),
                _with_base(
                    mark(t, kids["Ama"], status="absent"),
                    {"status": "scored", "score": 13, "remark": None},
                ),
            ],
        },
    )
    assert out["saved"] == 0
    by_kid = {c["student_name"]: c for c in out["conflicts"]}
    assert by_kid["Yaw Boateng"]["theirs"]["score"] == 5.0
    assert by_kid["Ama Owusu"]["theirs"] is None
    assert by_kid["Ama Owusu"]["yours"]["status"] == "absent"


def test_without_check_base_the_last_save_wins(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    _put(client, h, maths, term, {"scores": [mark(t, kids["Kofi"], 10)]})
    out = _put(
        client,
        h,
        maths,
        term,
        {"scores": [_with_base(mark(t, kids["Kofi"], 12), None)]},
    )
    assert out["conflicts"] == [] and _cell(out, kids["Kofi"], t)["score"] == 12.0


def test_offline_scores_are_noted_and_fit_the_sheet(
    client, manager, exm_manager, maths_teacher, world, setup
):
    h, th = exm_manager["headers"], maths_teacher["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    gone = new_assessment(client, h, maths, term, "Class test", "Test 2", 20)
    r = client.delete(f"{E}/assessments/{gone['id']}", headers=h)
    assert r.status_code == 204, r.text
    other = post(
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
        f"/school/enrollments/{kids['Yaw']['current_class']['enrollment_id']}/move",
        headers=manager["headers"],
        json={"target_class_id": other["id"], "moved_on": "2026-01-12"},
    )
    assert r.status_code == 204, r.text

    cells = [
        _with_base(mark(t, kids["Kofi"], 17), None),
        _with_base(mark(t, kids["Yaw"], 12), None),
        _with_base(mark(gone, kids["Ama"], 9), None),
    ]
    # Online, a cell that is no longer on the sheet refuses the save.
    _put(client, th, maths, term, {"check_base": True, "scores": cells}, status=422)
    out = _put(
        client,
        th,
        maths,
        term,
        {
            "check_base": True,
            "recorded_at": "2026-01-14T10:30:00Z",
            "scores": cells,
        },
    )
    assert out["saved"] == 1 and out["conflicts"] == []
    assert out["dropped"] == [
        "Yaw Boateng, Test 1 (no longer takes Mathematics in Primary 3A)",
        "A score for an assessment that has been deleted",
    ]
    notes = thread(client, h, "exm_assessments", t["id"])
    assert "Scores entered with no connection on 14 Jan 2026 at" in notes
    assert "and sent when the device was back online (Test 1):" in notes
    assert "Kofi Mensah — → 17" in notes


def test_locked_scores_are_refused_whole_with_a_code(
    client, exm_manager, maths_teacher, world
):
    h = exm_manager["headers"]
    marks = fill_term(client, h, world)
    r = client.post(
        f"{E}/report-sets",
        headers=h,
        json={"class_id": world["class_id"], "term_id": world["term"]},
    )
    assert r.status_code in (200, 201), r.text
    r = client.post(f"{E}/report-sets/{r.json()['id']}/publish", headers=h)
    assert r.status_code == 200, r.text

    test = marks["Mathematics"]["test"]
    out = _put(
        client,
        maths_teacher["headers"],
        world["cs"]["Mathematics"],
        world["term"],
        {
            "check_base": True,
            "recorded_at": "2026-01-14T10:30:00Z",
            "scores": [
                _with_base(
                    mark(test, world["kids"]["Kofi"], 1),
                    {"status": "scored", "score": 15, "remark": None},
                )
            ],
        },
        status=409,
    )
    assert out["code"] == "scores_locked"
    assert "Term reports for Primary 3A are published" in out["message"]
    sheet = get_sheet(client, h, world["cs"]["Mathematics"], world["term"])
    assert _cell(sheet, world["kids"]["Kofi"], test)["score"] == 15.0
