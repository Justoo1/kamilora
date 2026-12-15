"""Enrolling: an offered application becomes a School student, with their
guardians as contacts and their documents as attachments."""

from .conftest import (
    A,
    apply,
    call,
    delete,
    fields,
    get,
    message,
    move,
    new_application,
    patch,
    png,
    post,
    thread,
)

RES = "adm_applications"


def _offered(client, manager, school, **overrides):
    made = new_application(client, manager["headers"], school, **overrides)
    return move(client, manager["headers"], made["id"], "offered")


def _student(client, head, student_id):
    return call(client, "GET", head["headers"], f"/school/students/{student_id}", 200)


def test_only_an_offer_can_be_enrolled(client, manager, school):
    made = new_application(client, manager["headers"], school)
    body = post(
        client, manager["headers"], f"/applications/{made['id']}/enrol", {}, 409
    )
    assert "Offer a place first" in message(body)


def test_enrolling_makes_the_student(
    client, db, manager, head, open_form, school, sent
):
    h = manager["headers"]
    offer = _offered(
        client,
        manager,
        school,
        first_name="Kofi",
        last_name="Owusu",
        medical_notes="Asthma",
        guardians=[
            {
                "name": "Ama Owusu",
                "relationship": "mother",
                "phone": "+233 20 111 2222",
                "email": "ama.owusu@example.org",
                "occupation": "Nurse",
            },
            {"name": "Yaw Owusu", "relationship": "father", "phone": "0244 555 666"},
        ],
    )
    r = client.post(
        f"{A}/applications/{offer['id']}/documents",
        headers=h,
        files={"file": ("birth.png", png(), "image/png")},
        data={"doc_key": "birth_certificate"},
    )
    assert r.status_code == 201, r.text
    sent.reset_mock()

    result = post(
        client,
        h,
        f"/applications/{offer['id']}/enrol",
        {"class_id": school["p1a"]["id"]},
    )
    assert result["student_number"].startswith("STU")
    assert result["class_name"] == "Primary 1A"
    assert result["guardians"] == [
        "Ama Owusu (new contact)",
        "Yaw Owusu (new contact)",
    ]
    assert result["documents_moved"] == 1
    done = result["application"]
    assert done["status"] == "enrolled"
    assert done["student"]["id"] == result["student"]["id"]
    assert done["editable"] is False and done["can_enrol"] is False
    assert done["next_steps"] == [] and done["documents"] == []
    assert done["missing_documents"] == []

    student = _student(client, head, result["student"]["id"])
    assert student["full_name"] == "Kofi Owusu"
    assert student["date_of_birth"] == "2020-03-14"
    assert student["gender"] == "male"
    assert student["previous_school"] == "Little Stars Nursery"
    assert student["medical_notes"] == "Asthma"
    assert student["current_class"]["name"] == "Primary 1A"
    guardians = {g["name"]: g for g in student["guardians"]}
    assert guardians["Ama Owusu"]["is_primary"] is True
    assert guardians["Ama Owusu"]["relationship_type"] == "mother"
    assert guardians["Yaw Owusu"]["is_primary"] is False

    from api.v1.attachments.models import Attachment

    files = (
        db.query(Attachment)
        .filter(
            Attachment.res_model == "sch_students", Attachment.res_id == student["id"]
        )
        .all()
    )
    assert [f.file_name for f in files] == ["Birth certificate - birth.png"]
    assert len(files[0].checksum_sha256) == 64
    listed = call(
        client, "GET", head["headers"], "/attachments", 200,
        params={"res_model": "sch_students", "res_id": student["id"]},
    )  # fmt: skip
    rows = listed["items"] if isinstance(listed, dict) else listed
    r = client.get(f"/attachments/{rows[0]['id']}/download", headers=head["headers"])
    assert r.status_code == 200 and r.content == png()

    # The family is told, and both records say what happened.
    assert sent.call_args.args[0] == "ama.owusu@example.org"
    assert "enrolled" in sent.call_args.args[1]
    log = thread(client, h, RES, offer["id"])
    assert f"Enrolled as student {result['student_number']} (Kofi Owusu)" in log
    assert "Class: Primary 1A (This year)." in log
    assert "1 document moved to the student." in log
    student_log = thread(client, head["headers"], "sch_students", student["id"])
    assert f"Admitted from application {offer['reference']}." in student_log
    assert "Attached from application" in student_log

    # From here on the application is a closed record.
    body = post(client, h, f"/applications/{offer['id']}/enrol", {}, 409)
    assert "already been enrolled" in message(body)
    body = patch(client, h, f"/applications/{offer['id']}", {"city": "Kumasi"}, 409)
    assert "Change the student's record in School" in message(body)
    body = move(client, h, offer["id"], "withdrawn", status=409)
    assert "become a student" in message(body)
    body = delete(client, h, f"/applications/{offer['id']}", 409)
    assert "can't be deleted" in message(body)
    result = post(client, h, "/applications/bulk-delete", {"ids": [offer["id"]]})
    assert result["done"] == 0 and "became a student" in result["failed"][0]["reason"]
    r = client.post(
        f"{A}/applications/{offer['id']}/documents",
        headers=h,
        files={"file": ("x.png", png(), "image/png")},
        data={"label": "Photo"},
    )
    assert r.status_code == 409
    counts = {c["status"]: c["count"] for c in get(client, h, "/applications/counts")}
    assert counts["enrolled"] == 1


