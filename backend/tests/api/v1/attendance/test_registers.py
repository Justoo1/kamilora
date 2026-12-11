"""The register list (search, filters, sort, pages) and deletes."""

from .conftest import A, marks, save_sheet, thread


def _take_three(client, h, p3a, p3b_with_kid):
    """3A on 12, 13 and 14 Jan with 0, 1 and 2 absent; 3B on 13 Jan."""
    kids = p3a["kids"]
    save_sheet(client, h, p3a["id"], "2026-01-12", marks(kids))
    save_sheet(client, h, p3a["id"], "2026-01-13", marks(kids, Kofi="absent"))
    save_sheet(
        client, h, p3a["id"], "2026-01-14", marks(kids, Kofi="absent", Ama="absent")
    )
    save_sheet(
        client,
        h,
        p3b_with_kid["id"],
        "2026-01-13",
        [{"student_id": p3b_with_kid["kid"]["id"], "status": "late"}],
    )


def _p3b_with_kid(client, manager, p3b):
    from .conftest import new_student

    kid = new_student(
        client,
        manager["headers"],
        first_name="Esi",
        last_name="Adjei",
        class_id=p3b["id"],
        admission_date="2025-09-01",
    )
    return {"id": p3b["id"], "kid": kid}


def _list(client, h, **params):
    r = client.get(f"{A}/registers", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_list_rows_filters_and_search(client, manager, teacher, att_viewer, p3a, p3b):
    _take_three(client, teacher["headers"], p3a, _p3b_with_kid(client, manager, p3b))
    h = att_viewer["headers"]

    page = _list(client, h)
    assert page["total"] == 4
    assert [(r["date"], r["class_name"]) for r in page["items"]] == [
        ("2026-01-14", "Primary 3A"),
        ("2026-01-13", "Primary 3A"),
        ("2026-01-13", "Primary 3B"),
        ("2026-01-12", "Primary 3A"),
    ], "newest first, then by class"
    row = page["items"][0]
    assert (
        row["present"],
        row["absent"],
        row["late"],
        row["excused"],
        row["total"],
    ) == (
        1,
        2,
        0,
        0,
        3,
    )
    assert row["term_name"] == "Term 2" and row["academic_year"] == "2025/26"
    assert row["taken_by"]["id"] == teacher["id"] and row["taken_at"]

    assert _list(client, h, class_id=p3b["id"])["total"] == 1
    assert _list(client, h, q="3b")["total"] == 1
    assert _list(client, h, q="%")["total"] == 0, "% is literal"
    assert _list(client, h, q="_")["total"] == 0, "_ is literal"
    assert _list(client, h, date_from="2026-01-13", date_to="2026-01-13")["total"] == 2
    assert _list(client, h, date_from="2026-01-14")["total"] == 1
    term_2 = row["term_id"]
    assert _list(client, h, term_id=term_2)["total"] == 4
    r = client.get(
        f"{A}/registers",
        headers=h,
        params={"date_from": "2026-01-14", "date_to": "2026-01-12"},
    )
    assert r.status_code == 422 and "date_to" in r.json()["details"]["fields"]


def test_list_sorts_and_pages(client, manager, teacher, att_viewer, p3a, p3b):
    _take_three(client, teacher["headers"], p3a, _p3b_with_kid(client, manager, p3b))
    h = att_viewer["headers"]

    absent = _list(client, h, sort="-absent")["items"]
    assert [r["absent"] for r in absent] == [2, 1, 0, 0]
    late = _list(client, h, sort="-late")["items"]
    assert late[0]["class_name"] == "Primary 3B"
    by_class = _list(client, h, sort="-class")["items"]
    assert by_class[0]["class_name"] == "Primary 3B"
    oldest = _list(client, h, sort="date")["items"]
    assert oldest[0]["date"] == "2026-01-12"
    for key in ("present", "excused", "taken_by", "nonsense"):
        assert _list(client, h, sort=key)["total"] == 4, key

    first = _list(client, h, size=2, page=1)
    second = _list(client, h, size=2, page=2)
    assert first["total"] == 4 and len(first["items"]) == 2
    ids = {r["id"] for r in first["items"]} | {r["id"] for r in second["items"]}
    assert len(ids) == 4, "pages never repeat or skip a row"


def test_bulk_delete_notes_each_register_on_its_class(
    client, manager, teacher, att_manager, p3a, p3b
):
    _take_three(client, teacher["headers"], p3a, _p3b_with_kid(client, manager, p3b))
    h = att_manager["headers"]
    rows = _list(client, h, class_id=p3a["id"])["items"]
    ids = [r["id"] for r in rows if r["date"] in ("2026-01-13", "2026-01-14")]

    r = client.post(
        f"{A}/registers/bulk-delete", headers=teacher["headers"], json={"ids": ids}
    )
    assert r.status_code == 403, "a teacher can't delete registers"
    r = client.post(f"{A}/registers/bulk-delete", headers=h, json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": 2, "failed": []}
    assert _list(client, h)["total"] == 2

    trail = thread(client, h, "sch_classes", p3a["id"])
    assert "Register for 13 Jan 2026 deleted (2 present, 1 absent)." in trail
    assert "Register for 14 Jan 2026 deleted (1 present, 2 absent)." in trail

    r = client.post(f"{A}/registers/bulk-delete", headers=h, json={"ids": []})
    assert r.status_code == 422


def test_enrollment_entered_by_mistake_leaves_the_register_cleanly(
    client, manager, teacher, p3a, p3b
):
    """The enrollment goes, the saved mark is shown as no longer in the class,
    the next save drops it in words, and the class (with registers) stays."""
    kid_class = _p3b_with_kid(client, manager, p3b)
    kid = kid_class["kid"]
    th = teacher["headers"]
    sheet = save_sheet(
        client,
        th,
        p3b["id"],
        "2026-01-13",
        [{"student_id": kid["id"], "status": "present"}],
    )
    enrollment_id = kid["current_class"]["enrollment_id"]
    r = client.delete(
        f"/school/enrollments/{enrollment_id}", headers=manager["headers"]
    )
    assert r.status_code == 204, r.text

    again = client.get(
        f"{A}/sheet", headers=th, params={"class_id": p3b["id"], "date": "2026-01-13"}
    ).json()
    assert [(ln["full_name"], ln["in_class"]) for ln in again["lines"]] == [
        ("Esi Adjei", False)
    ]
    assert again["can_take"] is False, "nobody is in the class that day now"

    r = client.delete(f"/school/classes/{p3b['id']}", headers=manager["headers"])
    assert r.status_code == 409
    assert "attendance registers" in r.json()["message"]
    assert sheet["id"]
