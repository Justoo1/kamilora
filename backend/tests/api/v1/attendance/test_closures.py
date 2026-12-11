"""School closures in attendance: no register on a closure day, the day's
board says the school is closed, and a closure can't cover days that
already have registers. "Today" is Thursday 15 Jan 2026, in Term 2."""

from .conftest import TODAY, A, get_sheet, marks, post, save_sheet


def _closure(client, headers, name, start, end, status=201):
    return post(
        client,
        headers,
        "/closures",
        {"name": name, "start_date": start, "end_date": end},
        status=status,
    )


def test_no_register_on_a_closure_day(client, manager, teacher, p3a):
    _closure(client, manager["headers"], "Founders' Day", "2026-01-12", "2026-01-13")
    h = teacher["headers"]
    why = "12 Jan 2026 is a school closure: Founders' Day."
    sheet = get_sheet(client, h, p3a["id"], "2026-01-12")
    assert sheet["can_take"] is False and sheet["why_not"] == why
    r = client.put(
        f"{A}/sheet",
        headers=h,
        params={"class_id": p3a["id"], "date": "2026-01-12"},
        json={"lines": marks(p3a["kids"])},
    )
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["date"] == why
    # The day after the closure is a school day again.
    assert get_sheet(client, h, p3a["id"], "2026-01-14")["can_take"] is True


def test_a_closure_over_days_with_registers_is_refused(
    client, manager, teacher, p3a, p3b
):
    h = teacher["headers"]
    save_sheet(client, h, p3a["id"], "2026-01-13", marks(p3a["kids"]))
    save_sheet(client, h, p3a["id"], "2026-01-14", marks(p3a["kids"]))
    m = manager["headers"]
    r = client.post(
        "/school/closures",
        headers=m,
        json={"name": "Strike", "start_date": "2026-01-12", "end_date": "2026-01-16"},
    )
    assert r.status_code == 409
    assert r.json()["details"]["fields"]["start_date"] == (
        "Registers were taken on 2 of these days (first: Primary 3A on 13 Jan 2026). "
        "Delete them first or choose other dates."
    )
    r = client.post(
        "/school/closures",
        headers=m,
        json={"name": "Strike", "start_date": "2026-01-14", "end_date": "2026-01-14"},
    )
    assert r.status_code == 409
    assert r.json()["details"]["fields"]["start_date"] == (
        "A register was taken on one of these days (Primary 3A on 14 Jan 2026). "
        "Delete it first or choose other dates."
    )
    # Days without registers are fine, and moving onto taken days is refused.
    made = _closure(client, m, "Strike", "2026-01-15", "2026-01-16")
    r = client.patch(
        f"/school/closures/{made['id']}", headers=m, json={"start_date": "2026-01-14"}
    )
    assert r.status_code == 409
    assert "Primary 3A on 14 Jan 2026" in r.json()["details"]["fields"]["start_date"]


def test_day_board_on_a_closure_day(client, manager, att_viewer, p3a, p3b):
    closure = _closure(
        client, manager["headers"], "Strike", TODAY.isoformat(), "2026-01-16"
    )
    r = client.get(f"{A}/day", headers=att_viewer["headers"])
    assert r.status_code == 200, r.text
    board = r.json()
    assert board["is_school_day"] is False
    assert board["why_not"] == "15 Jan 2026 is a school closure: Strike."
    assert board["closure"] == {
        "id": closure["id"],
        "name": "Strike",
        "start_date": "2026-01-15",
        "end_date": "2026-01-16",
    }
    assert board["classes_taken"] == 0
    # Another day: no closure.
    other = client.get(
        f"{A}/day", headers=att_viewer["headers"], params={"date": "2026-01-14"}
    ).json()
    assert other["closure"] is None and other["is_school_day"] is True
