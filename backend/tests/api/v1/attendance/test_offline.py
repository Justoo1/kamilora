"""The attendance bundle a device keeps for working with no connection."""

import uuid

from .conftest import A, marks, save_sheet


def _bundle(client, headers, scope="all", status=200):
    r = client.get(f"{A}/offline/bundle", headers=headers, params={"scope": scope})
    assert r.status_code == status, r.text
    return r.json()


def test_bundle_has_the_last_two_weeks_of_registers(
    client, teacher, att_viewer, att_outsider, p3a
):
    kids = p3a["kids"]
    th = teacher["headers"]
    old = save_sheet(client, th, p3a["id"], "2025-12-15", marks(kids))
    recent = save_sheet(
        client,
        th,
        p3a["id"],
        "2026-01-14",
        marks(kids, Kofi={"status": "late", "minutes_late": 10, "reason": "Bus"}),
        notes="Rain",
    )
    b = _bundle(client, th)
    assert (b["today"], b["days_back"], b["days_ahead"]) == ("2026-01-15", 14, 14)
    assert b["can_create"] is True and b["can_update"] is True
    assert b["class_ids"] == [p3a["id"]]
    assert [r["id"] for r in b["registers"]] == [recent["id"]]
    assert old["id"] not in {r["id"] for r in b["registers"]}
    reg = b["registers"][0]
    assert reg["date"] == "2026-01-14" and reg["notes"] == "Rain"
    assert reg["updated_at"] == recent["updated_at"]
    late = next(ln for ln in reg["lines"] if ln["student_id"] == kids["Kofi"]["id"])
    assert late == {
        "student_id": kids["Kofi"]["id"],
        "status": "late",
        "minutes_late": 10,
        "reason": "Bus",
    }
    assert len(reg["lines"]) == 3

    v = _bundle(client, att_viewer["headers"])
    assert v["can_create"] is False and v["can_update"] is False
    assert len(v["registers"]) == 1
    _bundle(client, att_outsider["headers"], status=403)


def test_my_classes_only(client, db, manager, teacher, p3a, p3b):
    from api.v1.hr.models import Employee, EmploymentType
    from api.v1.school.models import SchClass, SchTeacher

    save_sheet(client, teacher["headers"], p3a["id"], "2026-01-14", marks(p3a["kids"]))
    assert _bundle(client, teacher["headers"], "mine")["class_ids"] == []

    cls = db.get(SchClass, uuid.UUID(p3a["id"]))
    emp = Employee(
        company_id=cls.company_id,
        first_name="Efua",
        last_name="Owusu",
        employment_type=EmploymentType.full_time,
        employee_number=f"E{uuid.uuid4().hex[:6]}",
        user_id=uuid.UUID(teacher["id"]),
    )
    db.add(emp)
    db.flush()
    row = SchTeacher(company_id=cls.company_id, employee_id=emp.id)
    db.add(row)
    db.flush()
    cls.class_teacher_id = row.id
    db.commit()

    mine = _bundle(client, teacher["headers"], "mine")
    assert mine["class_ids"] == [p3a["id"]] and len(mine["registers"]) == 1
    assert sorted(_bundle(client, teacher["headers"], "all")["class_ids"]) == sorted(
        [p3a["id"], p3b["id"]]
    )
