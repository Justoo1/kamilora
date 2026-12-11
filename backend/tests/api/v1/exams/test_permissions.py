"""Who may do what in Exams: the three groups, the "own subjects" rule for
Exams Users, administrators, people with no Exams group, and other
companies' records."""

import uuid

import pytest

from .conftest import (
    E,
    fill_term,
    get_sheet,
    make_exm_user,
    mark,
    new_assessment,
    save_scores,
)

ONLY_OWN = "You can only work on the subjects you teach."


def _body(client, headers, world, subject="Mathematics", name="Quiz"):
    types = {
        t["name"]: t["id"]
        for t in client.get(f"{E}/assessment-types", headers=headers).json()
    }
    return {
        "class_subject_id": world["cs"][subject],
        "term_id": world["term"],
        "type_id": types["Class test"],
        "name": name,
        "max_marks": 10,
    }


def test_viewer_reads_only(client, exm_manager, exm_viewer, world):
    v = exm_viewer["headers"]
    a = new_assessment(
        client,
        exm_manager["headers"],
        world["cs"]["Mathematics"],
        world["term"],
        "Class test",
        "T",
        10,
    )
    for path, params in (
        ("/dashboard", None),
        ("/settings", None),
        ("/assessment-types", None),
        ("/grading-scales", None),
        ("/comment-templates", None),
        ("/class-subjects/options", None),
        ("/assessments", None),
        (f"/assessments/{a['id']}", None),
        ("/results/class", {"class_id": world["class_id"], "term_id": world["term"]}),
        ("/report-sets", None),
    ):
        r = client.get(f"{E}{path}", headers=v, params=params)
        assert r.status_code == 200, (path, r.text)
    sheet = get_sheet(client, v, world["cs"]["Mathematics"], world["term"])
    assert sheet["can_edit"] is False
    assert sheet["read_only_reason"] == "You can look at scores but not enter them."
    assert (
        client.post(
            f"{E}/assessments", headers=v, json=_body(client, v, world)
        ).status_code
        == 403
    )
    r = client.put(
        f"{E}/sheet",
        headers=v,
        params={
            "class_subject_id": world["cs"]["Mathematics"],
            "term_id": world["term"],
        },
        json={"scores": [mark(a, world["kids"]["Kofi"], 5)]},
    )
    assert r.status_code == 403
    assert client.delete(f"{E}/assessments/{a['id']}", headers=v).status_code == 403
    assert (
        client.put(
            f"{E}/settings",
            headers=v,
            json={"class_score_weight": 40, "exam_weight": 60, "pass_mark": 50},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{E}/report-sets",
            headers=v,
            json={"class_id": world["class_id"], "term_id": world["term"]},
        ).status_code
        == 403
    )


def test_teacher_works_on_own_subjects_only(
    client, exm_manager, maths_teacher, english_teacher, world
):
    th = maths_teacher["headers"]
    r = client.post(f"{E}/assessments", headers=th, json=_body(client, th, world))
    assert r.status_code == 201, r.text
    mine = r.json()
    assert mine["can_edit"] is True
    r = client.post(
        f"{E}/assessments", headers=th, json=_body(client, th, world, "English")
    )
    assert r.status_code == 403 and ONLY_OWN in r.text
    # Electives with no teacher are a manager's job.
    r = client.post(
        f"{E}/assessments", headers=th, json=_body(client, th, world, "French")
    )
    assert r.status_code == 403

    english = new_assessment(
        client,
        exm_manager["headers"],
        world["cs"]["English"],
        world["term"],
        "Class test",
        "Spelling",
        10,
    )
    r = client.patch(f"{E}/assessments/{english['id']}", headers=th, json={"name": "X"})
    assert r.status_code == 403 and ONLY_OWN in r.text
    seen = client.get(f"{E}/assessments/{english['id']}", headers=th).json()
    assert seen["can_edit"] is False
    sheet = get_sheet(client, th, world["cs"]["English"], world["term"])
    assert sheet["can_edit"] is False and sheet["read_only_reason"] == ONLY_OWN
    r = client.put(
        f"{E}/sheet",
        headers=th,
        params={"class_subject_id": world["cs"]["English"], "term_id": world["term"]},
        json={"scores": [mark(english, world["kids"]["Kofi"], 5)]},
    )
    assert r.status_code == 403 and ONLY_OWN in r.text
    save_scores(
        client,
        th,
        world["cs"]["Mathematics"],
        world["term"],
        [mark(mine, world["kids"]["Kofi"], 5)],
    )
    # No delete, configure or publish for an Exams User.
    assert client.delete(f"{E}/assessments/{mine['id']}", headers=th).status_code == 403
    r = client.post(
        f"{E}/assessment-types",
        headers=th,
        json={"name": "Project", "component": "class_score"},
    )
    assert r.status_code == 403
    # The other teacher can score English but not Maths.
    r = client.patch(
        f"{E}/assessments/{english['id']}",
        headers=english_teacher["headers"],
        json={"name": "Spelling bee"},
    )
    assert r.status_code == 200, r.text


