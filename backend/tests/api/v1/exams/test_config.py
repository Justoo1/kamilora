"""Configuration: seeding a school's defaults once, weights, assessment
types, grading scales (no gaps, no overlaps, one default) and the comment
bank."""

from .conftest import E, thread


def test_first_read_seeds_the_defaults_once(client, exm_manager):
    h = exm_manager["headers"]
    s = client.get(f"{E}/settings", headers=h).json()
    assert (s["class_score_weight"], s["exam_weight"], s["pass_mark"]) == (30, 70, 50)
    assert s["default_scale"]["name"] == "Standard"
    types = client.get(f"{E}/assessment-types", headers=h).json()
    assert [t["name"] for t in types] == [
        "Class test",
        "Homework",
        "Project",
        "Mid-term test",
        "End of term exam",
    ]
    assert types[-1]["component"] == "exam"
    scales = client.get(f"{E}/grading-scales", headers=h).json()
    assert len(scales) == 1 and scales[0]["is_default"]
    bands = scales[0]["bands"]
    assert [b["grade"] for b in bands][:2] == ["A1", "B2"]
    assert bands[0]["max_score"] == 100 and bands[1]["max_score"] == 74.99
    comments = client.get(f"{E}/comment-templates", headers=h).json()
    assert len(comments) == 10

    # Reading again seeds nothing more.
    assert len(client.get(f"{E}/assessment-types", headers=h).json()) == 5
    assert len(client.get(f"{E}/grading-scales", headers=h).json()) == 1
    assert len(client.get(f"{E}/comment-templates", headers=h).json()) == 10


def test_weights_must_add_up_to_100(client, exm_manager):
    h = exm_manager["headers"]
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={"class_score_weight": 40, "exam_weight": 50, "pass_mark": 50},
    )
    assert r.status_code == 422
    assert "add up to 100" in r.text
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={"class_score_weight": 40, "exam_weight": 60, "pass_mark": 45.5},
    )
    assert r.status_code == 200, r.text
    assert r.json()["class_score_weight"] == 40
    assert r.json()["pass_mark"] == 45.5
    # The default scale went (default_scale_id omitted = none).
    assert r.json()["default_scale"] is None
    r = client.put(
        f"{E}/settings",
        headers=h,
        json={"class_score_weight": 40, "exam_weight": 60, "pass_mark": 101},
    )
    assert r.status_code == 422


def test_assessment_types(client, exm_manager, world):
    h = exm_manager["headers"]
    r = client.post(
        f"{E}/assessment-types",
        headers=h,
        json={"name": "  class   TEST ", "component": "exam"},
    )
    assert r.status_code == 422
    assert "already exists" in r.text
    r = client.post(
        f"{E}/assessment-types",
        headers=h,
        json={"name": "Quiz", "component": "class_score"},
    )
    assert r.status_code == 201, r.text
    quiz = r.json()
    r = client.patch(
        f"{E}/assessment-types/{quiz['id']}", headers=h, json={"is_active": False}
    )
    assert r.json()["is_active"] is False
    names = [t["name"] for t in client.get(f"{E}/assessment-types", headers=h).json()]
    assert "Quiz" not in names
    names = [
        t["name"]
        for t in client.get(
            f"{E}/assessment-types", headers=h, params={"include_inactive": True}
        ).json()
    ]
    assert "Quiz" in names
    # An inactive type can't be used for a new assessment.
    r = client.post(
        f"{E}/assessments",
        headers=h,
        json={
            "class_subject_id": world["cs"]["Mathematics"],
            "term_id": world["term"],
            "type_id": quiz["id"],
            "name": "Quiz 1",
            "max_marks": 10,
        },
    )
    assert r.status_code == 422 and "inactive" in r.text

    # A type in use can't be deleted.
    test_type = next(
        t
        for t in client.get(f"{E}/assessment-types", headers=h).json()
        if t["name"] == "Class test"
    )
    r = client.post(
        f"{E}/assessments",
        headers=h,
        json={
            "class_subject_id": world["cs"]["Mathematics"],
            "term_id": world["term"],
            "type_id": test_type["id"],
            "name": "Test 1",
            "max_marks": 10,
        },
    )
    assert r.status_code == 201, r.text
    r = client.delete(f"{E}/assessment-types/{test_type['id']}", headers=h)
    assert r.status_code == 409 and "used by 1 assessment" in r.text
    r = client.delete(f"{E}/assessment-types/{quiz['id']}", headers=h)
    assert r.status_code == 204


def _scale(name="Primary", bands=None, **extra):
    return {
        "name": name,
        "bands": bands
        or [
            {"grade": "A", "min_score": 80, "interpretation": "Excellent", "points": 1},
            {"grade": "B", "min_score": 65, "interpretation": "Good", "points": 2},
            {"grade": "C", "min_score": 50, "interpretation": "Fair", "points": 3},
            {"grade": "F", "min_score": 0, "interpretation": "Fail", "points": 4},
        ],
        "grade_level_ids": [],
        "show_aggregate": False,
        "aggregate_subject_ids": [],
        "aggregate_best_of": 0,
        "is_default": False,
        **extra,
    }


