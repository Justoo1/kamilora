"""The day's board, class and student summaries, and the class PDF."""

from .conftest import TODAY, A, marks, new_student, save_sheet


def _get(client, h, path, status=200, **params):
    r = client.get(f"{A}{path}", headers=h, params=params)
    assert r.status_code == status, r.text
    return r.json()


def _term_2_registers(client, h, p3a):
    """Kofi P P A, Ama L A E, Yaw P P P over three days of Term 2."""
    kids = p3a["kids"]
    save_sheet(client, h, p3a["id"], "2026-01-12", marks(kids, Ama="late"))
    save_sheet(
        client,
        h,
        p3a["id"],
        "2026-01-13",
        marks(kids, Ama={"status": "absent", "reason": "Sick"}),
    )
    save_sheet(
        client,
        h,
        p3a["id"],
        "2026-01-14",
        marks(
            kids,
            Kofi={"status": "absent", "reason": "Hospital"},
            Ama={"status": "excused", "reason": "Funeral"},
        ),
    )


def test_day_board(client, manager, teacher, att_viewer, setup, p3a, p3b):
    h = teacher["headers"]
    new_student(
        client,
        manager["headers"],
        first_name="Esi",
        last_name="Adjei",
        class_id=p3b["id"],
        admission_date="2025-09-01",
    )
    kids = p3a["kids"]
    save_sheet(
        client,
        h,
        p3a["id"],
        TODAY.isoformat(),
        marks(
            kids,
            Kofi={"status": "absent", "reason": "Sick"},
            Yaw={"status": "late", "minutes_late": 20},
            Ama="excused",
        ),
    )

    board = _get(client, att_viewer["headers"], "/day")
    assert board["date"] == TODAY.isoformat() and board["weekday"] == "Thursday"
    assert board["is_school_day"] is True and board["why_not"] is None
    assert board["term"]["name"] == "Term 2"
    assert board["academic_year"]["name"] == "2025/26"
    assert [c["class_name"] for c in board["classes"]] == ["Primary 3A", "Primary 3B"]
    assert (board["classes_total"], board["classes_taken"]) == (2, 1)
    taken, not_taken = board["classes"]
    assert taken["taken"] is True and taken["register_id"]
    assert taken["student_count"] == 3
    assert taken["counts"] == {
        "present": 0,
        "absent": 1,
        "late": 1,
        "excused": 1,
        "total": 3,
    }
    assert taken["taken_by"]["id"] == teacher["id"]
    assert not_taken["taken"] is False and not_taken["student_count"] == 1
    assert not_taken["counts"]["total"] == 0
    assert [
        (a["full_name"], a["status"], a["reason"], a["minutes_late"])
        for a in board["absences"]
    ] == [
        ("Yaw Boateng", "late", None, 20),
        ("Kofi Mensah", "absent", "Sick", None),
    ], "absent and late only; excused is not on the list"

    saturday = _get(client, h, "/day", date="2026-01-10")
    assert saturday["is_school_day"] is False
    assert saturday["why_not"] == "Saturday is not a school day."
    assert saturday["classes_taken"] == 0 and len(saturday["classes"]) == 2


