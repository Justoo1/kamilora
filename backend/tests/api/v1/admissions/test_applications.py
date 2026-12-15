"""The office's side: settings, entering and changing applications, what may
happen to one and who may do it, documents, lists and deletes."""

import uuid
from datetime import timedelta

from .conftest import (
    TODAY,
    A,
    child,
    delete,
    fields,
    get,
    message,
    move,
    new_application,
    patch,
    png,
    post,
    put,
    thread,
)

RES = "adm_applications"


# ── Settings ──────────────────────────────────────────────────────────────────


def test_settings_start_closed_and_say_why(client, viewer, school):
    got = get(client, viewer["headers"], "/settings")
    assert got["is_open"] is False
    assert got["accepting"] is False
    assert got["not_accepting_reason"] == "Applications are switched off."
    assert got["documents"] == []


def test_saving_settings_names_documents_and_cleans_addresses(
    client, manager, open_form
):
    assert open_form["accepting"] is True
    assert [d["key"] for d in open_form["documents"]] == [
        "birth_certificate",
        "last_school_report",
    ]
    assert open_form["documents"][0]["required"] is True
    assert open_form["notify_emails"] == ["office@hilltop.example"]
    assert [lv["name"] for lv in open_form["grade_levels"]] == ["Primary 1"]
    assert open_form["academic_year"]["name"] == "This year"


def test_settings_are_checked(client, manager, viewer, school):
    h = manager["headers"]
    body = put(
        client,
        h,
        "/settings",
        {"opens_on": "2027-03-01", "closes_on": "2027-02-01"},
        422,
    )
    assert "on or after" in fields(body)["closes_on"]
    body = put(
        client,
        h,
        "/settings",
        {"documents": [{"label": "Passport photo"}, {"label": "passport  photo"}]},
        422,
    )
    assert "asked for twice" in message(body)
    body = put(client, h, "/settings", {"notify_emails": ["not-an-address"]}, 422)
    assert "not an email address" in message(body)
    body = put(client, h, "/settings", {"grade_level_ids": [str(uuid.uuid4())]}, 422)
    assert "grade_level_ids" in fields(body)
    put(client, viewer["headers"], "/settings", {"is_open": True}, 403)


def test_cannot_open_with_nothing_to_apply_for(client, manager):
    body = put(client, manager["headers"], "/settings", {"is_open": True}, 422)
    assert "Add grade levels in School" in fields(body)["is_open"]


def test_dates_decide_whether_the_form_takes_applications(client, manager, school):
    h = manager["headers"]
    later = (TODAY + timedelta(days=10)).isoformat()
    got = put(client, h, "/settings", {"is_open": True, "opens_on": later})
    assert got["accepting"] is False
    assert got["not_accepting_reason"].startswith("Applications open on")
    before = (TODAY - timedelta(days=10)).isoformat()
    got = put(client, h, "/settings", {"is_open": True, "closes_on": before})
    assert got["not_accepting_reason"].startswith("Applications closed on")


def test_options_and_classes(client, viewer, school):
    options = get(client, viewer["headers"], "/options")
    assert [lv["name"] for lv in options["grade_levels"]] == ["Primary 1", "Primary 2"]
    assert options["current_year_id"] == school["year"]["id"]
    classes = get(client, viewer["headers"], "/classes")
    by_name = {c["name"]: c for c in classes}
    assert by_name["Primary 1A"]["places_left"] == 1
    assert by_name["Primary 2A"]["places_left"] is None


# ── Entering and changing ─────────────────────────────────────────────────────


def test_office_enters_an_application(client, officer, school):
    made = new_application(client, officer["headers"], school, notes="Came in person")
    assert made["reference"].startswith("ADM/")
    assert made["status"] == "submitted"
    assert made["source"] == "office"
    assert made["guardian_name"] == "Ama Owusu"
    assert made["editable"] is True and made["can_enrol"] is False
    assert made["created_by"]["id"] == officer["id"]
    assert "access_token" not in made
    steps = {s["status"]: s for s in made["next_steps"]}
    assert steps["offered"]["verb"] == "decide"
    assert steps["under_review"]["verb"] == "update"
    log = thread(client, officer["headers"], RES, made["id"])
    assert f"Application {made['reference']} entered by the office" in log


