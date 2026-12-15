"""Forms, what visitors send through them, and the inbox."""

import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch as mock_patch

import pytest

from api.v1.website import spam
from api.v1.website.services import forms as form_services

from .conftest import (
    W,
    block,
    delete,
    get,
    message,
    pages_by_slug,
    patch,
    post,
    put,
    thread,
)

FIELDS = [
    {"label": "Your name", "type": "text", "required": True},
    {"label": "Email", "type": "email", "required": True},
    {"label": "Class", "type": "choice", "options": ["Primary", "JHS"]},
    {"label": "Message", "type": "long_text", "required": True},
    {"label": "I agree to be contacted", "type": "consent"},
]

GOOD = {
    "your_name": "Ama Owusu",
    "email": "ama@example.org",
    "class": "JHS",
    "message": "Do you have a place in JHS 1?",
    "i_agree_to_be_contacted": True,
}


@pytest.fixture
def sent():
    with mock_patch.object(form_services.send_email_task, "delay") as delay:
        yield delay


@pytest.fixture
def form(client, manager, live_site):
    return post(
        client,
        manager["headers"],
        "/forms",
        {
            "name": "Enquiry",
            "fields": FIELDS,
            "notify_emails": ["Office@Hilltop.example"],
        },
    )


def submit(client, host, form, answers, status=200, token=None, **extra):
    body = {
        "answers": answers,
        # Opened a minute ago: a person, not a program.
        "token": token or spam.issue_token(form["id"], at=time.time() - 60),
        **extra,
    }
    r = client.post(
        f"{W}/public/forms/{form['id']}/submit",
        headers={"X-Site-Host": host},
        json=body,
    )
    assert r.status_code == status, r.text
    return r.json()


def _fields(body) -> dict:
    for holder in (body.get("details"), body.get("detail"), body):
        if isinstance(holder, dict) and isinstance(holder.get("fields"), dict):
            return holder["fields"]
    raise AssertionError(f"no field errors in {body}")


def test_form_keys_come_from_labels(client, manager, form):
    assert [f["key"] for f in form["fields"]] == [
        "your_name",
        "email",
        "class",
        "message",
        "i_agree_to_be_contacted",
    ]
    # Consent is always required; addresses are lowercased.
    assert form["fields"][4]["required"] is True
    assert form["notify_emails"] == ["office@hilltop.example"]
    trail = thread(client, manager["headers"], "web_forms", form["id"])
    assert "Form created with 5 question(s)." in trail


def test_form_rules(client, manager, live_site, form):
    h = manager["headers"]
    url = "/website/forms"
    r = client.post(url, headers=h, json={"name": " enquiry "})
    assert r.status_code == 422
    assert "A form named 'enquiry' already exists" in message(r.json())
    one_option = [{"label": "Pick", "type": "choice", "options": ["One"]}]
    r = client.post(url, headers=h, json={"name": "A", "fields": one_option})
    assert r.status_code == 422 and "at least two options" in message(r.json())
    essay = [{"label": "Q", "type": "essay"}]
    assert (
        client.post(url, headers=h, json={"name": "A", "fields": essay}).status_code
        == 422
    )
    r = client.post(url, headers=h, json={"name": "A", "notify_emails": ["nope"]})
    assert r.status_code == 422
    twice = [
        {"label": "A", "type": "text", "key": "a"},
        {"label": "B", "type": "text", "key": "a"},
    ]
    assert (
        client.post(url, headers=h, json={"name": "A", "fields": twice}).status_code
        == 422
    )


def test_form_edit_is_logged(client, manager, form):
    h = manager["headers"]
    fields = [
        *form["fields"][:3],
        {"label": "Phone", "type": "phone"},
        *form["fields"][3:],
    ]
    out = patch(
        client,
        h,
        f"/forms/{form['id']}",
        {"fields": fields, "is_active": False, "name": "Admission enquiry"},
    )
    assert out["field_count"] == 6 and out["is_active"] is False
    trail = thread(client, h, "web_forms", form["id"])
    assert "Name: Enquiry → Admission enquiry" in trail
    assert "Active: Yes → No" in trail
    assert "Questions: added 'Phone'." in trail