def test_scale_bands_have_no_gaps_and_no_duplicates(client, exm_manager):
    h = exm_manager["headers"]
    client.get(f"{E}/settings", headers=h)
    r = client.post(
        f"{E}/grading-scales",
        headers=h,
        json=_scale(
            bands=[{"grade": "A", "min_score": 50}, {"grade": "a", "min_score": 50}]
        ),
    )
    assert r.status_code == 422
    body = r.json()
    text = r.text
    assert "must start at 0" in text
    assert "listed twice" in text
    assert "already starts at 50" in text
    assert body  # every problem at once
    r = client.post(f"{E}/grading-scales", headers=h, json=_scale(name="standard"))
    assert r.status_code == 422 and "already exists" in r.text
    r = client.post(
        f"{E}/grading-scales",
        headers=h,
        json=_scale(
            bands=[{"grade": "A", "min_score": 74.5}, {"grade": "F", "min_score": 0}]
        ),
    )
    assert r.status_code == 201, r.text
    bands = r.json()["bands"]
    assert bands[0]["max_score"] == 100
    assert bands[1]["max_score"] == 74.49


def test_scale_grade_levels_default_and_audit(client, exm_manager, manager, setup):
    h = exm_manager["headers"]
    p3 = setup["p3"]["id"]
    r = client.post(f"{E}/grading-scales", headers=h, json=_scale(grade_level_ids=[p3]))
    assert r.status_code == 201, r.text
    primary = r.json()
    assert [g["name"] for g in primary["grade_levels"]] == ["Primary 3"]
    r = client.post(
        f"{E}/grading-scales",
        headers=h,
        json=_scale(name="Other", grade_level_ids=[p3]),
    )
    assert r.status_code == 422 and "already uses the Primary scale" in r.text

    # Swap two grades between bands in one save, and change a band.
    body = _scale(
        grade_level_ids=[p3],
        bands=[
            {"grade": "B", "min_score": 80, "points": 1},
            {"grade": "A", "min_score": 65, "points": 2},
            {"grade": "C", "min_score": 50, "points": 3},
            {"grade": "F", "min_score": 0, "points": 5},
        ],
        is_default=True,
    )
    r = client.put(f"{E}/grading-scales/{primary['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert [b["grade"] for b in r.json()["bands"]] == ["B", "A", "C", "F"]
    assert r.json()["is_default"] is True
    trail = thread(client, h, "exm_grading_scales", primary["id"])
    assert "Grading scale created" in trail
    assert "Band A from 80" in trail and "→ B from 80" in trail
    assert "Made the school's default scale" in trail

    # The default can't be deleted, nor stop being the default by itself.
    r = client.delete(f"{E}/grading-scales/{primary['id']}", headers=h)
    assert r.status_code == 409 and "default scale" in r.text
    body["is_default"] = False
    r = client.put(f"{E}/grading-scales/{primary['id']}", headers=h, json=body)
    assert r.status_code == 422
    standard = next(
        s
        for s in client.get(f"{E}/grading-scales", headers=h).json()
        if s["name"] == "Standard"
    )
    assert standard["is_default"] is False
    r = client.delete(f"{E}/grading-scales/{standard['id']}", headers=h)
    assert r.status_code == 204


def test_aggregate_needs_subjects_and_points(client, exm_manager):
    h = exm_manager["headers"]
    client.get(f"{E}/settings", headers=h)
    r = client.post(
        f"{E}/grading-scales",
        headers=h,
        json=_scale(
            show_aggregate=True,
            bands=[
                {"grade": "A", "min_score": 50},
                {"grade": "F", "min_score": 0, "points": 9},
            ],
        ),
    )
    assert r.status_code == 422
    assert "best subjects count" in r.text
    assert "needs points" in r.text


def test_comment_bank(client, exm_manager):
    h = exm_manager["headers"]
    r = client.post(
        f"{E}/comment-templates",
        headers=h,
        json={"kind": "head", "min_average": 60, "max_average": 50, "body": "x"},
    )
    assert r.status_code == 422 and "at least the lowest" in r.text
    r = client.post(
        f"{E}/comment-templates",
        headers=h,
        json={
            "kind": "head",
            "min_average": 90,
            "max_average": 100,
            "body": "  Superb.  ",
        },
    )
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["body"] == "Superb."
    r = client.patch(
        f"{E}/comment-templates/{row['id']}", headers=h, json={"max_average": 80}
    )
    assert r.status_code == 422
    r = client.patch(
        f"{E}/comment-templates/{row['id']}", headers=h, json={"is_active": False}
    )
    assert r.json()["is_active"] is False
    heads = client.get(
        f"{E}/comment-templates", headers=h, params={"kind": "head"}
    ).json()
    assert all(t["kind"] == "head" for t in heads) and row["id"] not in [
        t["id"] for t in heads
    ]
    r = client.delete(f"{E}/comment-templates/{row['id']}", headers=h)
    assert r.status_code == 204