def test_references_count_up(client, officer, school):
    first = new_application(client, officer["headers"], school)
    second = new_application(client, officer["headers"], school)
    assert int(second["reference"][-5:]) == int(first["reference"][-5:]) + 1


def test_an_application_is_checked(client, officer, school):
    h = officer["headers"]
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    body = post(client, h, "/applications", child(school, date_of_birth=tomorrow), 422)
    assert "future" in fields(body)["date_of_birth"]
    body = post(
        client, h, "/applications", child(school, date_of_birth="1950-01-01"), 422
    )
    assert "too long ago" in fields(body)["date_of_birth"]
    body = post(
        client, h, "/applications", child(school, grade_level_id=str(uuid.uuid4())), 422
    )
    assert fields(body)["grade_level_id"] == "Grade level not found."
    body = post(
        client, h, "/applications", child(school, guardians=[{"name": "Ama"}]), 422
    )
    assert "phone number or an email" in message(body)
    body = post(
        client,
        h,
        "/applications",
        child(
            school,
            guardians=[
                {"name": "Ama Owusu", "phone": "0201112222"},
                {"name": "ama  owusu", "phone": "0201113333"},
            ],
        ),
        422,
    )
    assert "same person" in message(body)
    body = post(
        client,
        h,
        "/applications",
        child(school, guardians=[{"name": "Ama", "email": "ama@nowhere"}]),
        422,
    )
    assert "not an email address" in message(body)
    body = post(client, h, "/applications", child(school, first_name="   "), 422)
    assert "first_name" in fields(body)
    body = post(client, h, "/applications", child(school, last_name="x" * 101), 422)
    assert "100 characters or fewer" in message(body)


def test_changes_are_logged_old_to_new(client, officer, school):
    h = officer["headers"]
    made = new_application(client, h, school, last_name="Owusu")
    changed = patch(
        client,
        h,
        f"/applications/{made['id']}",
        {
            "last_name": "Owusu-Ansah",
            "grade_level_id": school["p2"]["id"],
            "medical_notes": "Asthma",
            "guardians": [
                {
                    "name": "Ama Owusu",
                    "relationship": "guardian",
                    "phone": "+233 20 111 2222",
                }
            ],
        },
    )
    assert changed["child_name"] == "Kofi Owusu-Ansah"
    assert changed["grade_level"]["name"] == "Primary 2"
    assert changed["contact_email"] is None
    log = thread(client, h, RES, made["id"])
    assert "Last name: Owusu → Owusu-Ansah" in log
    assert "Grade level: Primary 1 → Primary 2" in log
    assert "Medical notes changed" in log and "Asthma" not in log
    assert "First guardian relationship: Mother → Guardian" in log
    # Nothing changed: nothing logged.
    before = log.count("Application changed")
    patch(client, h, f"/applications/{made['id']}", {"last_name": "Owusu-Ansah"})
    assert thread(client, h, RES, made["id"]).count("Application changed") == before
    body = patch(client, h, f"/applications/{made['id']}", {"first_name": None}, 422)
    assert fields(body)["first_name"] == "First name is required."


def test_same_child_twice_is_pointed_out(client, officer, school):
    h = officer["headers"]
    first = new_application(client, h, school, last_name="Twin")
    second = new_application(client, h, school, last_name="twin")
    found = second["possible_duplicates"]
    assert [d["label"] for d in found] == [f"Application {first['reference']}"]
    assert found[0]["detail"].startswith("Submitted")


# ── Who may do what ───────────────────────────────────────────────────────────


def test_roles(client, viewer, officer, outsider, manager, school):
    get(client, outsider["headers"], "/applications", 403)
    post(client, viewer["headers"], "/applications", child(school), 403)
    made = new_application(client, officer["headers"], school)
    assert get(client, viewer["headers"], f"/applications/{made['id']}")["id"]
    move(client, viewer["headers"], made["id"], "under_review", status=403)
    # An officer reviews but does not decide.
    move(client, officer["headers"], made["id"], "under_review")
    body = move(client, officer["headers"], made["id"], "offered", status=403)
    assert "permission" in message(body)
    delete(client, officer["headers"], f"/applications/{made['id']}", 403)
    post(client, officer["headers"], f"/applications/{made['id']}/enrol", {}, 403)
    offered = move(client, manager["headers"], made["id"], "offered")
    assert offered["status"] == "offered"
    assert offered["decided_by"]["id"] == manager["id"]
    assert offered["can_enrol"] is True