def test_a_sibling_shares_the_guardian(client, manager, head, school):
    h = manager["headers"]
    mother = {
        "name": "Ama Owusu",
        "relationship": "mother",
        "phone": "+233 20 111 2222",
        "email": "Ama.Sibling@example.org",
    }
    first = _offered(client, manager, school, first_name="Kofi", guardians=[mother])
    one = post(client, h, f"/applications/{first['id']}/enrol", {})
    assert one["guardians"] == ["Ama Owusu (new contact)"]
    assert one["class_name"] is None

    # The same mother, typed a little differently: found by her email.
    again = {**mother, "name": "Mrs Ama Owusu", "email": "ama.sibling@example.org"}
    second = _offered(
        client, manager, school, first_name="Esi", date_of_birth="2021-06-01",
        guardians=[again],
    )  # fmt: skip
    two = post(client, h, f"/applications/{second['id']}/enrol", {})
    assert two["guardians"] == ["Ama Owusu (already a contact)"]

    # And by phone alone, whatever the spacing.
    third = _offered(
        client, manager, school, first_name="Yaa", date_of_birth="2022-02-02",
        guardians=[{"name": "A. Owusu", "phone": "+233201112222"}],
    )  # fmt: skip
    three = post(client, h, f"/applications/{third['id']}/enrol", {})
    assert three["guardians"] == ["Ama Owusu (already a contact)"]

    ids = {
        _student(client, head, r["student"]["id"])["guardians"][0]["partner_id"]
        for r in (one, two, three)
    }
    assert len(ids) == 1


def test_the_class_must_fit(client, manager, school):
    h = manager["headers"]
    offer = _offered(client, manager, school)
    path = f"/applications/{offer['id']}/enrol"
    body = post(client, h, path, {"class_id": school["p2a"]["id"]}, 422)
    assert "is not a Primary 1 class" in fields(body)["class_id"]
    body = post(client, h, path, {"class_id": offer["id"]}, 422)
    assert fields(body)["class_id"] == "Class not found."
    # Nothing was created by the refusals.
    assert get(client, h, f"/applications/{offer['id']}")["status"] == "offered"

    post(client, h, path, {"class_id": school["p1a"]["id"]})
    other = _offered(client, manager, school)
    body = post(
        client, h, f"/applications/{other['id']}/enrol",
        {"class_id": school["p1a"]["id"]}, 422,
    )  # fmt: skip
    assert "Primary 1A is full" in fields(body)["class_id"]


def test_student_number_and_admission_date_can_be_given(client, manager, head, school):
    h = manager["headers"]
    offer = _offered(client, manager, school)
    path = f"/applications/{offer['id']}/enrol"
    body = post(client, h, path, {"admission_date": "2019-01-01"}, 422)
    assert "after Date of birth" in fields(body)["admission_date"]
    result = post(
        client, h, path, {"student_number": "hs-0042", "admission_date": "2026-09-01"}
    )
    assert result["student_number"] == "HS-0042"
    student = _student(client, head, result["student"]["id"])
    assert student["admission_date"] == "2026-09-01"

    other = _offered(client, manager, school)
    body = post(
        client,
        h,
        f"/applications/{other['id']}/enrol",
        {"student_number": "HS-0042"},
        409,
    )
    assert "already used by" in fields(body)["student_number"]
    assert get(client, h, f"/applications/{other['id']}")["status"] == "offered"


def test_an_online_application_is_enrolled_with_its_files(
    client, manager, head, host, open_form, school, sent
):
    apply(client, host, school, first_name="Akua", last_name="Darko")
    h = manager["headers"]
    row = get(client, h, "/applications")["items"][0]
    move(client, h, row["id"], "under_review")
    move(client, h, row["id"], "offered")
    result = post(client, h, f"/applications/{row['id']}/enrol", {})
    assert result["documents_moved"] == 1
    assert _student(client, head, result["student"]["id"])["full_name"] == "Akua Darko"
    # The status page now welcomes the child.
    page = call(
        client, "GET", {"X-Site-Host": host}, f"{A}/public/status", 200,
        params={"ref": row["reference"], "token": _token(sent)},
    )  # fmt: skip
    assert page["status_label"] == "Enrolled"


def _token(sent) -> str:
    """The secret from the link in the first email the family was sent."""
    import html
    import re

    body = html.unescape(sent.call_args_list[0].args[2])
    return re.search(r"token=([A-Za-z0-9_\-]+)", body).group(1)