def test_dashboard_shows_the_teachers_subjects(
    client, exm_manager, maths_teacher, world
):
    fill_term(client, exm_manager["headers"], world)
    r = client.get(f"{E}/dashboard", headers=maths_teacher["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["term"]["name"] == "Term 2"
    assert [s["name"] for s in body["my_subjects"]] == ["Primary 3A · Mathematics"]
    assert body["my_subjects"][0]["scores_entered"] == 6
    p3a = next(c for c in body["classes"] if c["school_class"]["name"] == "Primary 3A")
    # Maths and English: 3 students × 2; French: Ama × 2.
    assert (p3a["scores_entered"], p3a["scores_expected"]) == (14, 14)
    # Classes this term, and how many have published term reports.
    assert (body["reports_total"], body["reports_published"]) == (1, 0)


def test_exams_user_without_a_teacher_link_scores_nothing(client, db, school, world):
    user = make_exm_user(db, school, "Exams User")
    r = client.post(
        f"{E}/assessments",
        headers=user["headers"],
        json=_body(client, user["headers"], world),
    )
    assert r.status_code == 403 and ONLY_OWN in r.text


def test_no_exams_group_is_refused(client, exm_outsider):
    for path in ("/dashboard", "/assessments", "/report-sets", "/settings"):
        assert (
            client.get(f"{E}{path}", headers=exm_outsider["headers"]).status_code == 403
        )


def test_administrator_may_do_anything(client, admin_auth_headers):
    r = client.post(
        f"{E}/assessment-types",
        headers=admin_auth_headers,
        json={"name": f"Project {uuid.uuid4().hex[:4]}", "component": "class_score"},
    )
    assert r.status_code == 201, r.text
    assert client.get(f"{E}/dashboard", headers=admin_auth_headers).status_code == 200


@pytest.fixture
def stranger(db):
    """An Exams Manager of another company."""
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    return make_exm_user(db, other, "Exams Manager")


def test_other_companies_records_are_not_found(client, exm_manager, stranger, world):
    h, s = exm_manager["headers"], stranger["headers"]
    fill_term(client, h, world)
    a = client.get(f"{E}/assessments", headers=h).json()["items"][0]
    rs = client.post(
        f"{E}/report-sets",
        headers=h,
        json={"class_id": world["class_id"], "term_id": world["term"]},
    ).json()
    assert client.get(f"{E}/assessments/{a['id']}", headers=s).status_code == 404
    assert (
        client.patch(
            f"{E}/assessments/{a['id']}", headers=s, json={"name": "x"}
        ).status_code
        == 404
    )
    assert client.delete(f"{E}/assessments/{a['id']}", headers=s).status_code == 404
    assert client.get(f"{E}/assessments", headers=s).json()["items"] == []
    params = {"class_subject_id": world["cs"]["Mathematics"], "term_id": world["term"]}
    assert client.get(f"{E}/sheet", headers=s, params=params).status_code == 404
    assert client.get(f"{E}/sheet/export", headers=s, params=params).status_code == 404
    assert (
        client.get(
            f"{E}/results/class",
            headers=s,
            params={"class_id": world["class_id"], "term_id": world["term"]},
        ).status_code
        == 404
    )
    assert client.get(f"{E}/report-sets/{rs['id']}", headers=s).status_code == 404
    assert (
        client.post(f"{E}/report-sets/{rs['id']}/publish", headers=s).status_code == 404
    )
    assert client.get(f"{E}/report-sets/{rs['id']}/pdf", headers=s).status_code == 404
    r = client.post(f"{E}/assessments/bulk-delete", headers=s, json={"ids": [a["id"]]})
    assert r.json()["deleted"] == 0
    assert client.get(f"{E}/report-sets", headers=s).json()["items"] == []
    r = client.get(
        f"{E}/results/student",
        headers=s,
        params={"student_id": world["kids"]["Kofi"]["id"]},
    )
    assert r.status_code == 404
    # Creating against another company's class or term is refused.
    r = client.post(
        f"{E}/report-sets",
        headers=s,
        json={"class_id": world["class_id"], "term_id": world["term"]},
    )
    assert r.status_code in (404, 422)