def test_submit_is_kept_and_staff_are_told(client, manager, live_site, form, sent):
    out = submit(client, live_site["host"], form, GOOD, page_path="/admissions")
    assert out["message"] == "Thank you. We have received your message."

    h = manager["headers"]
    inbox = get(client, h, "/submissions")["items"]
    assert len(inbox) == 1
    row = inbox[0]
    assert row["submitter_name"] == "Ama Owusu"
    assert row["submitter_email"] == "ama@example.org"
    assert row["status"] == "new"
    assert row["preview"] == "Do you have a place in JHS 1?"
    assert row["form"]["name"] == "Enquiry"

    to, subject, body = sent.call_args.args[:3]
    assert to == "office@hilltop.example"
    assert subject == "Enquiry: message from Ama Owusu"
    assert sent.call_args.kwargs["category"] == "website_form_submissions"
    assert "Do you have a place in JHS 1?" in body
    assert f"/website/messages/{row['id']}" in body


def test_what_a_visitor_types_is_escaped_in_the_email(client, live_site, form, sent):
    answers = {**GOOD, "message": "<script>alert(1)</script> hello"}
    submit(client, live_site["host"], form, answers)
    body = sent.call_args.args[2]
    assert "<script>" not in body and "&lt;script&gt;" in body


def test_answers_are_checked_against_the_questions(client, live_site, form, sent):
    host = live_site["host"]
    bad = {"email": "nope", "class": "University", "extra": "ignored"}
    fields = _fields(submit(client, host, form, bad, status=422))
    assert fields["your_name"] == "Your name is required."
    assert "email address" in fields["email"]
    assert "Choose one of the options" in fields["class"]
    assert fields["message"] == "Message is required."
    assert fields["i_agree_to_be_contacted"] == "Please tick this box to continue."
    submit(client, host, form, {**GOOD, "your_name": "x" * 301}, status=422)
    assert not sent.called


def test_forged_or_stale_token_is_refused(client, live_site, form, manager):
    host = live_site["host"]
    submit(client, host, form, GOOD, status=422, token="1.abc.def")
    other = post(client, manager["headers"], "/forms", {"name": "Other"})
    wrong = spam.issue_token(other["id"], at=time.time() - 60)
    submit(client, host, form, GOOD, status=422, token=wrong)
    old = spam.issue_token(form["id"], at=time.time() - spam.TOKEN_MAX_AGE_SECONDS - 5)
    assert "expired" in message(submit(client, host, form, GOOD, status=422, token=old))


def test_spam_is_filed_not_refused_and_nobody_is_emailed(
    client, manager, live_site, form, sent
):
    host, h = live_site["host"], manager["headers"]
    submit(client, host, form, GOOD, website="http://buy.example")
    submit(client, host, form, GOOD, token=spam.issue_token(form["id"]))
    links = "see http://a.example and https://b.example and www.c.example"
    submit(client, host, form, {**GOOD, "message": links})
    assert not sent.called
    assert get(client, h, "/submissions")["total"] == 0
    spam_box = get(client, h, "/submissions", box="spam")["items"]
    assert sorted(s["spam_reason"] for s in spam_box) == [
        "Contains 3 web links",
        "Filled in a field hidden from people",
        "Sent within seconds of the form opening",
    ]


def test_visitor_check_when_configured(client, live_site, form, monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "TURNSTILE_SITE_KEY", "site")
    monkeypatch.setattr(config, "TURNSTILE_SECRET_KEY", "secret")

    class Answer:
        def __init__(self, ok):
            self.ok = ok

        def json(self):
            return {"success": self.ok}

    host = live_site["host"]
    assert "visitor check" in message(submit(client, host, form, GOOD, status=422))
    monkeypatch.setattr(spam.httpx, "post", lambda url, **k: Answer(False))
    submit(client, host, form, GOOD, status=422, turnstile_token="t")
    monkeypatch.setattr(spam.httpx, "post", lambda url, **k: Answer(True))
    submit(client, host, form, GOOD, turnstile_token="t")


