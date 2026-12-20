"""Phase 14: pins, double periods and subject rooms, teachers' teaching
times, and generating a term's timetable (check, run, accept, discard)."""

import pytest

from .conftest import S, thread
from .test_timetable import BRK, MON, P1, P2, P3, TUE, put_grid, row, tt  # noqa: F401

GEN = "/timetable/generate"


@pytest.fixture(autouse=True)
def quick_runs(monkeypatch):
    from api.v1.school.services import timetable_generate

    monkeypatch.setattr(timetable_generate, "SECONDS_CAP", 5)


def _subjects(client, h, class_id, rows, status=200):
    r = client.put(f"{S}/classes/{class_id}/subjects", headers=h, json=rows)
    assert r.status_code == status, r.text
    return r.json()


def _p3a_subjects(tt, **maths):  # noqa: F811
    return [
        {
            "subject_id": tt["subjects"]["ENG"],
            "teacher_id": tt["teachers"]["efua"],
            "periods_per_week": 5,
        },
        {
            "subject_id": tt["subjects"]["MAT"],
            "teacher_id": tt["teachers"]["kofi"],
            "periods_per_week": 4,
            **maths,
        },
        {"subject_id": tt["subjects"]["SCI"]},
    ]


def _times(client, h, teacher_id, cells, status=200):
    r = client.put(
        f"{S}/teachers/{teacher_id}/times",
        headers=h,
        json={"unavailable": [{"weekday": d, "period_id": p} for d, p in cells]},
    )
    assert r.status_code == status, r.text
    return r.json()


def _generate(client, h, term_id, status=202, **options):
    r = client.post(f"{S}/terms/{term_id}{GEN}", headers=h, json=options)
    assert r.status_code == status, r.text
    return r.json()


def _run(client, h, term_id):
    r = client.get(f"{S}/terms/{term_id}{GEN}/run", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ── Class subjects: double periods and rooms ─────────────────────────────────


def test_double_periods_and_rooms_on_a_class_subject(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    out = _subjects(
        client,
        h,
        tt["p3a"],
        _p3a_subjects(tt, double_periods=2, room="  science   lab "),
    )
    maths = next(s for s in out["subjects"] if s["subject_code"] == "MAT")
    assert maths["double_periods"] == 2
    assert maths["room"] == "science lab"

    r = client.put(
        f"{S}/classes/{tt['p3a']}/subjects",
        headers=h,
        json=_p3a_subjects(tt, double_periods=3),
    )
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["1.double_periods"] == (
        "4 periods a week make at most 2 double periods."
    )
    rows = _p3a_subjects(tt)
    rows[2]["double_periods"] = 1
    r = client.put(f"{S}/classes/{tt['p3a']}/subjects", headers=h, json=rows)
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["2.double_periods"] == (
        "Set the periods per week first."
    )

    notes = thread(client, h, "sch_classes", tt["p3a"])
    assert "Maths double periods: 0 → 2" in notes
    assert "Maths room: — → science lab" in notes

    # A new lesson takes its subject's room, not the class's.
    view = put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "MAT", MON, P1)])
    assert view["slots"][0]["room"] == "science lab"
    view = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "MAT", MON, P1), row(tt, "p3a", "ENG", MON, P2)],
    )
    rooms = {s["subject_code"]: s["room"] for s in view["slots"]}
    assert rooms == {"MAT": "science lab", "ENG": "Room 12"}


# ── Pins ──────────────────────────────────────────────────────────────────────


