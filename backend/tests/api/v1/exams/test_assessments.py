"""Assessments: the form's rules, the list, deletes and the audit trail."""

from .conftest import E, get_sheet, mark, new_assessment, post, save_scores, thread


def test_create_rules(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term = world["cs"]["Mathematics"], world["term"]
    a = new_assessment(
        client, h, maths, term, "Class test", "  Test   1 ", 20, date="2026-01-12"
    )
    assert a["name"] == "Test 1"
    assert a["component"] == "class_score"
    assert a["school_class"]["name"] == "Primary 3A"
    assert a["subject"]["name"] == "Mathematics"
    assert (a["scores_entered"], a["scores_expected"]) == (0, 3)
    assert a["can_edit"] is True and a["locked"] is False
    assert "Assessment created: Class test, out of 20" in thread(
        client, h, "exm_assessments", a["id"]
    )

    r = new_assessment(client, h, maths, term, "Class test", "test 1", 10, status=422)
    assert "already exists for Mathematics in Term 2" in str(r)
    # The same name in another subject or term is fine.
    new_assessment(client, h, world["cs"]["English"], term, "Class test", "Test 1", 10)
    new_assessment(
        client, h, maths, world["terms"]["Term 1"], "Class test", "Test 1", 10
    )

    r = new_assessment(
        client,
        h,
        maths,
        term,
        "Class test",
        "Test 2",
        10,
        date="2026-05-01",
        status=422,
    )
    assert "Date must be within Term 2" in str(r)
    new_assessment(client, h, maths, term, "Homework", "HW", 0, status=422)
    new_assessment(client, h, maths, term, "Homework", "HW", 1001, status=422)
    new_assessment(client, h, maths, term, "Homework", "HW", 10.555, status=422)
    new_assessment(client, h, maths, term, "Homework", "   ", 10, status=422)


def test_term_must_belong_to_the_class_year(client, manager, exm_manager, world):
    last_year = post(
        client,
        manager["headers"],
        "/academic-years",
        {
            "name": "2024/25",
            "start_date": "2024-09-01",
            "end_date": "2025-07-31",
            "terms": [
                {
                    "name": "Term 1",
                    "sequence": 1,
                    "start_date": "2024-09-01",
                    "end_date": "2024-12-15",
                }
            ],
        },
    )
    other_term = last_year["terms"][0]["id"]
    r = new_assessment(
        client,
        exm_manager["headers"],
        world["cs"]["Mathematics"],
        other_term,
        "Class test",
        "T",
        10,
        status=422,
    )
    assert "2025/26" in str(r)


def test_edit_and_max_marks_below_an_entered_score(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term = world["cs"]["Mathematics"], world["term"]
    a = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    save_scores(client, h, maths, term, [mark(a, world["kids"]["Ama"], 18)])
    r = client.patch(f"{E}/assessments/{a['id']}", headers=h, json={"max_marks": 15})
    assert r.status_code == 422
    assert "can't be below a score already entered (18 for Ama Owusu)" in r.text
    r = client.patch(
        f"{E}/assessments/{a['id']}",
        headers=h,
        json={"max_marks": 25, "name": "Mid-term quiz", "date": "2026-02-02"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["max_marks"] == 25 and r.json()["scores_entered"] == 1
    r = client.patch(f"{E}/assessments/{a['id']}", headers=h, json={"name": None})
    assert r.status_code == 422 and "Name is required" in r.text
    trail = thread(client, h, "exm_assessments", a["id"])
    assert "Mid-term quiz" in trail


def test_list_search_filters_sort_and_bulk_delete(
    client, exm_manager, maths_teacher, world
):
    h = exm_manager["headers"]
    maths, english, term = (
        world["cs"]["Mathematics"],
        world["cs"]["English"],
        world["term"],
    )
    a1 = new_assessment(
        client, h, maths, term, "Class test", "Algebra 100%", 20, date="2026-01-10"
    )
    a2 = new_assessment(
        client, h, english, term, "End of term exam", "Final", 100, date="2026-03-30"
    )
    new_assessment(client, h, english, term, "Homework", "Essay_1", 10)
    save_scores(client, h, maths, term, [mark(a1, world["kids"]["Kofi"], 12)])

    def names(**params):
        r = client.get(f"{E}/assessments", headers=h, params=params)
        assert r.status_code == 200, r.text
        return [row["name"] for row in r.json()["items"]]

    assert names() == [
        "Final",
        "Algebra 100%",
        "Essay_1",
    ]  # newest date first, undated last
    assert names(q="%") == ["Algebra 100%"]
    assert names(q="_") == ["Essay_1"]
    assert names(q="primary 3a") and len(names(q="primary 3a")) == 3
    assert names(class_subject_id=english) == ["Final", "Essay_1"]
    assert names(subject_id=world["subjects"]["Mathematics"]["id"]) == ["Algebra 100%"]
    assert names(sort="name") == ["Algebra 100%", "Essay_1", "Final"]
    assert names(sort="-max_marks")[0] == "Final"
    assert names(sort="-entered")[0] == "Algebra 100%"
    r = client.get(
        f"{E}/assessments", headers=maths_teacher["headers"], params={"mine": True}
    )
    assert [row["name"] for row in r.json()["items"]] == ["Algebra 100%"]

    r = client.post(
        f"{E}/assessments/bulk-delete", headers=h, json={"ids": [a1["id"], a2["id"]]}
    )
    assert r.status_code == 200 and r.json()["deleted"] == 2
    assert names() == ["Essay_1"]
    trail = thread(client, h, "sch_classes", world["class_id"])
    assert (
        "Assessment deleted: Mathematics · Algebra 100% (Term 2), with 1 score."
        in trail
    )
    r = client.get(f"{E}/assessments/{a1['id']}", headers=h)
    assert r.status_code == 404


def test_deleting_an_assessment_takes_its_scores(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term = world["cs"]["Mathematics"], world["term"]
    a = new_assessment(client, h, maths, term, "Class test", "T1", 10)
    save_scores(client, h, maths, term, [mark(a, world["kids"]["Kofi"], 5)])
    r = client.delete(f"{E}/assessments/{a['id']}", headers=h)
    assert r.status_code == 204
    sheet = get_sheet(client, h, maths, term)
    assert sheet["assessments"] == []
    assert all(not s["scores"] for s in sheet["students"])


def test_class_subject_options(client, exm_manager, maths_teacher, world):
    r = client.get(f"{E}/class-subjects/options", headers=maths_teacher["headers"])
    rows = {o["subject"]["name"]: o for o in r.json()}
    assert set(rows) == {"Mathematics", "English", "French"}
    assert rows["Mathematics"]["can_score"] is True
    assert rows["English"]["can_score"] is False
    assert rows["French"]["is_elective"] is True
    assert rows["Mathematics"]["name"] == "Primary 3A · Mathematics"
    r = client.get(
        f"{E}/class-subjects/options",
        headers=maths_teacher["headers"],
        params={"mine": True, "term_id": world["term"]},
    )
    assert [o["subject"]["name"] for o in r.json()] == ["Mathematics"]
    r = client.get(f"{E}/class-subjects/options", headers=exm_manager["headers"])
    assert all(o["can_score"] for o in r.json())