def test_inactive_form_and_unknown_site(client, manager, live_site, form):
    patch(client, manager["headers"], f"/forms/{form['id']}", {"is_active": False})
    out = submit(client, live_site["host"], form, GOOD, status=409)
    assert "not taking messages" in message(out)
    submit(client, "nobody.example.test", form, GOOD, status=404)


def test_inbox_read_file_notes_and_delete(
    client, manager, viewer, live_site, form, sent
):
    host, h = live_site["host"], manager["headers"]
    submit(client, host, form, GOOD)
    kofi = {**GOOD, "your_name": "Kofi Mensah", "email": "kofi@example.org"}
    submit(client, host, form, kofi)
    first, second = get(client, h, "/submissions", sort="submitter_name")["items"]
    assert first["submitter_name"] == "Ama Owusu"

    # A viewer looking does not mark it read; someone who files does.
    seen = get(client, viewer["headers"], f"/submissions/{first['id']}")
    assert seen["status"] == "new"
    opened = get(client, h, f"/submissions/{first['id']}")
    assert opened["status"] == "read" and opened["handled_by"] is not None
    assert [a["label"] for a in opened["answers"]][:2] == ["Your name", "Email"]

    out = patch(
        client,
        h,
        f"/submissions/{first['id']}",
        {"status": "replied", "notes": "Called her back."},
    )
    assert out["status"] == "replied" and out["notes"] == "Called her back."
    found = get(client, h, "/submissions", q="kofi")["items"]
    assert [s["submitter_name"] for s in found] == ["Kofi Mensah"]
    assert get(client, h, "/submissions", q="jhs 1")["total"] == 2
    assert get(client, h, "/submissions", status="new")["total"] == 1

    ids = [first["id"], second["id"]]
    result = post(
        client, h, "/submissions/bulk-status", {"ids": ids, "status": "archived"}
    )
    assert result["updated"] == 2
    assert get(client, h, "/submissions")["total"] == 0
    assert get(client, h, "/submissions", box="archived")["total"] == 2
    listed = {f["name"]: f for f in get(client, h, "/forms")["items"]}
    assert listed["Enquiry"]["submission_count"] == 2
    assert listed["Enquiry"]["new_count"] == 0

    export = get(client, h, f"/forms/{form['id']}/export")
    assert [c["label"] for c in export["columns"]][:2] == ["Your name", "Email"]
    assert len(export["rows"]) == 2 and export["rows"][0]["status"] == "Archived"

    delete(client, h, f"/submissions/{first['id']}")
    result = post(client, h, "/submissions/bulk-delete", {"ids": [second["id"]]})
    assert result["deleted"] == 1


def test_form_on_a_page_cannot_be_deleted(client, manager, live_site, form):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    content = {"content": [block("form", form_id=form["id"])]}
    put(client, h, f"/pages/{about['id']}/content", content)
    r = client.delete(f"/website/forms/{form['id']}", headers=h)
    assert r.status_code == 409 and "'About us'" in message(r.json())
    result = post(client, h, "/forms/bulk-delete", {"ids": [form["id"]]})
    assert result["deleted"] == 0 and len(result["failed"]) == 1

    content = {"content": [block("hero", heading="About")]}
    put(client, h, f"/pages/{about['id']}/content", content)
    delete(client, h, f"/forms/{form['id']}")


def test_old_spam_and_messages_past_retention_are_purged(
    client, manager, live_site, form, sent, db
):
    from api.v1.website.models import WebFormSubmission

    host, h = live_site["host"], manager["headers"]
    submit(client, host, form, GOOD)
    submit(client, host, form, GOOD, website="spam")
    rows = (
        db.query(WebFormSubmission)
        .filter(WebFormSubmission.form_id == form["id"])
        .all()
    )
    for row in rows:
        row.created_at = datetime.now(UTC) - timedelta(days=40)
    db.commit()
    assert form_services.purge_old(db) == 1  # the spam only
    patch(client, h, "/site", {"submission_retention_days": 30})
    assert form_services.purge_old(db) == 1
    assert get(client, h, "/submissions", box="all")["total"] == 0