def test_pinning_a_lesson(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    view = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "MAT", MON, P1, pinned=True), row(tt, "p3a", "ENG", MON, P2)],
    )
    pins = {s["subject_code"]: s["pinned"] for s in view["slots"]}
    assert pins == {"MAT": True, "ENG": False}

    # Leaving "pinned" out keeps the lesson's pin.
    view = put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [row(tt, "p3a", "MAT", MON, P1), row(tt, "p3a", "ENG", MON, P2, pinned=True)],
    )
    pins = {s["subject_code"]: s["pinned"] for s in view["slots"]}
    assert pins == {"MAT": True, "ENG": True}
    notes = thread(client, h, "sch_classes", tt["p3a"])
    assert "Added Monday Period 1: Maths (Kofi Mensah, Room 12), pinned" in notes
    assert "Monday Period 2: English pinned" in notes

    # Copying the term carries the pins.
    r = client.post(
        f"{S}/terms/{tt['term3']}/timetable/copy",
        headers=h,
        json={"source_term_id": tt["term2"], "class_ids": [tt["p3a"]]},
    )
    assert r.status_code == 200, r.text
    r = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term3"], "class_id": tt["p3a"]},
    )
    assert all(s["pinned"] for s in r.json()["slots"])


# ── Teaching times ────────────────────────────────────────────────────────────


def test_teaching_times(client, manager, registrar, viewer, tt, db):  # noqa: F811
    from api.v1.chatter.models import Message

    h = manager["headers"]
    kofi = tt["teachers"]["kofi"]
    put_grid(client, h, tt["p3a"], tt["term2"], [row(tt, "p3a", "MAT", MON, P1)])

    r = client.put(
        f"{S}/teachers/{kofi}/times",
        headers=h,
        json={"unavailable": [{"weekday": MON, "period_id": tt["periods"][BRK]}]},
    )
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["unavailable.0"] == "Break is a break."
    r = client.put(
        f"{S}/teachers/{kofi}/times",
        headers=h,
        json={"unavailable": [{"weekday": 5, "period_id": tt["periods"][P1]}]},
    )
    assert r.status_code == 422
    assert "Saturday is not a school day." in r.text

    # A School User may set them; a Viewer may only read them.
    out = _times(
        client,
        registrar["headers"],
        kofi,
        [(MON, tt["periods"][P1]), (TUE, tt["periods"][P3])],
    )
    assert len(out["unavailable"]) == 2
    assert out["lessons_then"] == ["Monday Period 1: Maths, Primary 3A"]
    r = client.get(f"{S}/teachers/{kofi}/times", headers=viewer["headers"])
    assert r.status_code == 200 and len(r.json()["unavailable"]) == 2
    _times(client, viewer["headers"], kofi, [], status=403)

    # The lesson already there is marked, not refused.
    r = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    )
    assert r.json()["slots"][0]["teacher_unavailable"] is True

    _times(client, h, kofi, [(TUE, tt["periods"][P3])])
    emp_id = tt["emps"]["kofi"].id
    bodies = [
        m.body
        for m in db.query(Message)
        .filter(Message.res_model == "employees", Message.res_id == emp_id)
        .order_by(Message.created_at)
    ]
    assert bodies == [
        "Teaching times changed:\nCan't teach: Monday Period 1, Tuesday Period 3",
        "Teaching times changed:\nCan teach again: Monday Period 1",
    ]


# ── Checking before a run ────────────────────────────────────────────────────