def test_class_summary_maths_and_sort(client, teacher, att_viewer, setup, p3a):
    _term_2_registers(client, teacher["headers"], p3a)
    h = att_viewer["headers"]
    terms = {t["name"]: t["id"] for t in setup["this_year"]["terms"]}

    summary = _get(
        client, h, "/summary/class", class_id=p3a["id"], term_id=terms["Term 2"]
    )
    assert summary["term"]["name"] == "Term 2" and summary["registers_taken"] == 3
    assert [t["name"] for t in summary["terms"]] == ["Term 1", "Term 2", "Term 3"]
    rows = {r["full_name"]: r for r in summary["students"]}
    kofi, ama, yaw = rows["Kofi Mensah"], rows["Ama Owusu"], rows["Yaw Boateng"]
    assert (kofi["present"], kofi["absent"], kofi["marked"], kofi["rate"]) == (
        2,
        1,
        3,
        66.7,
    )
    assert (ama["late"], ama["absent"], ama["excused"], ama["rate"]) == (1, 1, 1, 33.3)
    assert yaw["rate"] == 100.0 and yaw["in_class"] is True
    assert summary["counts"]["total"] == 9
    assert summary["rate"] == 66.7, "(5 present + 1 late) / 9"

    default = _get(client, h, "/summary/class", class_id=p3a["id"])
    assert default["term"]["name"] == "Term 2", "the term running today"

    def order(sort):
        got = _get(client, h, "/summary/class", class_id=p3a["id"], sort=sort)
        return [r["full_name"] for r in got["students"]]

    assert order("name") == ["Yaw Boateng", "Kofi Mensah", "Ama Owusu"]
    assert order("-name") == ["Ama Owusu", "Kofi Mensah", "Yaw Boateng"]
    assert order("rate") == ["Ama Owusu", "Kofi Mensah", "Yaw Boateng"]
    assert order("-rate") == ["Yaw Boateng", "Kofi Mensah", "Ama Owusu"]
    assert order("-absent") == ["Kofi Mensah", "Ama Owusu", "Yaw Boateng"]
    assert order("absent")[0] == "Yaw Boateng"

    term_1 = _get(
        client, h, "/summary/class", class_id=p3a["id"], term_id=terms["Term 1"]
    )
    assert term_1["registers_taken"] == 0
    assert {r["rate"] for r in term_1["students"]} == {None}, "nothing marked yet"


def test_class_summary_refuses_another_years_term(
    client, manager, att_viewer, setup, p3a
):
    other_term = client.post(
        "/school/academic-years",
        headers=manager["headers"],
        json={
            "name": "2027/28",
            "start_date": "2027-09-01",
            "end_date": "2028-07-31",
            "terms": [
                {
                    "name": "Autumn",
                    "sequence": 1,
                    "start_date": "2027-09-01",
                    "end_date": "2027-12-15",
                }
            ],
        },
    ).json()["terms"][0]
    r = client.get(
        f"{A}/summary/class",
        headers=att_viewer["headers"],
        params={"class_id": p3a["id"], "term_id": other_term["id"]},
    )
    assert r.status_code == 422
    assert (
        r.json()["details"]["fields"]["term_id"] == "Autumn is not a term of 2025/26."
    )


def test_student_summary(client, teacher, att_viewer, setup, p3a):
    h = teacher["headers"]
    _term_2_registers(client, h, p3a)
    kids = p3a["kids"]
    save_sheet(
        client,
        h,
        p3a["id"],
        "2025-12-01",
        marks(kids, Kofi={"status": "late", "minutes_late": 5}),
    )

    summary = _get(
        client, att_viewer["headers"], "/summary/student", student_id=kids["Kofi"]["id"]
    )
    assert summary["full_name"] == "Kofi Mensah"
    assert summary["academic_year"]["name"] == "2025/26", "the current year"
    terms = {t["term"]["name"]: t for t in summary["terms"]}
    assert terms["Term 1"]["counts"]["late"] == 1 and terms["Term 1"]["rate"] == 100.0
    assert terms["Term 2"]["counts"]["absent"] == 1 and terms["Term 2"]["rate"] == 66.7
    assert terms["Term 3"]["counts"]["total"] == 0 and terms["Term 3"]["rate"] is None
    assert summary["counts"]["total"] == 4 and summary["rate"] == 75.0
    assert [
        (d["date"], d["status"], d["reason"], d["class_name"]) for d in summary["days"]
    ] == [
        ("2026-01-14", "absent", "Hospital", "Primary 3A"),
        ("2025-12-01", "late", None, "Primary 3A"),
    ], "non-present days, newest first"

    next_year = _get(
        client,
        att_viewer["headers"],
        "/summary/student",
        student_id=kids["Kofi"]["id"],
        academic_year_id=setup["next_year"]["id"],
    )
    assert next_year["counts"]["total"] == 0 and next_year["days"] == []


def test_class_summary_pdf(client, teacher, att_viewer, p3a):
    _term_2_registers(client, teacher["headers"], p3a)
    r = client.get(
        f"{A}/reports/class-summary/pdf",
        headers=att_viewer["headers"],
        params={"class_id": p3a["id"]},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert "content-disposition" not in r.headers, "inline"
