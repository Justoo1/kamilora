"""Announcements: drafts, publishing (shown at once, emailed once when the
kind is on), who sees one, withdrawing, back to draft, and the state rules."""

from api.v1.company.models import EmailNotificationSetting
from core.email_settings import PORTAL_ANNOUNCEMENTS

from .conftest import P, pget, ppost, thread


def _switch(db, company_id, enabled=True):
    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == PORTAL_ANNOUNCEMENTS,
    ).delete()
    db.add(
        EmailNotificationSetting(
            company_id=company_id, category=PORTAL_ANNOUNCEMENTS, enabled=enabled
        )
    )
    db.commit()


def _new(client, headers, status=201, **body):
    payload = {"title": "Sports day", "body": "<p>Friday, bring water.</p>", **body}
    r = client.post(f"{P}/announcements", headers=headers, json=payload)
    assert r.status_code == status, r.text
    return r.json()


def _titles(client, headers):
    return [a["title"] for a in pget(client, headers, "/my/announcements")["items"]]


def test_draft_publish_email_once(client, db, school, ptl_manager, world, kwame, sent):
    _switch(db, school.id)
    h = ptl_manager["headers"]
    a = _new(client, h, body="<p>Friday.</p><script>alert(1)</script>")
    assert a["status"] == "draft" and "<script>" not in a["body"]
    assert a["reach_students"] == 3 and a["reach_emails"] == 2
    assert _titles(client, kwame) == [], "drafts are never shown"

    sent.reset_mock()
    out = ppost(client, h, f"/announcements/{a['id']}/publish")
    assert out["status"] == "published"
    assert _titles(client, kwame) == ["Sports day"]
    to = sorted(c.kwargs["to"] for c in sent.call_args_list)
    assert to == sorted([world["emails"]["Kofi"], world["emails"]["Ama"]])
    assert "Friday." in sent.call_args_list[0].kwargs["html_body"]
    got = pget(client, h, f"/announcements/{a['id']}")
    assert got["emailed_count"] == 2 and got["emailed_at"] is not None
    assert "Emailed to 2 addresses." in thread(
        client, h, "portal_announcements", a["id"]
    )

    # Withdraw, back to draft, publish again: not emailed a second time.
    r = client.post(
        f"{P}/announcements/{a['id']}/withdraw", headers=h, json={"reason": " "}
    )
    assert r.status_code == 422
    ppost(client, h, f"/announcements/{a['id']}/withdraw", {"reason": "Wrong date"})
    assert _titles(client, kwame) == []
    ppost(client, h, f"/announcements/{a['id']}/to-draft")
    sent.reset_mock()
    ppost(client, h, f"/announcements/{a['id']}/publish")
    assert sent.call_args_list == []
    notes = thread(client, h, "portal_announcements", a["id"])
    assert "Withdrawn from the portal: Wrong date" in notes
    # One entry per status change, in words: no field-tracking row with codes.
    assert notes.count("Published to the portal: Whole school") == 2
    assert notes.count("Back to draft.") == 1
    assert "Status:" not in notes and "withdrawn ->" not in notes


def test_audience_change_is_noted_by_label(client, ptl_manager, setup):
    h = ptl_manager["headers"]
    a = _new(client, h)
    r = client.patch(
        f"{P}/announcements/{a['id']}",
        headers=h,
        json={"audience": "classes", "class_ids": [setup["p3a"]["id"]]},
    )
    assert r.status_code == 200, r.text
    notes = thread(client, h, "portal_announcements", a["id"])
    assert "Who it is for: Whole school → Classes." in notes
    assert "Audience:" not in notes


def test_kind_off_sends_nothing(client, db, school, ptl_manager, world, sent):
    _switch(db, school.id, enabled=False)
    h = ptl_manager["headers"]
    a = _new(client, h)
    sent.reset_mock()
    ppost(client, h, f"/announcements/{a['id']}/publish")
    assert sent.call_args_list == []
    assert pget(client, h, f"/announcements/{a['id']}")["emailed_at"] is None


