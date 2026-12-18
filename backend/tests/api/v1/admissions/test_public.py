"""The form on a school's site: what it shows, what it takes, what it
refuses, and the family's own status page."""

import time
from datetime import timedelta

from api.v1.website import sources, spam

from .conftest import (
    TODAY,
    A,
    apply,
    call,
    fields,
    get,
    message,
    move,
    png,
    public_info,
    put,
    thread,
)

RES = "adm_applications"


def _status(client, host, path=None, status=200, **params):
    if path is not None:
        return call(
            client, "GET", {"X-Site-Host": host}, f"/admissions/public{path}", status
        )
    return call(
        client,
        "GET",
        {"X-Site-Host": host},
        f"{A}/public/status",
        status,
        params=params,
    )


def test_info_when_closed_gives_nothing_to_fill_in(client, host, school):
    info = public_info(client, host)
    assert info["open"] is False
    assert info["message"] == "The school is not taking applications at the moment."
    assert info["grade_levels"] == [] and info["documents"] == []
    assert info["instructions"] is None


def test_info_when_open(client, host, open_form):
    info = public_info(client, host)
    assert info["open"] is True and info["message"] is None
    assert info["intake"] == "2027/28"
    assert [lv["name"] for lv in info["grade_levels"]] == ["Primary 1"]
    assert [(d["key"], d["required"]) for d in info["documents"]] == [
        ("birth_certificate", True),
        ("last_school_report", False),
    ]
    assert info["declaration"].startswith("I confirm")
    assert info["max_file_mb"] == 5
    assert info["token"] and info["turnstile_site_key"] is None


def test_unknown_host_and_unpublished_site_are_not_found(client, head, host, open_form):
    public_info(client, "nobody.example.test", 404)
    call(
        client,
        "POST",
        head["headers"],
        "/website/site/publish",
        (200, 201),
        json={"is_published": False},
    )
    public_info(client, host, 404)
    apply(client, host, {"p1": open_form["grade_levels"][0]}, status=404)


def test_a_family_applies(client, manager, host, open_form, school, sent):
    result = apply(
        client,
        host,
        school,
        first_name="  kofi ",
        last_name="Owusu",
        files={
            "doc_birth_certificate": ("birth.png", png(), "image/png"),
            "doc_last_school_report": ("report.png", png(), "image/png"),
        },
    )
    assert result["reference"].startswith("ADM/")
    assert result["child_name"] == "kofi Owusu"
    assert result["status_path"].startswith("/apply/status?ref=ADM")
    assert result["emailed_to"].endswith("@example.org")

    h = manager["headers"]
    listed = get(client, h, "/applications", source="online")["items"]
    assert [r["reference"] for r in listed] == [result["reference"]]
    full = get(client, h, f"/applications/{listed[0]['id']}")
    assert full["declared_by"] == "Ama Owusu" and full["declared_at"]
    assert full["intake_label"] == "2027/28"
    assert full["academic_year"]["name"] == "This year"
    assert full["created_by"] is None
    assert [d["label"] for d in full["documents"]] == [
        "Birth certificate",
        "Last school report",
    ]
    assert full["missing_documents"] == []

    # The family gets the reference and their link; the office is told.
    family, office = sent.call_args_list
    assert family.args[0] == full["contact_email"]
    assert result["reference"] in family.args[1]
    assert f"http://{host}/apply/status?ref=" in family.args[2].replace("https", "http")
    assert family.kwargs["category"] == "admissions_applicant_updates"
    assert office.args[0] == "office@hilltop.example"
    assert f"/admissions/applications/{full['id']}" in office.args[2]
    assert office.kwargs["category"] == "admissions_new_application"
    log = thread(client, h, RES, full["id"])
    assert "received from the website" in log
    assert "Documents: Birth certificate, Last school report." in log
    assert (
        "The family was emailed at" in log and "the office was told (1 address)" in log
    )


