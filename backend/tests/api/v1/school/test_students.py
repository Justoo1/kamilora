"""Students and guardians: admission, numbering, leaving, guardians, import,
and the tenant wall."""

import io
from datetime import date, timedelta

from .conftest import S, make_user, new_student, post, thread


def test_registrar_admits_viewer_cannot(client, registrar, viewer):
    s = new_student(client, registrar["headers"])
    assert s["student_number"].startswith("STU")
    assert s["status"] == "active"
    r = client.post(
        f"{S}/students",
        headers=viewer["headers"],
        json={"first_name": "A", "last_name": "B"},
    )
    assert r.status_code == 403


def test_numbers_are_drawn_or_typed_and_unique(client, registrar):
    h = registrar["headers"]
    a = new_student(client, h)
    b = new_student(client, h)
    assert a["student_number"] != b["student_number"]
    typed = new_student(client, h, student_number="gh-2020-001")
    assert typed["student_number"] == "GH-2020-001"
    r = client.post(
        f"{S}/students",
        headers=h,
        json={"first_name": "X", "last_name": "Y", "student_number": "GH-2020-001"},
    )
    assert r.status_code == 409
    assert typed["full_name"] in r.text


def test_birth_and_admission_dates(client, registrar):
    h = registrar["headers"]
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    r = client.post(
        f"{S}/students",
        headers=h,
        json={"first_name": "A", "last_name": "B", "date_of_birth": tomorrow},
    )
    assert r.status_code == 422 and "date_of_birth" in r.text
    r = client.post(
        f"{S}/students",
        headers=h,
        json={
            "first_name": "A",
            "last_name": "B",
            "date_of_birth": "2015-01-01",
            "admission_date": "2014-09-01",
        },
    )
    assert r.status_code == 422 and "admission_date" in r.text


def test_blank_names_are_required(client, registrar):
    r = client.post(
        f"{S}/students",
        headers=registrar["headers"],
        json={"first_name": "   ", "last_name": "B"},
    )
    assert r.status_code == 422 and "first_name" in r.text


def test_create_into_a_class_and_find_by_class(client, manager, setup):
    h = manager["headers"]
    s = new_student(client, h, class_id=setup["p3a"]["id"])
    assert s["current_class"]["name"] == "Primary 3A"
    r = client.get(f"{S}/students", headers=h, params={"class_id": setup["p3a"]["id"]})
    assert [x["id"] for x in r.json()["items"]] == [s["id"]]
    r = client.get(f"{S}/students", headers=h, params={"sort": "-current_class"})
    assert r.status_code == 200


def test_leaving_ends_the_class_and_is_audited(client, manager, setup):
    h = manager["headers"]
    s = new_student(client, h, class_id=setup["p3a"]["id"], admission_date="2025-09-01")
    r = client.patch(f"{S}/students/{s['id']}", headers=h, json={"status": "withdrawn"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["left_on"] is not None
    assert body["current_class"] is None
    assert body["enrollments"][0]["status"] == "left"
    log = thread(client, h, "sch_students", s["id"])
    assert "class enrollment ended" in log
    assert "Status" in log

    # Back again: no left date, and no class until they are enrolled.
    r = client.patch(f"{S}/students/{s['id']}", headers=h, json={"status": "active"})
    assert r.json()["left_on"] is None
    assert "readmitted" in thread(client, h, "sch_students", s["id"])


def test_students_with_history_are_never_deleted(client, manager, setup):
    h = manager["headers"]
    kept = new_student(client, h, class_id=setup["p3a"]["id"])
    gone = new_student(client, h)
    r = client.post(
        f"{S}/students/bulk-delete", headers=h, json={"ids": [kept["id"], gone["id"]]}
    )
    assert r.status_code == 200
    result = r.json()
    assert result["deleted"] == 1
    assert result["failed"][0]["id"] == kept["id"]
    assert "withdrawn" in result["failed"][0]["reason"]
    assert client.get(f"{S}/students/{gone['id']}", headers=h).status_code == 404


def test_student_search_escapes_wildcards(client, registrar):
    h = registrar["headers"]
    new_student(client, h, first_name="Kofi_Junior")
    new_student(client, h, first_name="KofiXJunior")
    r = client.get(f"{S}/students", headers=h, params={"q": "Kofi_J"})
    assert [x["first_name"] for x in r.json()["items"]] == ["Kofi_Junior"]


def test_other_schools_students_are_invisible(client, db, registrar):
    import uuid

    from api.v1.company.models import Company

    base = S
    s = new_student(client, registrar["headers"])

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:4]}")
    db.add(other)
    db.commit()
    stranger = make_user(db, other, "School Manager")
    assert (
        client.get(
            f"{base}/students/{s['id']}", headers=stranger["headers"]
        ).status_code
        == 404
    )
    r = client.patch(
        f"{base}/students/{s['id']}",
        headers=stranger["headers"],
        json={"first_name": "Hacked"},
    )
    assert r.status_code == 404