def test_another_company_sees_nothing(client, db, officer, school):
    from api.v1.company.models import Company

    from .conftest import make_user

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    stranger = make_user(db, other, ("admissions", "Admissions Manager"))
    made = new_application(client, officer["headers"], school)
    get(client, stranger["headers"], f"/applications/{made['id']}", 404)
    assert get(client, stranger["headers"], "/applications")["total"] == 0


# ── Status ────────────────────────────────────────────────────────────────────


def test_the_path_of_an_application(client, manager, school, sent):
    h = manager["headers"]
    made = new_application(client, h, school)
    listed = move(client, h, made["id"], "waitlisted", note="We will write in August.")
    assert listed["decision_note"] == "We will write in August."
    # The family is told about a decision.
    to, subject, html = sent.call_args.args[:3]
    assert to == made["contact_email"]
    assert "on the waiting list" in subject
    assert "We will write in August." in html
    assert sent.call_args.kwargs["category"] == "admissions_applicant_updates"
    offered = move(client, h, made["id"], "offered")
    assert offered["decision_note"] is None
    # Taking an offer back needs a reason.
    body = move(client, h, made["id"], "declined", status=422)
    assert fields(body)["note"] == "A reason is required."
    declined = move(client, h, made["id"], "declined", note="Place given in error.")
    assert [s["status"] for s in declined["next_steps"]] == ["under_review"]
    body = move(client, h, made["id"], "offered", status=409)
    assert "declined can't be moved to offered" in message(body)
    body = move(client, h, made["id"], "enrolled", status=409)
    assert "Use Enrol" in message(body)
    body = move(client, h, made["id"], "declined", note="x", status=409)
    assert "already declined" in message(body)
    reopened = move(client, h, made["id"], "under_review", note="Appeal accepted.")
    assert reopened["decision_note"] is None
    log = thread(client, h, RES, made["id"])
    assert "Status: Submitted → Waiting list. Told to the family: We will write" in log
    assert "Status: Declined → Under review. Reason: Appeal accepted." in log
    assert log.count("The family was emailed") == 3


def test_no_email_without_an_address_or_when_switched_off(
    client, db, manager, company, school, sent
):
    h = manager["headers"]
    quiet = new_application(
        client, h, school, guardians=[{"name": "Yaw Boateng", "phone": "0244000111"}]
    )
    move(client, h, quiet["id"], "offered")
    assert not sent.called
    from api.v1.company.models import EmailNotificationSetting
    from core.email_settings import ADMISSIONS_APPLICANT_UPDATES

    db.add(
        EmailNotificationSetting(
            company_id=company.id,
            category=ADMISSIONS_APPLICANT_UPDATES,
            enabled=False,
        )
    )
    db.commit()
    made = new_application(client, h, school)
    move(client, h, made["id"], "offered")
    assert not sent.called
    assert "family was emailed" not in thread(client, h, RES, made["id"])


def test_bulk_status_reports_each_refusal(client, manager, officer, school, sent):
    h = manager["headers"]
    a = new_application(client, h, school)
    b = new_application(client, h, school)
    move(client, h, b["id"], "declined")
    result = post(
        client,
        h,
        "/applications/bulk-status",
        {"ids": [a["id"], b["id"]], "status": "offered"},
    )
    assert result["done"] == 1
    assert [f["id"] for f in result["failed"]] == [b["id"]]
    assert "can't be moved" in result["failed"][0]["reason"]
    assert b["reference"] in result["failed"][0]["label"]
    # An officer's bulk decision is refused row by row, not half done.
    c = new_application(client, h, school)
    result = post(
        client,
        officer["headers"],
        "/applications/bulk-status",
        {"ids": [c["id"]], "status": "declined"},
    )
    assert result["done"] == 0
    assert "permission" in result["failed"][0]["reason"]
    assert get(client, h, f"/applications/{c['id']}")["status"] == "submitted"


# ── Lists ─────────────────────────────────────────────────────────────────────