def test_what_a_family_types_is_escaped_in_emails(
    client, host, open_form, school, sent
):
    apply(
        client,
        host,
        school,
        first_name="<b>Kofi</b>",
        guardians=[
            {
                "name": "<script>x</script>",
                "email": "ama@example.org",
                "phone": "0201112222",
            }
        ],
    )
    for sent_call in sent.call_args_list:
        assert "<script>" not in sent_call.args[2]
        assert "<b>Kofi" not in sent_call.args[2]


def test_the_form_is_checked(client, host, open_form, school, sent):
    body = apply(client, host, school, status=422, files={})
    assert fields(body) == {"doc_birth_certificate": "Birth certificate is required."}
    body = apply(client, host, school, status=422, declaration_accepted=False)
    assert "Tick the declaration" in fields(body)["declaration_accepted"]
    body = apply(
        client,
        host,
        school,
        status=422,
        guardians=[{"name": "Ama Owusu", "phone": "0201112222"}],
    )
    assert fields(body)["guardians.0.email"] == "Email is required."
    # Only the levels the school chose.
    body = apply(client, host, school, status=422, grade_level_id=school["p2"]["id"])
    assert fields(body)["grade_level_id"] == (
        "Applications are not being taken for Primary 2."
    )
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    body = apply(client, host, school, status=422, date_of_birth=tomorrow)
    assert "date_of_birth" in fields(body)
    body = apply(
        client,
        host,
        school,
        status=422,
        files={
            "doc_birth_certificate": (
                "birth.pdf",
                b"not a pdf at all",
                "application/pdf",
            )
        },
    )
    assert "JPEG or PNG picture, or a PDF" in fields(body)["doc_birth_certificate"]
    body = apply(
        client,
        host,
        school,
        status=422,
        files={
            "doc_birth_certificate": ("birth.png", png(), "image/png"),
            "doc_passport": ("p.png", png(), "image/png"),
        },
    )
    assert "does not ask for" in message(body)
    body = apply(client, host, school, status=422, unknown_field="x")
    assert "unknown_field" in fields(body)
    r = client.post(f"{A}/public/apply", headers={"X-Site-Host": host}, data={"x": "y"})
    assert r.status_code == 422
    assert not sent.called


def test_programs_are_turned_away(client, db, company, host, open_form, school, sent):
    subject = f"admissions:{company.id}"
    body = apply(client, host, school, status=422, website="http://spam.example")
    assert "couldn't take the application" in message(body)
    body = apply(client, host, school, status=422, token=spam.issue_token(subject))
    assert "couldn't take the application" in message(body)
    body = apply(client, host, school, status=422, token="1.2.3")
    assert "expired" in message(body)
    # A token made for another form is not ours.
    other = spam.issue_token("admissions:someone-else", at=time.time() - 60)
    apply(client, host, school, status=422, token=other)
    old = spam.issue_token(subject, at=time.time() - 3 * 24 * 3600)
    apply(client, host, school, status=422, token=old)
    assert not sent.called


def test_pressing_send_twice_is_one_application(
    client, manager, host, open_form, school
):
    who = {
        "last_name": "Twice",
        "guardians": [{"name": "Ama", "email": "ama@example.org"}],
    }
    apply(client, host, school, **who)
    body = apply(client, host, school, status=409, **who)
    assert "sent a few minutes ago" in message(body)
    assert get(client, manager["headers"], "/applications")["total"] == 1


def test_closed_form_takes_nothing(client, manager, host, open_form, school):
    put(client, manager["headers"], "/settings", {"is_open": False})
    body = apply(client, host, school, status=409)
    assert "not taking applications" in message(body)