def test_audience_decides_who_sees_it(client, ptl_manager, setup, world, kwame):
    h = ptl_manager["headers"]
    for title, body in (
        ("P3", {"audience": "grade_levels", "grade_level_ids": [setup["p3"]["id"]]}),
        ("P4", {"audience": "grade_levels", "grade_level_ids": [setup["p4"]["id"]]}),
        ("3A", {"audience": "classes", "class_ids": [setup["p3a"]["id"]]}),
        ("4A next year", {"audience": "classes", "class_ids": [setup["p4a"]["id"]]}),
        ("Students only", {"for_guardians": False, "for_students": True}),
        ("Pinned", {"pinned": True}),
    ):
        a = _new(client, h, title=title, **body)
        ppost(client, h, f"/announcements/{a['id']}/publish")
    seen = _titles(client, kwame)
    assert seen[0] == "Pinned", "pinned first"
    assert sorted(seen) == ["3A", "P3", "Pinned"]
    one = pget(client, kwame, "/my/announcements")["items"][0]
    assert pget(client, kwame, f"/my/announcements/{one['id']}")["title"] == "Pinned"


def test_rules_on_saving(client, ptl_manager, setup, world):
    h = ptl_manager["headers"]
    r = client.post(
        f"{P}/announcements", headers=h, json={"title": "  ", "body": "<p>x</p>"}
    )
    assert r.status_code == 422 and "Title is required" in r.text
    r = client.post(
        f"{P}/announcements",
        headers=h,
        json={"title": "X", "audience": "classes", "class_ids": []},
    )
    assert r.status_code == 422 and "at least one class" in r.text
    r = client.post(
        f"{P}/announcements",
        headers=h,
        json={"title": "X", "for_guardians": False, "for_students": False},
    )
    assert r.status_code == 422 and "who it is for" in r.text
    empty = _new(client, h, title="Empty", body="<p></p>")
    r = client.post(f"{P}/announcements/{empty['id']}/publish", headers=h)
    assert r.status_code == 422 and "Write the message" in r.text


def test_published_is_read_only_except_pinning(client, ptl_manager, ptl_user, world):
    a = _new(client, ptl_manager["headers"])
    ppost(client, ptl_manager["headers"], f"/announcements/{a['id']}/publish")
    r = client.patch(
        f"{P}/announcements/{a['id']}",
        headers=ptl_manager["headers"],
        json={"title": "New"},
    )
    assert r.status_code == 409 and "except to pin" in r.text
    r = client.patch(
        f"{P}/announcements/{a['id']}",
        headers=ptl_user["headers"],
        json={"pinned": True},
    )
    assert r.status_code == 403
    r = client.patch(
        f"{P}/announcements/{a['id']}",
        headers=ptl_manager["headers"],
        json={"pinned": True},
    )
    assert r.status_code == 200 and r.json()["pinned"] is True


def test_permissions_and_bulk_delete(client, ptl_manager, ptl_user, ptl_viewer, world):
    draft = _new(client, ptl_user["headers"], title="Draft")
    r = client.post(
        f"{P}/announcements/{draft['id']}/publish", headers=ptl_user["headers"]
    )
    assert r.status_code == 403, "publishing needs Portal Manager"
    r = client.post(
        f"{P}/announcements", headers=ptl_viewer["headers"], json={"title": "X"}
    )
    assert r.status_code == 403
    live = _new(client, ptl_manager["headers"], title="Live")
    ppost(client, ptl_manager["headers"], f"/announcements/{live['id']}/publish")
    out = ppost(
        client,
        ptl_manager["headers"],
        "/announcements/bulk-delete",
        {"ids": [draft["id"], live["id"]]},
    )
    assert out["done"] == 1 and "only drafts" in out["skipped"][0]


def test_list_search_filter_sort(client, ptl_manager, world):
    h = ptl_manager["headers"]
    _new(client, h, title="Bravo")
    a = _new(client, h, title="Alpha 100%")
    ppost(client, h, f"/announcements/{a['id']}/publish")
    assert [
        x["title"] for x in pget(client, h, "/announcements", sort="title")["items"]
    ] == [
        "Alpha 100%",
        "Bravo",
    ]
    assert pget(client, h, "/announcements", status="draft")["total"] == 1
    assert pget(client, h, "/announcements", q="%")["total"] == 1
    item = pget(client, h, "/announcements", q="alpha")["items"][0]
    assert item["audience_text"] == "Whole school — guardians"
