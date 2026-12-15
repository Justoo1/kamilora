"""The site's own history (settings, addresses, menus, redirects, files and
deletions, none of which has a thread of its own), and the rules tightened
with it: who may delete what visitors can see, redirect circles, form
question keys, the inbox's boxes and the export's limit."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from api.v1.website.services import events as event_services
from api.v1.website.services import forms as form_services
from api.v1.website.services import pages as page_services
from api.v1.website.services import posts as post_services

from .conftest import (
    delete,
    get,
    message,
    pages_by_slug,
    patch,
    post,
    put,
    thread,
    upload,
)


def history(client, headers, site) -> str:
    return thread(client, headers, "web_sites", site["id"])


# ── History ───────────────────────────────────────────────────────────────────


def test_settings_changes_are_written_with_old_and_new(client, manager, site):
    h = manager["headers"]
    patch(
        client, h, "/site",
        {
            "name": "Hilltop School",
            "maintenance_mode": True,
            "theme": {"primary": "#7C3AED"},
            "contact": {"phone": "030 111 2222"},
        },
    )  # fmt: skip
    text = history(client, h, site)
    assert "Site settings changed." in text
    assert "→ Hilltop School" in text
    assert "Maintenance mode: No → Yes" in text
    assert "Changed: colours and fonts, contact details" in text
    # The values of a whole object are not spilled into the entry.
    assert "#7C3AED" not in text and "030 111 2222" not in text

    # Saving the same again writes nothing.
    before = text.count("Site settings changed.")
    patch(client, h, "/site", {"name": "Hilltop School", "maintenance_mode": True})
    assert history(client, h, site).count("Site settings changed.") == before


def test_switching_on_and_off_addresses_and_menus_are_written(client, manager, site):
    h = manager["headers"]
    assert f"Address added: {site['host']}." in history(client, h, site)

    post(client, h, f"/pages/{pages_by_slug(client, h)['home']['id']}/publish")
    post(client, h, "/site/publish", {"is_published": True})
    post(client, h, "/site/publish", {"is_published": True})
    post(client, h, "/site/publish", {"is_published": False})
    text = history(client, h, site)
    assert text.count("Site switched on") == 1
    assert text.count("Site switched off") == 1

    second = post(
        client, h, "/domains", {"kind": "custom", "value": "www.hilltop.example.test"}
    )
    post(client, h, f"/domains/{second['id']}/primary")
    client.delete(f"/website/domains/{second['id']}", headers=h)
    put(
        client, h, "/nav/footer",
        {"items": [{"label": "Find us", "url": "/contact"}, {"label": "Fees", "url": "/fees"}]},
    )  # fmt: skip
    put(client, h, "/nav/footer", {"items": []})
    text = history(client, h, site)
    assert "Main address changed to www.hilltop.example.test." in text
    assert "Address removed: www.hilltop.example.test." in text
    assert f"The main address is now {site['host']}." in text
    assert "Footer menu saved: Find us, Fees." in text
    assert "Footer menu emptied." in text


def test_redirects_and_files_are_written(client, manager, site):
    h = manager["headers"]
    made = post(client, h, "/redirects", {"from_path": "/old", "to_path": "/about"})
    put(
        client,
        h,
        f"/redirects/{made['id']}",
        {"from_path": "/old", "to_path": "/contact"},
    )
    delete(client, h, f"/redirects/{made['id']}")

    photo = upload(client, h, name="gate.png")
    patch(client, h, f"/media/{photo['id']}", {"alt_text": "The front gate"})
    delete(client, h, f"/media/{photo['id']}")

    text = history(client, h, site)
    assert "Redirect added: /old → /about." in text
    assert "Redirect changed: /old → /about is now /old → /contact." in text
    assert "Redirect deleted: /old → /contact." in text
    assert "File uploaded: gate.png." in text
    assert "Description: (empty) → The front gate" in text
    assert "File deleted: gate.png." in text


def test_deleted_pages_posts_and_events_are_written(client, manager, site):
    h = manager["headers"]
    about = pages_by_slug(client, h)["about"]
    delete(client, h, f"/pages/{about['id']}")
    news = post(client, h, "/posts", {"title": "Sports day", "body": "<p>Results</p>"})
    delete(client, h, f"/posts/{news['id']}")
    a = post(client, h, "/events", {"title": "Open day", "start_date": "2030-03-14"})
    b = post(client, h, "/events", {"title": "Speech day", "start_date": "2030-07-01"})
    result = post(client, h, "/events/bulk-delete", {"ids": [a["id"], b["id"]]})
    assert result == {"deleted": 2, "failed": []}

    text = history(client, h, site)
    assert "Page deleted: About us (/about)." in text
    assert "Post deleted: Sports day (Draft)." in text
    assert "Events deleted (2):" in text and "Open day" in text and "Speech day" in text


def test_history_cannot_be_read_without_the_website(client, outsider, manager, site):
    r = client.get(
        f"/chatter/web_sites/{site['id']}/messages", headers=outsider["headers"]
    )
    assert r.status_code in (403, 404)


# ── Deleting what visitors can see ────────────────────────────────────────────


def test_deleting_public_content_needs_the_publish_right(
    client, db, manager, company, site
):
    h = manager["headers"]
    news = post(client, h, "/posts", {"title": "Sports day", "body": "<p>Results</p>"})
    post(client, h, f"/posts/{news['id']}/publish", {})
    draft = post(client, h, "/posts", {"title": "Not yet", "body": "<p>Soon</p>"})
    event = post(
        client, h, "/events",
        {"title": "Open day", "start_date": "2030-03-14", "is_published": True},
    )  # fmt: skip
    contact = pages_by_slug(client, h)["contact"]
    post(client, h, f"/pages/{contact['id']}/publish")

    for call in (
        lambda: post_services.delete_post(
            db, news["id"], company_id=company.id, can_publish=False
        ),
        lambda: event_services.delete_event(
            db, event["id"], company_id=company.id, can_publish=False
        ),
        lambda: page_services.delete_page(
            db, contact["id"], company_id=company.id, can_publish=False
        ),
    ):
        with pytest.raises(HTTPException) as refused:
            call()
        assert refused.value.status_code == 409
        assert "Only someone who may publish can delete it" in str(refused.value.detail)

    # In a batch the draft goes and the public one is named with the reason.
    result = post_services.bulk_delete_posts(
        db, [news["id"], draft["id"]], company_id=company.id, can_publish=False
    )
    assert result.deleted == 1
    assert [(f.label, "may publish" in f.reason) for f in result.failed] == [
        ("Sports day", True)
    ]

    # Someone who may publish deletes all three.
    delete(client, h, f"/posts/{news['id']}")
    delete(client, h, f"/events/{event['id']}")
    delete(client, h, f"/pages/{contact['id']}")


def test_a_publish_time_already_past_is_refused(client, manager, site):
    h = manager["headers"]
    made = post(client, h, "/posts", {"title": "Late", "body": "<p>Text</p>"})
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    r = client.post(
        f"/website/posts/{made['id']}/publish", headers=h, json={"publish_at": past}
    )
    assert r.status_code == 422
    assert "Publish time must be still to come" in message(r.json())
    assert get(client, h, f"/posts/{made['id']}")["status"] == "draft"


# ── Redirects ─────────────────────────────────────────────────────────────────


def test_a_redirect_circle_of_any_length_is_refused(client, manager, site):
    h = manager["headers"]
    post(client, h, "/redirects", {"from_path": "/a", "to_path": "/b"})
    post(client, h, "/redirects", {"from_path": "/b", "to_path": "/c"})
    r = client.post(
        "/website/redirects", headers=h, json={"from_path": "/c", "to_path": "/a"}
    )
    assert r.status_code == 422
    assert "leads back to /c through other redirects" in message(r.json())
    # A chain that ends somewhere is fine.
    post(client, h, "/redirects", {"from_path": "/c", "to_path": "/about"})


# ── Files ─────────────────────────────────────────────────────────────────────


def test_renaming_keeps_dots_that_are_part_of_the_name(client, manager, site):
    h = manager["headers"]
    photo = upload(client, h, name="plan.png")
    out = patch(client, h, f"/media/{photo['id']}", {"file_name": "Site plan v2.1"})
    assert out["file_name"] == "Site plan v2.1.png"
    out = patch(client, h, f"/media/{photo['id']}", {"file_name": "Site plan.JPG"})
    assert out["file_name"] == "Site plan.png"


def test_pictures_with_no_description_can_be_listed(client, manager, editor, site):
    h = manager["headers"]
    upload(client, h, name="described.png", alt_text="The hall")
    upload(client, editor["headers"], name="bare.png")
    bare = get(client, h, "/media", missing_alt="true")["items"]
    assert [m["file_name"] for m in bare] == ["bare.png"]
    assert get(client, h, "/media")["total"] == 2
    # Sorted by who uploaded each, both ways, without losing a row.
    up = [m["file_name"] for m in get(client, h, "/media", sort="uploaded_by")["items"]]
    down = [
        m["file_name"] for m in get(client, h, "/media", sort="-uploaded_by")["items"]
    ]
    assert sorted(up) == ["bare.png", "described.png"] and down == up[::-1]


# ── Forms and messages ────────────────────────────────────────────────────────

FIELDS = [
    {"label": "Your name", "type": "text", "required": True},
    {"label": "Email", "type": "email", "required": True},
]


def test_a_form_needs_a_question(client, manager, site):
    r = client.post(
        "/website/forms",
        headers=manager["headers"],
        json={"name": "Empty", "fields": []},
    )
    assert r.status_code == 422
    assert "Add at least one question." in message(r.json())


def test_a_new_question_never_takes_a_saved_questions_key(client, manager, site):
    h = manager["headers"]
    form = post(client, h, "/forms", {"name": "Enquiry", "fields": FIELDS})
    saved = {f["label"]: f for f in form["fields"]}
    assert saved["Email"]["key"] == "email"
    # A second "Email" placed before the saved one.
    fields = [
        saved["Your name"],
        {"label": "Email", "type": "email"},
        saved["Email"],
    ]
    out = patch(client, h, f"/forms/{form['id']}", {"fields": fields})
    assert [f["key"] for f in out["fields"]] == ["your_name", "email_2", "email"]

    twice = [saved["Email"], saved["Email"]]
    r = client.patch(f"/website/forms/{form['id']}", headers=h, json={"fields": twice})
    assert r.status_code == 422
    assert "Two questions have the key 'email'." in message(r.json())


def test_social_link_errors_name_the_network(client, manager, site):
    r = client.patch(
        "/website/site",
        headers=manager["headers"],
        json={"social": {"facebook": "facebook.com/hilltop"}},
    )
    assert r.status_code == 422
    fields = r.json().get("details", {}).get("fields") or r.json()["detail"]["fields"]
    assert fields == {
        "social.facebook": "Facebook link must start with http:// or https://."
    }


@pytest.fixture
def messages(client, db, manager, company, site):
    """A form with one message of each of three statuses."""
    from api.v1.website.models import SubmissionStatus, WebFormSubmission

    form = post(
        client, manager["headers"], "/forms", {"name": "Enquiry", "fields": FIELDS}
    )
    rows = {}
    for status in (
        SubmissionStatus.new,
        SubmissionStatus.spam,
        SubmissionStatus.archived,
    ):
        row = WebFormSubmission(
            company_id=company.id,
            form_id=form["id"],
            status=status,
            data=[{"key": "your_name", "label": "Your name", "value": status.value}],
            submitter_name=status.value,
            search_text=status.value,
        )
        db.add(row)
        rows[status.value] = row
    db.commit()
    return {"form": form, "ids": {k: str(v.id) for k, v in rows.items()}}


def test_a_status_never_pulls_spam_into_the_inbox(client, manager, messages):
    h = manager["headers"]
    assert get(client, h, "/submissions", status="spam")["total"] == 0
    assert get(client, h, "/submissions", status="spam", box="spam")["total"] == 1
    assert get(client, h, "/submissions", status="spam", box="all")["total"] == 1
    assert get(client, h, "/submissions", status="new")["total"] == 1
    assert get(client, h, "/submissions", status="new", box="archived")["total"] == 0
    assert get(client, h, "/submissions", box="all")["total"] == 3


def test_deleted_messages_are_noted_on_the_form_without_their_contents(
    client, manager, messages
):
    h, form, ids = manager["headers"], messages["form"], messages["ids"]
    delete(client, h, f"/submissions/{ids['new']}")
    result = post(
        client, h, "/submissions/bulk-delete", {"ids": [ids["spam"], ids["archived"]]}
    )
    assert result["deleted"] == 2
    text = thread(client, h, "web_forms", form["id"])
    assert "was deleted (status: New)." in text
    assert "2 messages were deleted." in text


def test_the_export_says_when_it_was_cut_short(client, db, manager, company, messages):
    h, form = manager["headers"], messages["form"]
    out = get(client, h, f"/forms/{form['id']}/export")
    # Spam is left out; nothing was cut.
    assert out["total"] == 2 and out["truncated"] is False and len(out["rows"]) == 2
    cut = form_services.export_rows(
        db, company_id=company.id, form_id=form["id"], limit=1
    )
    assert cut["total"] == 2 and cut["truncated"] is True and len(cut["rows"]) == 1