def test_status_page_needs_the_reference_and_the_secret(
    client, manager, host, open_form, school, sent
):
    result = apply(client, host, school, first_name="Kofi", last_name="Owusu")
    page = _status(client, host, result["status_path"].removeprefix("/apply"))
    assert page["reference"] == result["reference"]
    assert page["status_label"] == "Received"
    assert page["child_name"] == "Kofi Owusu" and page["grade_level"] == "Primary 1"
    assert page["message"].startswith("We have received the application for Kofi")
    assert page["note"] is None and page["updated_on"] is None
    assert page["submitted_on"] == TODAY.isoformat()
    # Nothing a stranger should read.
    assert set(page) == {
        "reference",
        "child_name",
        "grade_level",
        "intake",
        "status",
        "status_label",
        "message",
        "note",
        "submitted_on",
        "updated_on",
        "fee",
    }
    # No application fee is asked here (Phase 10's fee: test_application_fee.py).
    assert page["fee"] is None
    wrong = _status(client, host, status=404, ref=result["reference"], token="x" * 43)
    unknown = _status(client, host, status=404, ref="ADM/1900/99999", token="x" * 43)
    assert message(wrong) == message(unknown)
    _status(client, host, status=422, ref=result["reference"])

    h = manager["headers"]
    row = get(client, h, "/applications")["items"][0]
    move(client, h, row["id"], "offered", note="Interview on 3 March at 9 am.")
    page = _status(client, host, result["status_path"].removeprefix("/apply"))
    assert page["status_label"] == "Place offered"
    assert page["note"] == "Interview on 3 March at 9 am."
    # A reference is matched whatever its case.
    token = result["status_path"].split("token=")[1]
    _status(client, host, ref=result["reference"].lower(), token=token)


def test_one_school_cannot_read_anothers_status(
    client, db, host, open_form, school, sent
):
    from api.v1.website.models import WebDomain, WebSite

    result = apply(client, host, school)
    token = result["status_path"].split("token=")[1]
    # A second live site on another company.
    from api.v1.company.models import Company

    other = Company(company_name="Elsewhere Academy")
    db.add(other)
    db.flush()
    mine = db.query(WebDomain).filter(WebDomain.hostname == host).one()
    site = db.query(WebSite).filter(WebSite.company_id == mine.company_id).one()
    clone = WebSite(
        company_id=other.id,
        **{
            c.name: getattr(site, c.name)
            for c in WebSite.__table__.columns
            if c.name
            not in ("id", "company_id", "created_at", "updated_at", "ping_token")
        },
        ping_token="other-token",
    )
    domain = WebDomain(
        company_id=other.id,
        hostname="elsewhere.example.test",
        kind=mine.kind,
        is_primary=True,
        verified_at=mine.verified_at,
    )
    db.add_all([clone, domain])
    db.commit()
    try:
        _status(
            client, "elsewhere.example.test", status=404,
            ref=result["reference"], token=token,
        )  # fmt: skip
    finally:
        db.delete(domain)
        db.delete(clone)
        db.commit()


# ── What the site's pages show ────────────────────────────────────────────────


def test_apply_panel_and_term_dates_for_the_site(
    client, db, company, manager, head, school
):
    panel = sources.fetch_source(db, company.id, "admissions.apply")
    assert panel == {
        "open": False,
        "intake": None,
        "opens_on": None,
        "closes_on": None,
        "instructions": None,
        "apply_path": "/apply",
    }
    closes = (TODAY + timedelta(days=30)).isoformat()
    put(
        client,
        manager["headers"],
        "/settings",
        {"is_open": True, "intake_label": "2027/28", "closes_on": closes,
         "instructions": "Bring a photo."},
    )  # fmt: skip
    db.expire_all()
    panel = sources.fetch_source(db, company.id, "admissions.apply")
    assert panel["open"] is True and panel["closes_on"] == closes
    assert panel["intake"] == "2027/28" and panel["instructions"] == "Bring a photo."

    start = (TODAY + timedelta(days=5)).isoformat()
    call(
        client, "POST", head["headers"], "/school/closures", 201,
        json={"name": "Founders' Day", "start_date": start, "end_date": start},
    )  # fmt: skip
    dates = sources.fetch_source(db, company.id, "school.term_dates")
    assert dates["year"] == "This year" and dates["terms"] == []
    assert dates["closures"] == [
        {"name": "Founders' Day", "start_date": start, "end_date": start}
    ]
    offered = {s.key for s in sources.available_sources(db, company.id)}
    assert {"admissions.apply", "school.term_dates"} <= offered
    assert "school.profile" not in offered