def test_check_lists_what_stops_a_run(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    url = f"{S}/terms/{tt['term2']}{GEN}/check"
    r = client.get(url, headers=h, params={"class_ids": [tt["p3a"]]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["problems"] == []
    assert [w["message"] for w in body["warnings"]] == [
        "Science in Primary 3A has no periods per week: it is left out."
    ]
    assert body["periods_per_day"] == 3
    p3a = next(c for c in body["classes"] if c["id"] == tt["p3a"])
    assert (p3a["lessons"], p3a["periods"]) == (9, 15)

    # Too many English lessons for the week and for the daily limit.
    rows = _p3a_subjects(tt)
    rows[0]["periods_per_week"] = 12
    _subjects(client, h, tt["p3a"], rows)
    body = client.get(url, headers=h, params={"class_ids": [tt["p3a"]]}).json()
    assert [p["message"] for p in body["problems"]] == [
        "English in Primary 3A needs 12 periods a week, but at most 2 a day gives "
        "10. Raise the daily limit.",
        "Primary 3A needs 16 lessons a week but has 15 periods.",
    ]

    # A teacher with fewer free periods than lessons.
    _subjects(client, h, tt["p3a"], _p3a_subjects(tt))
    _times(
        client,
        h,
        tt["teachers"]["kofi"],
        [
            (d, tt["periods"][p])
            for d in range(5)
            for p in (P1, P2, P3)
            if (d, p) > (0, P3)
        ],
    )
    body = client.get(url, headers=h, params={"class_ids": [tt["p3a"]]}).json()
    assert any(
        p["message"].startswith("Kofi Mensah has 4 lessons to place but only")
        for p in body["problems"]
    )
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}", headers=h, json={"class_ids": [tt["p3a"]]}
    )
    assert r.status_code == 422
    assert r.json()["code"] == "not_ready"
    assert r.json()["details"]["problems"][0]["teacher_id"] == tt["teachers"]["kofi"]

    # An ended term is refused.
    r = client.post(
        f"{S}/terms/{tt['term1']}{GEN}", headers=h, json={"class_ids": [tt["p3a"]]}
    )
    assert r.status_code == 422
    assert "Term 1 of 2025/26 has ended." in r.text


# ── Generating, accepting, discarding ────────────────────────────────────────


def test_generate_and_accept(client, manager, registrar, tt):  # noqa: F811
    h = manager["headers"]
    _subjects(client, h, tt["p3a"], _p3a_subjects(tt, double_periods=1))
    # Maths pinned on Monday Period 3, and a Science lesson pinned though
    # Science has no periods per week; Efua can't teach Monday mornings.
    put_grid(
        client,
        h,
        tt["p3a"],
        tt["term2"],
        [
            row(tt, "p3a", "MAT", MON, P3, pinned=True),
            row(tt, "p3a", "SCI", TUE, P3, pinned=True),
            row(tt, "p3a", "ENG", TUE, P1),
        ],
    )
    _times(
        client,
        h,
        tt["teachers"]["efua"],
        [(MON, tt["periods"][P1]), (MON, tt["periods"][P2])],
    )

    # Only a School Manager generates.
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}",
        headers=registrar["headers"],
        json={"class_ids": [tt["p3a"]]},
    )
    assert r.status_code == 403

    run = _generate(client, h, tt["term2"], class_ids=[tt["p3a"]], time_limit=30)
    assert run["status"] == "done", run
    assert run["classes"] == [{"id": tt["p3a"], "name": "Primary 3A"}]
    slots = run["slots"]
    assert len(slots) == 10
    pinned = [s for s in slots if s["pinned"]]
    assert sorted(
        (s["subject_code"], s["weekday"], s["period_name"]) for s in pinned
    ) == [("MAT", MON, P3), ("SCI", TUE, P3)]
    english = [s for s in slots if s["subject_code"] == "ENG"]
    assert len(english) == 5
    assert not [
        s for s in english if s["weekday"] == MON and s["period_name"] in (P1, P2)
    ]
    assert run["report"]["lessons_placed"] == 8
    assert run["report"]["pinned_kept"] == 2
    assert run["report"]["doubles_given"] == 1
    assert run["stale"] is False
    # Proposed lessons have the subject's teacher and the class's room.
    assert {(s["teacher_name"], s["room"]) for s in english} == {
        ("Efua Owusu", "Room 12")
    }

    # A second run needs "replace".
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}", headers=h, json={"class_ids": [tt["p3a"]]}
    )
    assert r.status_code == 409
    assert r.json()["code"] == "run_exists"
    run = _generate(client, h, tt["term2"], class_ids=[tt["p3a"]], replace=True)
    assert run["status"] == "done"

    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}/accept", headers=h, json={"run_id": run["id"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["classes"] == [
        {
            "class_id": tt["p3a"],
            "class_name": "Primary 3A",
            "lessons": 8,
            "reason": None,
        }
    ]
    assert _run(client, h, tt["term2"]) is None

    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3a"]},
    ).json()
    got = sorted(
        (s["subject_code"], s["weekday"], s["period_name"], s["pinned"])
        for s in view["slots"]
    )
    want = sorted(
        (s["subject_code"], s["weekday"], s["period_name"], s["pinned"])
        for s in run["slots"]
    )
    assert got == want
    placed = {p["subject_code"]: p["placed"] for p in view["summary"]}
    assert placed == {"ENG": 5, "MAT": 4, "SCI": 1}
    notes = thread(client, h, "sch_classes", tt["p3a"])
    assert "Timetable for Term 2 generated and accepted:" in notes