# ── Guardians ─────────────────────────────────────────────────────────────────


def test_guardians_are_contacts_with_one_primary(client, registrar, db):
    h = registrar["headers"]
    a = new_student(client, h)
    b = new_student(client, h)
    r = client.post(
        f"{S}/students/{a['id']}/guardians",
        headers=h,
        json={
            "contact": {"name": "Kofi Mensah", "phone": "+233 24 000 0000"},
            "relationship_type": "father",
        },
    )
    assert r.status_code == 201, r.text
    father = r.json()[0]
    assert father["is_primary"], "the first guardian is primary"

    from api.v1.partners.models import Partner

    partner = db.get(Partner, father["partner_id"])
    assert partner.is_customer and partner.currency == "GHS"

    # The same contact for a sibling, then a mother who becomes primary.
    post(
        client,
        h,
        f"/students/{b['id']}/guardians",
        {"partner_id": father["partner_id"], "relationship_type": "father"},
    )
    links = post(
        client,
        h,
        f"/students/{a['id']}/guardians",
        {
            "contact": {"name": "Akua Mensah"},
            "relationship_type": "mother",
            "is_primary": True,
        },
    )
    primary = [g["name"] for g in links if g["is_primary"]]
    assert primary == ["Akua Mensah"]

    mother = next(g for g in links if g["name"] == "Akua Mensah")
    r = client.delete(
        f"{S}/students/{a['id']}/guardians/{mother['link_id']}", headers=h
    )
    assert r.status_code == 409, "the primary goes only after another is made primary"

    r = client.post(
        f"{S}/students/{a['id']}/guardians",
        headers=h,
        json={"partner_id": father["partner_id"]},
    )
    assert r.status_code == 409

    listing = client.get(f"{S}/guardians", headers=h, params={"q": "Kofi"}).json()[
        "items"
    ]
    assert len(listing) == 1 and len(listing[0]["students"]) == 2
    log = thread(client, h, "sch_students", a["id"])
    assert "Guardian added: Kofi Mensah (Father, primary, emergency contact)" in log


def test_guardian_needs_exactly_one_source(client, registrar):
    s = new_student(client, registrar["headers"])
    r = client.post(
        f"{S}/students/{s['id']}/guardians",
        headers=registrar["headers"],
        json={"relationship_type": "mother"},
    )
    assert r.status_code == 422 and "partner_id" in r.text


# ── Import ────────────────────────────────────────────────────────────────────


def _csv(rows: list[str]) -> bytes:
    header = (
        "student_number,first_name,middle_name,last_name,gender,date_of_birth,admission_date,"
        "class,phone,email,address,city,previous_school,medical_notes,guardian_name,"
        "guardian_relationship,guardian_phone,guardian_email"
    )
    return ("\n".join([header, *rows]) + "\n").encode()


def test_import_checks_then_creates(client, manager, setup):
    h = manager["headers"]
    content = _csv(
        [
            ",Esi,,Ankrah,f,2016-02-01,2025-09-01,Primary 3A,,,,,,,Ama Ankrah,mother,0244,",
            ",Kojo,,Ankrah,m,2017-05-01,2025-09-01,Primary 3A,,,,,,,Ama Ankrah,mother,0244,",
            ",Bad,,Row,x,2016-02-01,,No Such Class,,,,,,,,,,",
            "IMP-1,,,Nameless,,,,,,,,,,,,,,",
        ]
    )
    files = {"file": ("students.csv", io.BytesIO(content), "text/csv")}
    r = client.post(f"{S}/students/import/check", headers=h, files=files)
    assert r.status_code == 200, r.text
    check = r.json()
    assert (check["created"], check["error_count"]) == (2, 2)
    bad = check["rows"][2]["errors"]
    assert any("Gender" in e for e in bad) and any("No class named" in e for e in bad)

    files = {"file": ("students.csv", io.BytesIO(content), "text/csv")}
    r = client.post(f"{S}/students/import", headers=h, files=files)
    assert r.json()["created"] == 2
    found = client.get(f"{S}/students", headers=h, params={"q": "Ankrah"}).json()[
        "items"
    ]
    assert {s["current_class"]["name"] for s in found} == {"Primary 3A"}
    guardians = client.get(
        f"{S}/guardians", headers=h, params={"q": "Ama Ankrah"}
    ).json()["items"]
    assert len(guardians) == 1 and len(guardians[0]["students"]) == 2, (
        "siblings share a guardian"
    )


def test_import_respects_class_capacity(client, manager, setup):
    rows = [f",Kid{i},,Cap,,,,Primary 3A,,,,,,,,,," for i in range(4)]
    files = {"file": ("s.csv", io.BytesIO(_csv(rows)), "text/csv")}
    check = client.post(
        f"{S}/students/import/check", headers=manager["headers"], files=files
    ).json()
    assert check["created"] == 3 and check["error_count"] == 1
    assert "full" in check["rows"][3]["errors"][0]
