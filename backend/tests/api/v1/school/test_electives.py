"""Electives: which students of a class take each elective subject."""

import pytest

from .conftest import S, new_student, post, thread


@pytest.fixture
def p3a(client, manager, setup):
    h = manager["headers"]
    class_id = setup["p3a"]["id"]
    r = client.patch(f"{S}/classes/{class_id}", headers=h, json={"capacity": 10})
    assert r.status_code == 200, r.text
    maths = post(client, h, "/subjects", {"name": "Mathematics", "code": "MATH"})
    french = post(
        client, h, "/subjects", {"name": "French", "code": "FRE", "is_core": False}
    )
    music = post(
        client, h, "/subjects", {"name": "Music", "code": "MUS", "is_core": False}
    )
    r = client.put(
        f"{S}/classes/{class_id}/subjects",
        headers=h,
        json=[
            {"subject_id": maths["id"]},
            {"subject_id": french["id"]},
            {"subject_id": music["id"]},
        ],
    )
    assert r.status_code == 200, r.text
    cs = {row["subject"]["name"]: row["id"] for row in r.json()["subjects"]}
    kids = {
        first: new_student(
            client, h, first_name=first, last_name=last, class_id=class_id
        )
        for first, last in (("Kofi", "Mensah"), ("Ama", "Owusu"))
    }
    return {"id": class_id, "cs": cs, "kids": kids}


def _put(client, headers, p3a, subject, ids, status=200):
    r = client.put(
        f"{S}/classes/{p3a['id']}/electives/{p3a['cs'][subject]}",
        headers=headers,
        json={"student_ids": ids},
    )
    assert r.status_code == status, r.text
    return r.json()


def test_class_electives(client, manager, viewer, p3a):
    h = manager["headers"]
    r = client.get(f"{S}/classes/{p3a['id']}/electives", headers=viewer["headers"])
    assert r.status_code == 200
    assert [(e["subject"]["name"], e["students"]) for e in r.json()] == [
        ("French", []),
        ("Music", []),
    ]
    kofi, ama = p3a["kids"]["Kofi"], p3a["kids"]["Ama"]
    out = _put(client, h, p3a, "French", [kofi["id"], ama["id"], kofi["id"]])
    french = next(e for e in out if e["subject"]["name"] == "French")
    assert [s["name"] for s in french["students"]] == ["Kofi Mensah", "Ama Owusu"]
    _put(client, h, p3a, "French", [ama["id"]])
    trail = thread(client, h, "sch_classes", p3a["id"])
    assert "French elective: added Kofi Mensah, Ama Owusu." in trail
    assert "French elective: removed Kofi Mensah." in trail

    r = _put(client, h, p3a, "Mathematics", [kofi["id"]], status=422)
    assert "Mathematics is a core subject: every student in the class takes it." in str(
        r
    )
    stranger = new_student(client, h, first_name="Esi", last_name="Adjei")
    r = _put(client, h, p3a, "French", [stranger["id"]], status=422)
    assert "Esi Adjei is not in Primary 3A." in str(r)
    # A viewer can't change them.
    _put(client, viewer["headers"], p3a, "Music", [kofi["id"]], status=403)


def test_student_electives(client, manager, viewer, p3a):
    h = manager["headers"]
    kofi = p3a["kids"]["Kofi"]
    r = client.get(f"{S}/students/{kofi['id']}/electives", headers=viewer["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["school_class"]["name"] == "Primary 3A"
    assert [(e["subject"]["name"], e["taken"]) for e in body["electives"]] == [
        ("French", False),
        ("Music", False),
    ]
    r = client.put(
        f"{S}/students/{kofi['id']}/electives",
        headers=h,
        json={"class_subject_ids": [p3a["cs"]["Music"]]},
    )
    assert r.status_code == 200, r.text
    assert [(e["subject"]["name"], e["taken"]) for e in r.json()["electives"]] == [
        ("French", False),
        ("Music", True),
    ]
    assert "Electives in Primary 3A" in thread(client, h, "sch_students", kofi["id"])
    r = client.put(
        f"{S}/students/{kofi['id']}/electives",
        headers=h,
        json={"class_subject_ids": [p3a["cs"]["Mathematics"]]},
    )
    assert r.status_code == 422 and "core subject" in r.text
    r = client.put(
        f"{S}/students/{kofi['id']}/electives",
        headers=viewer["headers"],
        json={"class_subject_ids": []},
    )
    assert r.status_code == 403
    loner = new_student(client, h, first_name="Esi", last_name="Adjei")
    r = client.get(f"{S}/students/{loner['id']}/electives", headers=h)
    assert r.json()["school_class"] is None and r.json()["electives"] == []
    r = client.put(
        f"{S}/students/{loner['id']}/electives",
        headers=h,
        json={"class_subject_ids": [p3a["cs"]["Music"]]},
    )
    assert r.status_code == 422 and "is not in a class" in r.text