def test_a_changed_timetable_cannot_be_accepted(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    run = _generate(client, h, tt["term2"], class_ids=[tt["p3a"]])
    assert run["status"] == "done"
    # Another class's lesson now sits where the proposal may want Efua.
    put_grid(client, h, tt["p3b"], tt["term2"], [row(tt, "p3b", "ENG", MON, P1)])
    assert _run(client, h, tt["term2"])["stale"] is True
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}/accept", headers=h, json={"run_id": run["id"]}
    )
    assert r.status_code == 409
    assert "changed since this was generated" in r.text

    # Discarding drops it.
    r = client.delete(f"{S}/terms/{tt['term2']}{GEN}/run", headers=h)
    assert r.status_code == 204
    assert _run(client, h, tt["term2"]) is None
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}/accept", headers=h, json={"run_id": run["id"]}
    )
    assert r.status_code == 409


def test_other_classes_keep_their_lessons_and_teachers_busy(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    # Primary 3B (not chosen) has Efua every Monday-Friday Period 1.
    rows = [row(tt, "p3b", "ENG", d, P1) for d in range(5)]
    put_grid(client, h, tt["p3b"], tt["term2"], rows)
    run = _generate(client, h, tt["term2"], class_ids=[tt["p3a"]])
    assert run["status"] == "done"
    english = [s for s in run["slots"] if s["subject_code"] == "ENG"]
    assert not [s for s in english if s["period_name"] == P1]
    r = client.post(
        f"{S}/terms/{tt['term2']}{GEN}/accept", headers=h, json={"run_id": run["id"]}
    )
    assert r.status_code == 200, r.text
    view = client.get(
        f"{S}/timetable",
        headers=h,
        params={"term_id": tt["term2"], "class_id": tt["p3b"]},
    ).json()
    assert len(view["slots"]) == 5


def test_a_run_that_cannot_fit_says_why(client, manager, tt):  # noqa: F811
    h = manager["headers"]
    # Kofi can teach only on Monday: three periods, enough by count, but
    # Maths may have at most 2 lessons a day.
    rows = _p3a_subjects(tt)
    rows[1]["periods_per_week"] = 3
    _subjects(client, h, tt["p3a"], rows)
    _times(
        client,
        h,
        tt["teachers"]["kofi"],
        [(d, tt["periods"][p]) for d in range(1, 5) for p in (P1, P2, P3)],
    )
    run = _generate(client, h, tt["term2"], class_ids=[tt["p3a"]])
    assert run["status"] == "failed"
    assert run["error"] == "No timetable fits these rules together."
    assert run["conflicts"] == [
        "at most 2 Maths lessons a day in Primary 3A",
        "Kofi Mensah's unavailable times",
        "Maths in Primary 3A (3 periods)",
    ]
    assert run["slots"] == []


def test_generating_needs_school_configure(client, viewer, registrar, outsider, tt):  # noqa: F811
    for who in (viewer, registrar, outsider):
        r = client.get(f"{S}/terms/{tt['term2']}{GEN}/check", headers=who["headers"])
        assert r.status_code == 403
        r = client.get(f"{S}/terms/{tt['term2']}{GEN}/run", headers=who["headers"])
        assert r.status_code == 403
        r = client.delete(f"{S}/terms/{tt['term2']}{GEN}/run", headers=who["headers"])
        assert r.status_code == 403
