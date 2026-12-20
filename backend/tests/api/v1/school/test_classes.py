"""Classes and enrollments: capacity, one class a year, moving, promotion."""

from .conftest import S, new_student, post, thread


def _enrol(client, headers, class_id, student_ids, status=201, **extra):
    return post(
        client,
        headers,
        f"/classes/{class_id}/enrollments",
        {"student_ids": student_ids, **extra},
        status=status,
    )


def test_class_names_are_unique_within_a_year_only(client, manager, setup):
    h = manager["headers"]
    r = client.post(
        f"{S}/classes",
        headers=h,
        json={
            "name": "primary 3a",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    assert r.status_code == 409
    assert setup["p3a_next"]["name"] == "Primary 3A", "same name, next year: fine"


def test_capacity_and_one_class_per_year(client, manager, setup):
    h = manager["headers"]
    p3a = setup["p3a"]["id"]
    kids = [new_student(client, h)["id"] for _ in range(4)]
    r = client.post(
        f"{S}/classes/{p3a}/enrollments", headers=h, json={"student_ids": kids}
    )
    assert r.status_code == 422 and "full" in r.text, "4 into 3 places"
    result = _enrol(client, h, p3a, kids[:3])
    assert result["enrolled"] == 3

    other = post(
        client,
        h,
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    result = _enrol(client, h, other["id"], [kids[0], kids[3]])
    assert result["enrolled"] == 1
    assert "Use Move class" in result["failed"][0]["reason"]

    r = client.patch(f"{S}/classes/{p3a}", headers=h, json={"capacity": 2})
    assert r.status_code == 422 and "capacity" in r.text


def test_enrollment_dates_stay_inside_the_year(client, manager, setup):
    h = manager["headers"]
    kid = new_student(client, h)["id"]
    r = client.post(
        f"{S}/classes/{setup['p3a']['id']}/enrollments",
        headers=h,
        json={"student_ids": [kid], "enrolled_on": "2027-01-01"},
    )
    assert r.status_code == 422 and "enrolled_on" in r.text


def test_move_to_another_class_the_same_year(client, manager, setup):
    h = manager["headers"]
    kid = new_student(
        client, h, class_id=setup["p3a"]["id"], admission_date="2025-09-01"
    )
    p3b = post(
        client,
        h,
        "/classes",
        {
            "name": "Primary 3B",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    enrollment_id = kid["current_class"]["enrollment_id"]
    r = client.post(
        f"{S}/enrollments/{enrollment_id}/move",
        headers=h,
        json={"target_class_id": setup["p4a"]["id"], "moved_on": "2026-01-10"},
    )
    assert r.status_code == 422, "next year's class is promotion, not a move"
    r = client.post(
        f"{S}/enrollments/{enrollment_id}/move",
        headers=h,
        json={"target_class_id": p3b["id"], "moved_on": "2026-01-10"},
    )
    assert r.status_code == 204, r.text
    got = client.get(f"{S}/students/{kid['id']}", headers=h).json()
    assert got["current_class"]["name"] == "Primary 3B"
    assert {e["status"] for e in got["enrollments"]} == {"active", "moved"}
    assert "Moved from Primary 3A to Primary 3B" in thread(
        client, h, "sch_students", kid["id"]
    )


def test_promotion_repeat_and_graduation(client, manager, setup):
    h = manager["headers"]
    p3a = setup["p3a"]["id"]
    a, b, c = (
        new_student(client, h, admission_date="2025-09-01")["id"] for _ in range(3)
    )
    _enrol(client, h, p3a, [a, b, c], enrolled_on="2025-09-01")

    r = client.post(
        f"{S}/classes/{p3a}/promote",
        headers=h,
        json={
            "action": "promote",
            "student_ids": [a],
            "target_class_id": setup["p3a_next"]["id"],
        },
    )
    assert r.status_code == 422, "promotion goes up a grade level"

    r = client.post(
        f"{S}/classes/{p3a}/promote",
        headers=h,
        json={
            "action": "promote",
            "student_ids": [a],
            "target_class_id": setup["p4a"]["id"],
        },
    )
    assert r.status_code == 200 and r.json()["moved"] == 1
    r = client.post(
        f"{S}/classes/{p3a}/promote",
        headers=h,
        json={
            "action": "repeat",
            "student_ids": [b],
            "target_class_id": setup["p3a_next"]["id"],
        },
    )
    assert r.json()["moved"] == 1
    r = client.post(
        f"{S}/classes/{p3a}/promote",
        headers=h,
        json={"action": "complete", "student_ids": [c, a]},
    )
    body = r.json()
    assert body["moved"] == 1 and body["failed"][0]["id"] == a, "a was already promoted"

    student_a = client.get(f"{S}/students/{a}", headers=h).json()
    assert [e["status"] for e in student_a["enrollments"]] == ["active", "promoted"]
    student_c = client.get(f"{S}/students/{c}", headers=h).json()
    assert student_c["status"] == "graduated" and student_c["left_on"]
    past = client.get(
        f"{S}/classes/{p3a}/students", headers=h, params={"include_past": True}
    ).json()
    assert {s["status"] for s in past} == {"promoted", "repeated", "completed"}
    assert "Promoted to Primary 4A" in thread(client, h, "sch_classes", p3a)


def test_left_students_cannot_be_enrolled(client, manager, setup):
    h = manager["headers"]
    kid = new_student(client, h)["id"]
    client.patch(f"{S}/students/{kid}", headers=h, json={"status": "transferred"})
    result = _enrol(client, h, setup["p3a"]["id"], [kid])
    assert (
        result["enrolled"] == 0
        and "not an active student" in result["failed"][0]["reason"]
    )


def test_classes_with_history_are_not_deleted(client, manager, setup):
    h = manager["headers"]
    _enrol(client, h, setup["p3a"]["id"], [new_student(client, h)["id"]])
    r = client.post(
        f"{S}/classes/bulk-delete",
        headers=h,
        json={"ids": [setup["p3a"]["id"], setup["p3a_next"]["id"]]},
    )
    assert (
        r.json()["deleted"] == 1 and r.json()["failed"][0]["id"] == setup["p3a"]["id"]
    )


def test_class_list_filters_and_sorts(client, manager, setup):
    h = manager["headers"]
    r = client.get(
        f"{S}/classes",
        headers=h,
        params={"academic_year_id": setup["next_year"]["id"], "sort": "-grade_level"},
    )
    assert [c["name"] for c in r.json()["items"]] == ["Primary 4A", "Primary 3A"]
    r = client.get(f"{S}/classes", headers=h, params={"sort": "student_count"})
    assert r.status_code == 200


def test_one_class_per_level_adds_only_what_is_missing(client, manager, setup):
    h = manager["headers"]
    year = setup["this_year"]["id"]
    r = client.post(f"{S}/classes/one-per-level?academic_year_id={year}", headers=h)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["created"] == ["Primary 4"]
    assert [s["label"] for s in result["skipped"]] == ["Primary 3"]

    again = client.post(
        f"{S}/classes/one-per-level?academic_year_id={year}", headers=h
    ).json()
    assert again["created"] == []


def test_one_class_per_level_needs_create(client, viewer, setup):
    year = setup["this_year"]["id"]
    r = client.post(
        f"{S}/classes/one-per-level?academic_year_id={year}", headers=viewer["headers"]
    )
    assert r.status_code == 403
