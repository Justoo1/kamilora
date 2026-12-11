"""Who may do what, and one school's records are invisible to another."""

from .conftest import A, get_sheet, make_att_user, marks, save_sheet

DAY = "2026-01-14"


def test_viewer_reads_but_cannot_write(client, att_viewer, teacher, p3a):
    h = att_viewer["headers"]
    sheet = get_sheet(client, h, p3a["id"], DAY)
    assert sheet["exists"] is False and sheet["can_take"] is True
    lines = marks(p3a["kids"])
    save_sheet(client, h, p3a["id"], DAY, lines, status=403)

    taken = save_sheet(client, teacher["headers"], p3a["id"], DAY, lines)
    save_sheet(client, h, p3a["id"], DAY, lines, status=403)
    r = client.delete(f"{A}/registers/{taken['id']}", headers=h)
    assert r.status_code == 403
    r = client.post(
        f"{A}/registers/bulk-delete", headers=h, json={"ids": [taken["id"]]}
    )
    assert r.status_code == 403


def test_outsider_is_refused(client, att_outsider, p3a):
    h = att_outsider["headers"]
    for path, params in (
        ("/sheet", {"class_id": p3a["id"], "date": DAY}),
        ("/registers", {}),
        ("/day", {}),
        ("/summary/class", {"class_id": p3a["id"]}),
    ):
        r = client.get(f"{A}{path}", headers=h, params=params)
        assert r.status_code == 403, path


def test_teacher_takes_and_corrects_but_does_not_delete(
    client, teacher, att_manager, p3a
):
    h = teacher["headers"]
    kids = p3a["kids"]
    taken = save_sheet(client, h, p3a["id"], DAY, marks(kids))
    assert taken["exists"] is True
    fixed = save_sheet(client, h, p3a["id"], DAY, marks(kids, Kofi="absent"))
    assert fixed["counts"]["absent"] == 1

    r = client.delete(f"{A}/registers/{taken['id']}", headers=h)
    assert r.status_code == 403
    r = client.delete(f"{A}/registers/{taken['id']}", headers=att_manager["headers"])
    assert r.status_code == 204
    r = client.delete(f"{A}/registers/{taken['id']}", headers=att_manager["headers"])
    assert r.status_code == 404


def test_attendance_grant_opens_the_school_records_it_needs(client, teacher, p3a):
    h = teacher["headers"]
    r = client.get("/school/classes", headers=h)
    assert r.status_code == 200, "School Viewer comes with the attendance grant"
    r = client.post(
        "/school/students",
        headers=h,
        json={"first_name": "No", "last_name": "Write"},
    )
    assert r.status_code == 403, "the companion is read-only"


def test_another_schools_class_and_register_are_not_found(
    client, db, teacher, att_manager, p3a
):
    import uuid

    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name="Other school", timezone="UTC")
    db.add(other)
    db.commit()
    stranger = make_att_user(db, other, "Attendance Manager")
    sh = stranger["headers"]

    get_sheet(client, sh, p3a["id"], DAY, status=404)
    save_sheet(client, sh, p3a["id"], DAY, marks(p3a["kids"]), status=404)
    r = client.get(f"{A}/summary/class", headers=sh, params={"class_id": p3a["id"]})
    assert r.status_code == 404

    taken = save_sheet(client, teacher["headers"], p3a["id"], DAY, marks(p3a["kids"]))
    r = client.delete(f"{A}/registers/{taken['id']}", headers=sh)
    assert r.status_code == 404
    r = client.get(f"{A}/registers", headers=sh)
    assert r.json()["total"] == 0
    r = client.get(
        f"{A}/summary/student",
        headers=sh,
        params={"student_id": p3a["kids"]["Kofi"]["id"]},
    )
    assert r.status_code == 404