def test_list_search_filter_sort_and_counts(client, manager, school):
    h = manager["headers"]
    abena = new_application(
        client, h, school, first_name="Abena", last_name="Zed%Mensah"
    )
    yaw = new_application(
        client,
        h,
        school,
        first_name="Yaw",
        last_name="Addo",
        grade_level_id=school["p2"]["id"],
        date_of_birth="2019-01-01",
    )
    move(client, h, yaw["id"], "under_review")

    def ids(**params):
        return [r["id"] for r in get(client, h, "/applications", **params)["items"]]

    assert ids() == [yaw["id"], abena["id"]]  # newest first
    assert ids(q="%") == [abena["id"]]
    assert ids(q="yaw addo") == [yaw["id"]]
    assert ids(q=abena["reference"]) == [abena["id"]]
    assert ids(q="ama owusu") == [yaw["id"], abena["id"]]
    assert ids(status="under_review") == [yaw["id"]]
    assert ids(grade_level_id=school["p1"]["id"]) == [abena["id"]]
    assert ids(source="online") == []
    assert ids(sort="child_name") == [yaw["id"], abena["id"]]
    assert ids(sort="-child_name") == [abena["id"], yaw["id"]]
    assert ids(sort="grade_level") == [abena["id"], yaw["id"]]
    assert ids(sort="date_of_birth") == [yaw["id"], abena["id"]]
    assert ids(sort="nonsense") == ids()
    page = get(client, h, "/applications", size=1, page=2)
    assert page["total"] == 2 and [r["id"] for r in page["items"]] == [abena["id"]]
    counts = {c["status"]: c["count"] for c in get(client, h, "/applications/counts")}
    assert counts == {
        "submitted": 1,
        "under_review": 1,
        "offered": 0,
        "waitlisted": 0,
        "declined": 0,
        "withdrawn": 0,
        "enrolled": 0,
    }


# ── Documents ─────────────────────────────────────────────────────────────────


def _upload(client, headers, app_id, status=201, name="birth.png", data=None, **form):
    r = client.post(
        f"{A}/applications/{app_id}/documents",
        headers=headers,
        files={"file": (name, data if data is not None else png(), "image/png")},
        data=form or None,
    )
    assert r.status_code == status, r.text
    return r.json()


def test_documents_are_added_read_and_removed(
    client, manager, officer, viewer, open_form, school
):
    h = officer["headers"]
    made = new_application(client, h, school)
    assert made["missing_documents"] == ["Birth certificate"]
    got = _upload(client, h, made["id"], doc_key="birth_certificate")
    assert got["missing_documents"] == []
    doc = got["documents"][0]
    assert doc["label"] == "Birth certificate" and doc["file_name"] == "birth.png"
    assert "storage_key" not in doc
    # An extra document says what it is.
    body = _upload(client, h, made["id"], status=422)
    assert fields(body)["label"] == "Say what this document is."
    got = _upload(client, h, made["id"], label="Immunisation card", name="card.png")
    assert [d["doc_key"] for d in got["documents"]] == ["birth_certificate", "other"]
    body = _upload(
        client,
        h,
        made["id"],
        status=422,
        label="Notes",
        data=b"plain text",
        name="a.png",
    )
    assert "JPEG or PNG picture, or a PDF" in fields(body)["file"]

    path = f"{A}/applications/{made['id']}/documents/{doc['id']}"
    r = client.get(f"{path}/download", headers=viewer["headers"])
    assert r.status_code == 200 and r.content == png()
    assert "attachment" in r.headers["content-disposition"]
    assert client.get(f"{path}/download").status_code in (401, 403)
    assert client.delete(path, headers=viewer["headers"]).status_code == 403
    left = client.delete(path, headers=h).json()
    assert [d["doc_key"] for d in left["documents"]] == ["other"]
    assert left["missing_documents"] == ["Birth certificate"]
    assert client.get(f"{path}/download", headers=h).status_code == 404
    log = thread(client, h, RES, made["id"])
    assert "Document added: Birth certificate (birth.png)." in log
    assert "Document removed: Birth certificate (birth.png)." in log


# ── Deleting ──────────────────────────────────────────────────────────────────


def test_delete_and_bulk_delete(client, manager, school):
    h = manager["headers"]
    a = new_application(client, h, school)
    b = new_application(client, h, school)
    _upload(client, h, a["id"], label="Photo")
    delete(client, h, f"/applications/{a['id']}")
    get(client, h, f"/applications/{a['id']}", 404)
    result = post(
        client,
        h,
        "/applications/bulk-delete",
        {"ids": [b["id"], str(uuid.uuid4())]},
    )
    assert result == {"done": 1, "failed": []}
    assert get(client, h, "/applications")["total"] == 0
