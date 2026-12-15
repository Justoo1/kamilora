"""The score sheets a device keeps for working with no connection."""

from .conftest import E, mark, new_assessment, save_scores


def _bundle(client, headers, scope="mine", status=200):
    r = client.get(f"{E}/offline/bundle", headers=headers, params={"scope": scope})
    assert r.status_code == status, r.text
    return r.json()


def _subjects(bundle):
    return [s["subject"]["name"] for s in bundle["sheets"]]


def test_teacher_gets_the_sheets_they_may_score(
    client, exm_manager, exm_viewer, exm_outsider, maths_teacher, world
):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    save_scores(client, h, maths, term, [mark(t, kids["Kofi"], 14)])
    # A Term 1 assessment is not part of the term in progress.
    new_assessment(client, h, maths, world["terms"]["Term 1"], "Class test", "Old", 20)

    b = _bundle(client, maths_teacher["headers"])
    assert b["term"]["name"] == "Term 2"
    assert _subjects(b) == ["Mathematics"]
    sheet = b["sheets"][0]
    assert sheet["can_edit"] is True and sheet["locked"] is False
    assert [a["name"] for a in sheet["assessments"]] == ["Test 1"]
    kofi = next(s for s in sheet["students"] if s["id"] == kids["Kofi"]["id"])
    assert kofi["scores"][t["id"]]["score"] == 14.0
    # Asking for every class changes nothing for a teacher of one subject.
    assert _subjects(_bundle(client, maths_teacher["headers"], "all")) == [
        "Mathematics"
    ]

    # A manager teaches nothing ("mine" is empty) but may score everything.
    assert _subjects(_bundle(client, h, "mine")) == []
    assert _subjects(_bundle(client, h, "all")) == ["English", "French", "Mathematics"]
    # A viewer can't enter scores, so there is nothing to keep.
    assert _bundle(client, exm_viewer["headers"], "all")["sheets"] == []
    _bundle(client, exm_outsider["headers"], status=403)


def test_no_sheets_between_terms(client, monkeypatch, maths_teacher, world):
    from datetime import date

    from api.v1.exams.services import common

    monkeypatch.setattr(
        common, "company_today", lambda db, company_id: date(2026, 4, 10)
    )
    b = _bundle(client, maths_teacher["headers"])
    assert b["term"] is None and b["sheets"] == []
