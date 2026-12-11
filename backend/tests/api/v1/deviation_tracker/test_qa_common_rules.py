"""Regression tests for the QA "common bugs" reported against Deviation
Tracker (DEV-BUG-01…13, CB-01…CB-30 in CLAUDE.md).

Shared-tenant test DB: each test works on rows it creates itself, and
searches for text unique to them.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from api.v1.chatter.models import Message, MessageType

from .conftest import auth_only, with_pin

DVT = "/deviation_tracker"
_SIG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def _create(client, headers, **extra) -> dict:
    body = {
        "record_type": "deviation",
        "description": f"QA rules {uuid.uuid4().hex[:8]}",
        "date_of_occurrence": "2026-01-01",
        **extra,
    }
    resp = client.post(f"{DVT}/deviations", headers=auth_only(headers), json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _fields(resp) -> dict:
    return (resp.json().get("details") or {}).get("fields") or {}


# ── DEV-BUG-04: date order + past-only dates (CB-01/CB-02) ────────────────


def test_date_of_occurrence_in_the_future_is_refused(
    client, seeded_config, dvt_reporter_headers
):
    future = (date.today() + timedelta(days=30)).isoformat()
    resp = client.post(
        f"{DVT}/deviations",
        headers=auth_only(dvt_reporter_headers),
        json={
            "record_type": "deviation",
            "description": "Future occurrence",
            "date_of_occurrence": future,
            "date_initiated": future,
        },
    )
    assert resp.status_code == 422, resp.text
    assert "date_of_occurrence" in _fields(resp)
    assert "future" in _fields(resp)["date_of_occurrence"]


def test_date_initiated_before_occurrence_is_refused_on_create(
    client, seeded_config, dvt_reporter_headers
):
    resp = client.post(
        f"{DVT}/deviations",
        headers=auth_only(dvt_reporter_headers),
        json={
            "record_type": "deviation",
            "description": "Backwards dates",
            "date_of_occurrence": "2026-03-10",
            "date_initiated": "2026-03-01",
        },
    )
    assert resp.status_code == 422, resp.text
    assert _fields(resp)["date_initiated"] == (
        "Date Initiated must be on or after Date of Occurrence."
    )


def test_patch_checks_dates_against_the_stored_row(
    client, seeded_config, dvt_admin_headers
):
    created = _create(
        client,
        dvt_admin_headers,
        date_of_occurrence="2026-02-01",
        date_initiated="2026-02-05",
    )
    resp = client.patch(
        f"{DVT}/deviations/{created['id']}",
        headers=auth_only(dvt_admin_headers),
        json={"date_of_occurrence": "2026-02-10"},
    )
    assert resp.status_code == 422, resp.text
    assert "date_of_occurrence" in _fields(resp)


# ── DEV-BUG-10: plain, field-level, all-at-once messages (CB-18) ──────────


def test_whitespace_description_and_missing_date_reported_together(
    client, seeded_config, dvt_reporter_headers
):
    resp = client.post(
        f"{DVT}/deviations",
        headers=auth_only(dvt_reporter_headers),
        json={"record_type": "deviation", "description": "   "},
    )
    assert resp.status_code == 422, resp.text
    fields = _fields(resp)
    assert fields["description"] == "Description is required."
    assert "date_of_occurrence" in fields


def test_secondary_classification_message_is_plain_and_field_level(
    client, seeded_config, dvt_reporter_headers
):
    resp = client.post(
        f"{DVT}/deviations",
        headers=auth_only(dvt_reporter_headers),
        json={
            "record_type": "deviation",
            "description": "Wrong sub-field",
            "date_of_occurrence": "2026-01-01",
            "secondary_classification": "protocol",
            "method_number": "M-1",
        },
    )
    assert resp.status_code == 422, resp.text
    assert _fields(resp)["method_number"] == (
        "Method Number can only be filled in when Secondary Classification is Method."
    )


# ── DEV-BUG-08: near-duplicate names / codes (CB-13) ─────────────────────


def test_category_names_differing_by_case_or_spaces_are_duplicates(
    client, seeded_config, dvt_admin_headers
):
    tag = uuid.uuid4().hex[:6]
    headers = auth_only(dvt_admin_headers)
    first = client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"eq_{tag}", "name": f"Equipment Failure {tag}"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["code"] == f"EQ_{tag}".upper()

    dup_name = client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"OTHER_{tag}", "name": f"  equipment   FAILURE {tag} "},
    )
    assert dup_name.status_code == 409, dup_name.text
    assert "already exists" in _fields(dup_name)["name"]

    dup_code = client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"eq_{tag}", "name": f"Something else {tag}"},
    )
    assert dup_code.status_code == 409, dup_code.text
    assert "already used" in _fields(dup_code)["code"]

    second = client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"B_{tag}", "name": f"Second {tag}"},
    )
    rename = client.patch(
        f"{DVT}/categories/{second.json()['id']}",
        headers=headers,
        json={"name": f"EQUIPMENT failure {tag}"},
    )
    assert rename.status_code == 409, rename.text


def test_category_code_rejects_symbols(client, seeded_config, dvt_admin_headers):
    resp = client.post(
        f"{DVT}/categories",
        headers=auth_only(dvt_admin_headers),
        json={"code": "bad code!", "name": f"Bad {uuid.uuid4().hex[:6]}"},
    )
    assert resp.status_code == 422, resp.text
    assert "code" in _fields(resp)


# ── DEV-BUG-11 / CB-15: search with literal wildcards, sort param ─────────


def test_category_search_treats_percent_literally(
    client, seeded_config, dvt_admin_headers
):
    tag = uuid.uuid4().hex[:6]
    headers = auth_only(dvt_admin_headers)
    hit = client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"P_{tag}", "name": f"Rate 50% {tag}"},
    ).json()
    client.post(
        f"{DVT}/categories",
        headers=headers,
        json={"code": f"Q_{tag}", "name": f"Rate 50X {tag}"},
    )
    resp = client.get(f"{DVT}/categories", headers=headers, params={"q": f"50% {tag}"})
    assert resp.status_code == 200, resp.text
    assert [c["id"] for c in resp.json()] == [hit["id"]]


def test_deviation_list_sorts_by_clicked_column(
    client, seeded_config, dvt_reporter_headers
):
    tag = uuid.uuid4().hex[:8]
    for _ in range(3):
        _create(client, dvt_reporter_headers, description=f"sortme {tag}")
    headers = auth_only(dvt_reporter_headers)

    def numbers(sort: str) -> list[str]:
        resp = client.get(
            f"{DVT}/deviations",
            headers=headers,
            params={"q": tag, "sort": sort, "size": 100},
        )
        assert resp.status_code == 200, resp.text
        return [r["deviation_number"] for r in resp.json()["items"]]

    ascending = numbers("deviation_number")
    assert len(ascending) == 3
    assert ascending == sorted(ascending, key=str.lower)
    assert numbers("-deviation_number") == list(reversed(ascending))
    # An unknown key falls back to the default order rather than erroring.
    assert sorted(numbers("no_such_column")) == sorted(ascending)


def test_list_rejects_a_reversed_date_range(
    client, seeded_config, dvt_reporter_headers
):
    resp = client.get(
        f"{DVT}/deviations",
        headers=auth_only(dvt_reporter_headers),
        params={"date_from": "2026-03-01", "date_to": "2026-02-01"},
    )
    assert resp.status_code == 422, resp.text
    assert "date_to" in _fields(resp)


# ── DEV-BUG-06: cancelled / archived records are read-only (CB-27) ────────


def test_cancelled_deviation_refuses_edits_and_workflow(
    client, seeded_config, dvt_admin_headers
):
    created = _create(client, dvt_admin_headers)
    headers = auth_only(dvt_admin_headers)
    no_reason = client.post(
        f"{DVT}/deviations/{created['id']}/transition",
        headers=headers,
        json={"target": "cancelled", "reason": "   "},
    )
    assert no_reason.status_code == 422, no_reason.text
    cancel = client.post(
        f"{DVT}/deviations/{created['id']}/transition",
        headers=headers,
        json={"target": "cancelled", "reason": "Logged twice."},
    )
    assert cancel.status_code == 200, cancel.text

    edit = client.patch(
        f"{DVT}/deviations/{created['id']}",
        headers=headers,
        json={"investigation_summary": "Too late"},
    )
    assert edit.status_code == 409, edit.text
    responsible = client.put(
        f"{DVT}/deviations/{created['id']}/responsible",
        headers=headers,
        json={"user_ids": []},
    )
    assert responsible.status_code == 409, responsible.text
    capa = client.post(
        f"{DVT}/deviations/{created['id']}/convert-to-capa", headers=headers
    )
    assert capa.status_code == 409, capa.text
    # Archiving a finished record is still allowed.
    archive = client.patch(
        f"{DVT}/deviations/{created['id']}", headers=headers, json={"is_active": False}
    )
    assert archive.status_code == 200, archive.text


def test_archived_deviation_refuses_edits_until_unarchived(
    client, seeded_config, dvt_admin_headers
):
    created = _create(client, dvt_admin_headers)
    url = f"{DVT}/deviations/{created['id']}"
    headers = auth_only(dvt_admin_headers)
    assert (
        client.patch(url, headers=headers, json={"is_active": False}).status_code == 200
    )

    assert (
        client.patch(url, headers=headers, json={"study_day": "Day 2"}).status_code
        == 409
    )
    move = client.post(
        f"{url}/transition", headers=headers, json={"target": "in_progress"}
    )
    assert move.status_code == 409, move.text

    assert (
        client.patch(url, headers=headers, json={"is_active": True}).status_code == 200
    )
    assert (
        client.patch(url, headers=headers, json={"study_day": "Day 2"}).status_code
        == 200
    )


# ── DEV-BUG-02/03: CAPA guards (CB-29) ────────────────────────────────────


def _spawn_capa(client, deviation_id, headers) -> str:
    resp = client.post(
        f"{DVT}/deviations/{deviation_id}/convert-to-capa", headers=auth_only(headers)
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_capa_creator_cannot_approve_and_approval_needs_pin(
    client, seeded_config, dvt_qa_reviewer_headers, dvt_admin_headers
):
    deviation = _create(client, dvt_qa_reviewer_headers)
    capa_id = _spawn_capa(client, deviation["id"], dvt_qa_reviewer_headers)
    url = f"{DVT}/capas/{capa_id}/transition"

    own = client.post(
        url,
        headers=auth_only(dvt_qa_reviewer_headers),
        json={"target": "approved", "pin": with_pin(dvt_qa_reviewer_headers)},
    )
    assert own.status_code == 409, own.text
    assert own.json()["code"] == "transition.precondition_failed"

    no_pin = client.post(
        url, headers=auth_only(dvt_admin_headers), json={"target": "approved"}
    )
    assert no_pin.status_code == 422, no_pin.text

    wrong = client.post(
        url,
        headers=auth_only(dvt_admin_headers),
        json={"target": "approved", "pin": "0000"},
    )
    assert wrong.status_code == 401, wrong.text

    ok = client.post(
        url,
        headers=auth_only(dvt_admin_headers),
        json={"target": "approved", "pin": with_pin(dvt_admin_headers)},
    )
    assert ok.status_code == 200, ok.text


def test_capa_cannot_complete_with_open_actions(
    client, seeded_config, dvt_qa_reviewer_headers, dvt_admin_headers
):
    deviation = _create(client, dvt_qa_reviewer_headers)
    capa_id = _spawn_capa(client, deviation["id"], dvt_qa_reviewer_headers)
    admin = auth_only(dvt_admin_headers)
    url = f"{DVT}/capas/{capa_id}"

    assert (
        client.post(
            f"{url}/transition",
            headers=admin,
            json={"target": "approved", "pin": with_pin(dvt_admin_headers)},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{url}/transition", headers=admin, json={"target": "in_progress"}
        ).status_code
        == 200
    )
    client.patch(url, headers=admin, json={"corrective_action": "Fix the seal."})
    action = client.post(
        f"{url}/actions", headers=admin, json={"description": "Order new seal"}
    )
    assert action.status_code == 200, action.text

    blocked = client.post(
        f"{url}/transition", headers=admin, json={"target": "completed"}
    )
    assert blocked.status_code == 409, blocked.text
    assert "not completed" in blocked.json()["message"]

    done = client.patch(
        f"{url}/actions/{action.json()['id']}",
        headers=admin,
        json={"state": "completed"},
    )
    assert done.status_code == 200, done.text
    ok = client.post(f"{url}/transition", headers=admin, json={"target": "completed"})
    assert ok.status_code == 200, ok.text

    # A completed CAPA's action list is frozen.
    late = client.post(f"{url}/actions", headers=admin, json={"description": "Late"})
    assert late.status_code == 409, late.text


def test_cancelled_capa_is_read_only(
    client, seeded_config, dvt_qa_reviewer_headers, dvt_admin_headers
):
    deviation = _create(client, dvt_qa_reviewer_headers)
    capa_id = _spawn_capa(client, deviation["id"], dvt_qa_reviewer_headers)
    admin = auth_only(dvt_admin_headers)
    cancel = client.post(
        f"{DVT}/capas/{capa_id}/transition",
        headers=admin,
        json={"target": "cancelled", "reason": "Duplicate."},
    )
    assert cancel.status_code == 200, cancel.text
    edit = client.patch(
        f"{DVT}/capas/{capa_id}", headers=admin, json={"preventive_action": "x"}
    )
    assert edit.status_code == 409, edit.text


# ── DEV-BUG-01 / DEV-BUG-12: audit trail completeness and labels ──────────


def _messages(db, res_model, res_id):
    db.expire_all()
    return (
        db.query(Message)
        .filter(Message.res_model == res_model, Message.res_id == res_id)
        .all()
    )


def test_investigation_and_enum_changes_are_logged_with_labels(
    client, db, seeded_config, dvt_admin_headers
):
    created = _create(client, dvt_admin_headers)
    headers = auth_only(dvt_admin_headers)
    resp = client.patch(
        f"{DVT}/deviations/{created['id']}",
        headers=headers,
        json={
            "investigation_summary": "Door left ajar overnight.",
            "functional_area": "in_life",
            "directive": "<p>SOP &lt;12&gt; section 4</p>",
        },
    )
    assert resp.status_code == 200, resp.text
    move = client.post(
        f"{DVT}/deviations/{created['id']}/transition",
        headers=headers,
        json={"target": "in_progress"},
    )
    assert move.status_code == 200, move.text

    messages = _messages(db, "dvt_deviation", uuid.UUID(created["id"]))
    values = {
        tv.field_name: tv
        for m in messages
        if m.message_type == MessageType.tracking
        for tv in m.tracking_values
    }
    assert values["investigation_summary"].new_value == "Door left ajar overnight."
    assert values["functional_area"].new_value == "In-Life"
    assert values["directive"].new_value == "SOP <12> section 4"
    assert "state" not in values  # logged once, by the transition note

    notes = [m.body for m in messages if m.message_type == MessageType.note]
    assert any("State: Draft → In Progress." in (b or "") for b in notes), notes
    assert not any("in_progress" in (b or "") for b in notes)


# ── DEV-BUG-13: rich text printed exactly as typed ────────────────────────


def test_report_rich_text_keeps_formatting_and_escapes_everything_else():
    from api.v1.deviation_tracker.report_contexts import safe_rich_text

    assert safe_rich_text("<p>a &lt;b&gt; c</p>") == "<p>a &lt;b&gt; c</p>"
    assert safe_rich_text("<p><strong>x</strong></p>") == "<p><strong>x</strong></p>"
    assert (
        safe_rich_text('<img src="http://evil/x.png"><script>1</script>')
        == "&lt;img src=&quot;http://evil/x.png&quot;&gt;"
        "&lt;script&gt;1&lt;/script&gt;"
    )
    assert safe_rich_text("dose <5 mg") == "dose &lt;5 mg"


def test_transition_errors_use_labels_not_codes(
    client, seeded_config, dvt_admin_headers
):
    created = _create(client, dvt_admin_headers)
    resp = client.post(
        f"{DVT}/deviations/{created['id']}/transition",
        headers=auth_only(dvt_admin_headers),
        json={"target": "author_signed"},
    )
    assert resp.status_code == 409, resp.text
    assert (
        resp.json()["message"] == "A deviation can't move from Draft to Author Signed."
    )
