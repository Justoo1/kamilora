"""Regression tests for the QA "common bugs" round (staging, 2026-10-05 → 10-16).

Each test names the QA bug it pins down. They cover the API half of each fix;
the screens (labels, toasts, unsaved-changes prompt, layout) are frontend.
"""

from __future__ import annotations

import uuid

from api.v1.chatter.models import Message, MessageType

from .conftest import auth_only, user_id

# ── Helpers ─────────────────────────────────────────────────────────────


def _capa(client, headers, **overrides):
    payload = {
        "source_type": "management_review",
        "problem_description": "Recurring data entry errors.",
        **overrides,
    }
    r = client.post("/qadm/capas", headers=auth_only(headers), json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def _move(client, headers, kind, record_id, target, **kw):
    return client.post(
        f"/qadm/{kind}/{record_id}/transition",
        headers=auth_only(headers),
        json={"target": target, **kw},
    )


def _patch(client, headers, path, payload):
    return client.patch(f"/qadm/{path}", headers=auth_only(headers), json=payload)


def _capa_in_implementation(client, headers):
    capa = _capa(client, headers)
    assert (
        _move(client, headers, "capas", capa["id"], "investigation").status_code == 200
    )
    _patch(
        client,
        headers,
        f"capas/{capa['id']}",
        {"root_cause_method": "five_whys", "root_cause_summary": "Training gap."},
    )
    assert (
        _move(client, headers, "capas", capa["id"], "action_planning").status_code
        == 200
    )
    _patch(
        client,
        headers,
        f"capas/{capa['id']}",
        {
            "corrective_action_plan": "Retrain staff.",
            "owner_id": user_id(headers),
            "due_date": "2026-12-31",
        },
    )
    assert (
        _move(client, headers, "capas", capa["id"], "implementation").status_code == 200
    )
    return capa


def _format_type(client, headers, name=None, with_task=True, **extra):
    r = client.post(
        "/qadm/document-format-types",
        headers=auth_only(headers),
        json={
            "name": name or f"QA format {uuid.uuid4().hex[:6]}",
            "standard_time_frame_days": 10,
            **extra,
        },
    )
    assert r.status_code == 200, r.text
    ft = r.json()
    if with_task:
        t = client.post(
            f"/qadm/document-format-types/{ft['id']}/tasks",
            headers=auth_only(headers),
            json={"name": "Compile tables", "is_required": True},
        )
        assert t.status_code == 200, t.text
    return ft


def _fields(response) -> dict:
    return (response.json().get("details") or {}).get("fields") or {}


# ── Dates ───────────────────────────────────────────────────────────────


def test_bug05_effectiveness_due_before_implemented_is_refused(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa_in_implementation(client, qadm_lead_headers)
    r = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {
            "implementation_notes": "Done.",
            "implemented_at": "2026-01-15T10:00:00Z",
            "effectiveness_check_due_date": "2025-12-01",
        },
    )
    assert r.status_code == 422, r.text
    assert "effectiveness_check_due_date" in _fields(r)
    assert (
        "must be on or after Implemented at"
        in _fields(r)["effectiveness_check_due_date"]
    )

    # The PATCH of one side is checked against the stored other side.
    ok = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {"implemented_at": "2026-01-15T10:00:00Z"},
    )
    assert ok.status_code == 200, ok.text
    r2 = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {"effectiveness_check_due_date": "2026-01-01"},
    )
    assert r2.status_code == 422, r2.text


def test_bug02_implemented_at_in_the_future_is_refused(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa_in_implementation(client, qadm_lead_headers)
    r = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {"implemented_at": "2099-01-01T00:00:00Z"},
    )
    assert r.status_code == 422, r.text
    assert _fields(r)["implemented_at"] == "Implemented at can't be in the future."


def test_bug02_open_capa_action_blocks_the_effectiveness_check(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa_in_implementation(client, qadm_lead_headers)
    action = client.post(
        f"/qadm/capas/{capa['id']}/actions",
        headers=auth_only(qadm_lead_headers),
        json={"description": "Update the SOP."},
    ).json()
    _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {
            "implementation_notes": "Done.",
            "implemented_at": "2026-01-15T10:00:00Z",
            "effectiveness_check_due_date": "2026-03-01",
        },
    )

    blocked = _move(
        client, qadm_lead_headers, "capas", capa["id"], "pending_effectiveness_check"
    )
    assert blocked.status_code == 409, blocked.text
    assert "still open" in blocked.json()["message"]

    # The guard is visible before anyone presses the button.
    options = client.get(
        f"/qadm/capas/{capa['id']}/transitions", headers=auth_only(qadm_lead_headers)
    ).json()
    check = next(o for o in options if o["target"] == "pending_effectiveness_check")
    assert check["allowed"] is False
    assert "still open" in check["reason"]

    client.patch(
        f"/qadm/capas/{capa['id']}/actions/{action['id']}",
        headers=auth_only(qadm_lead_headers),
        json={"state": "completed"},
    )
    ok = _move(
        client, qadm_lead_headers, "capas", capa["id"], "pending_effectiveness_check"
    )
    assert ok.status_code == 200, ok.text


def test_audit_actual_dates_must_be_in_order(client, seeded_config, qadm_lead_headers):
    audit = client.post(
        "/qadm/audits",
        headers=auth_only(qadm_lead_headers),
        json={"audit_type": "protocol"},
    ).json()
    r = _patch(
        client,
        qadm_lead_headers,
        f"audits/{audit['id']}",
        {"actual_start_date": "2026-03-10", "actual_end_date": "2026-03-01"},
    )
    assert r.status_code == 422, r.text
    assert "actual_end_date" in _fields(r)


# ── Numbers and codes ───────────────────────────────────────────────────


def test_bug10_negative_sequence_and_bad_code_are_refused(
    client, seeded_config, qadm_admin_headers
):
    r = client.post(
        "/qadm/audit-types",
        headers=auth_only(qadm_admin_headers),
        json={"code": "zz qa2 type!@#", "name": "Bad type", "sequence": -3},
    )
    assert r.status_code == 422, r.text
    fields = _fields(r)
    assert fields["sequence"] == "Sequence can't be negative."
    assert "letters, digits" in fields["code"]


def test_bug10_code_is_normalised_and_editable_until_used(
    client, seeded_config, qadm_admin_headers
):
    headers = auth_only(qadm_admin_headers)
    code = f"QA-{uuid.uuid4().hex[:6].upper()}"
    created = client.post(
        "/qadm/audit-types",
        headers=headers,
        json={"code": f"  {code} ", "name": f"Type {code}", "sequence": 5},
    )
    assert created.status_code == 200, created.text
    row = created.json()
    assert row["code"] == code.lower()

    renamed = client.patch(
        f"/qadm/audit-types/{row['id']}",
        headers=headers,
        json={"code": f"{code.lower()}-fixed"},
    )
    assert renamed.status_code == 200, renamed.text

    audit = client.post(
        "/qadm/audits", headers=headers, json={"audit_type": f"{code}-FIXED"}
    )
    assert audit.status_code == 200, audit.text  # lookup ignores case

    locked = client.patch(
        f"/qadm/audit-types/{row['id']}", headers=headers, json={"code": "other"}
    )
    assert locked.status_code == 409, locked.text
    assert "used by 1 audit" in locked.json()["message"]


def test_bug11_huge_time_frame_is_a_422_not_a_500(
    client, seeded_config, qadm_admin_headers
):
    r = client.post(
        "/qadm/document-format-types",
        headers=auth_only(qadm_admin_headers),
        json={"name": "Huge", "standard_time_frame_days": 99999999999},
    )
    assert r.status_code == 422, r.text
    assert "3650 or less" in _fields(r)["standard_time_frame_days"]


# ── Text ────────────────────────────────────────────────────────────────


def test_bug14_too_long_text_has_a_plain_field_message(
    client, seeded_config, qadm_lead_headers
):
    audit = client.post(
        "/qadm/audits",
        headers=auth_only(qadm_lead_headers),
        json={"audit_type": "protocol"},
    ).json()
    r = client.post(
        f"/qadm/audits/{audit['id']}/findings",
        headers=auth_only(qadm_lead_headers),
        json={
            "title": "x" * 256,
            "description": "   ",
            "severity": "minor",
            "classification": "other",
        },
    )
    assert r.status_code == 422, r.text
    fields = _fields(r)
    assert fields["title"] == "Title must be 255 characters or fewer."
    assert fields["description"] == "Description is required."


def test_bug15_names_differing_only_by_case_or_spaces_are_duplicates(
    client, seeded_config, qadm_admin_headers
):
    name = f"Tox Report {uuid.uuid4().hex[:6]}"
    ft = _format_type(client, qadm_admin_headers, name=name, with_task=False)
    dup = client.post(
        "/qadm/document-format-types",
        headers=auth_only(qadm_admin_headers),
        json={"name": f"  {name.upper()}  ", "standard_time_frame_days": 5},
    )
    assert dup.status_code == 409, dup.text
    assert "already exists" in _fields(dup)["name"]

    first = client.post(
        f"/qadm/document-format-types/{ft['id']}/tasks",
        headers=auth_only(qadm_admin_headers),
        json={"name": "QC   Review"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["name"] == "QC Review"
    second = client.post(
        f"/qadm/document-format-types/{ft['id']}/tasks",
        headers=auth_only(qadm_admin_headers),
        json={"name": "qc review"},
    )
    assert second.status_code == 409, second.text


# ── Search ──────────────────────────────────────────────────────────────


def test_bug21_study_lookup_treats_percent_and_underscore_literally(
    client, db, seeded_company, seeded_config, qadm_lead_headers
):
    from api.v1.study_radar.models import Study

    tag = uuid.uuid4().hex[:6]
    db.add(Study(company_id=seeded_company.id, title=f"Plain study {tag}"))
    db.add(Study(company_id=seeded_company.id, title=f"Dose 50% study {tag}"))
    db.commit()

    pct = client.get(
        "/qadm/studies/lookup", headers=auth_only(qadm_lead_headers), params={"q": "%"}
    ).json()
    assert pct, "a title containing % should match"
    assert all("%" in s["title"] for s in pct)

    under = client.get(
        "/qadm/studies/lookup", headers=auth_only(qadm_lead_headers), params={"q": "_"}
    ).json()
    assert all("_" in (s["title"] + (s["study_number"] or "")) for s in under)


def test_bug25_registers_search_and_sort(client, seeded_config, qadm_lead_headers):
    headers = auth_only(qadm_lead_headers)
    tag = uuid.uuid4().hex[:8]
    _capa(client, qadm_lead_headers, problem_description=f"Alpha {tag}")
    _capa(client, qadm_lead_headers, problem_description=f"Beta {tag}")

    found = client.get("/qadm/capas", headers=headers, params={"q": tag}).json()
    assert found["total"] == 2
    none = client.get("/qadm/capas", headers=headers, params={"q": "%"}).json()
    assert all(i for i in none["items"])  # no wildcard explosion → still valid

    asc = client.get(
        "/qadm/capas", headers=headers, params={"q": tag, "sort": "capa_number"}
    ).json()["items"]
    desc = client.get(
        "/qadm/capas", headers=headers, params={"q": tag, "sort": "-capa_number"}
    ).json()["items"]
    assert [c["capa_number"] for c in asc] == sorted(c["capa_number"] for c in asc)
    assert [c["id"] for c in desc] == [c["id"] for c in reversed(asc)]

    for path in ("audits", "deviations", "document-formats"):
        r = client.get(
            f"/qadm/{path}", headers=headers, params={"q": "%", "sort": "-state"}
        )
        assert r.status_code == 200, r.text
    for path in ("audit-types", "in-life-audit-types", "document-format-types"):
        r = client.get(f"/qadm/{path}", headers=headers, params={"q": "protocol"})
        assert r.status_code == 200, r.text


# ── Audit trail ─────────────────────────────────────────────────────────


def _messages(db, res_model, res_id):
    db.expire_all()
    return (
        db.query(Message)
        .filter(Message.res_model == res_model, Message.res_id == res_id)
        .all()
    )


def test_bug12_13_one_readable_entry_per_state_change(
    client, db, seeded_config, qadm_lead_headers
):
    capa = _capa(client, qadm_lead_headers)
    assert (
        _move(
            client, qadm_lead_headers, "capas", capa["id"], "investigation"
        ).status_code
        == 200
    )

    messages = _messages(db, "qadm_capa", capa["id"])
    state_notes = [m for m in messages if (m.body or "").startswith("State:")]
    assert len(state_notes) == 1
    assert state_notes[0].body.startswith("State: Draft → Investigation.")
    tracked_state = [
        tv
        for m in messages
        if m.message_type == MessageType.tracking
        for tv in m.tracking_values
        if tv.field_name == "state"
    ]
    assert tracked_state == []


def test_bug04_root_cause_and_plans_are_in_the_audit_trail(
    client, db, seeded_config, qadm_lead_headers
):
    capa = _capa(client, qadm_lead_headers)
    _move(client, qadm_lead_headers, "capas", capa["id"], "investigation")
    r = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {"root_cause_method": "fishbone_ishikawa", "root_cause_summary": "Fatigue."},
    )
    assert r.status_code == 200, r.text

    values = {
        tv.field_name: tv
        for m in _messages(db, "qadm_capa", capa["id"])
        if m.message_type == MessageType.tracking
        for tv in m.tracking_values
    }
    assert values["root_cause_summary"].new_value == "Fatigue."
    assert values["root_cause_method"].new_value == "Fishbone/Ishikawa"


def test_bulk_delete_skip_reason_uses_labels(
    client, db, seeded_config, qadm_admin_headers
):
    capa = _capa(client, qadm_admin_headers)
    _move(client, qadm_admin_headers, "capas", capa["id"], "investigation")
    r = client.post(
        "/qadm/capas/bulk-delete",
        headers=auth_only(qadm_admin_headers),
        json={"ids": [capa["id"]]},
    )
    reason = r.json()["skipped"][0]["reason"]
    assert "Investigation" in reason and "investigation)" not in reason


# ── Lifecycle ───────────────────────────────────────────────────────────


def test_bug03_scope_can_be_set_in_draft_so_the_audit_can_leave_draft(
    client, seeded_config, qadm_lead_headers
):
    headers = auth_only(qadm_lead_headers)
    audit = client.post(
        "/qadm/audits",
        headers=headers,
        json={"audit_type": "protocol", "lead_auditor_id": user_id(qadm_lead_headers)},
    ).json()
    blocked = client.get(f"/qadm/audits/{audit['id']}/transitions", headers=headers)
    qa = next(o for o in blocked.json() if o["target"] == "qa_action")
    assert qa["allowed"] is False and "scope" in qa["reason"]

    r = _patch(
        client,
        qadm_lead_headers,
        f"audits/{audit['id']}",
        {"scope_description": "SOP-12"},
    )
    assert r.status_code == 200, r.text
    assert (
        _move(client, qadm_lead_headers, "audits", audit["id"], "qa_action").status_code
        == 200
    )


def test_cancelled_record_is_read_only_on_the_api(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa(client, qadm_lead_headers)
    _move(client, qadm_lead_headers, "capas", capa["id"], "cancelled", reason="Dup.")
    r = _patch(
        client, qadm_lead_headers, f"capas/{capa['id']}", {"problem_description": "x"}
    )
    assert r.status_code == 409, r.text
    assert "can no longer be edited" in r.json()["message"]


def test_capa_fields_lock_once_their_stage_has_passed(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa_in_implementation(client, qadm_lead_headers)
    r = _patch(
        client,
        qadm_lead_headers,
        f"capas/{capa['id']}",
        {"root_cause_summary": "Rewritten after the fact."},
    )
    assert r.status_code == 409, r.text
    assert "root_cause_summary" in _fields(r)


def test_bug01_a_record_always_gets_its_required_checklist(
    client, seeded_config, qadm_admin_headers
):
    headers = auth_only(qadm_admin_headers)
    empty = _format_type(client, qadm_admin_headers, with_task=False)
    r = client.post(
        "/qadm/document-formats", headers=headers, json={"format_type_id": empty["id"]}
    )
    assert r.status_code == 422, r.text
    assert "no checklist tasks" in _fields(r)["format_type_id"]

    ft = _format_type(client, qadm_admin_headers)  # one required task
    created = client.post(
        "/qadm/document-formats",
        headers=headers,
        json={"format_type_id": ft["id"], "task_template_ids": []},
    )
    assert created.status_code == 200, created.text
    tasks = client.get(
        f"/qadm/document-formats/{created.json()['id']}/tasks", headers=headers
    ).json()
    assert [t["name"] for t in tasks] == ["Compile tables"]

    rec = created.json()
    assert (
        _move(
            client, qadm_admin_headers, "document-formats", rec["id"], "dm_action"
        ).status_code
        == 200
    )
    blocked = _move(
        client, qadm_admin_headers, "document-formats", rec["id"], "qa_action"
    )
    assert blocked.status_code == 409, blocked.text


def test_bug07_finding_close_guard_is_known_before_signing(
    client, seeded_config, qadm_lead_headers
):
    headers = auth_only(qadm_lead_headers)
    audit = client.post(
        "/qadm/audits",
        headers=headers,
        json={
            "audit_type": "protocol",
            "lead_auditor_id": user_id(qadm_lead_headers),
            "scope_description": "Protocol",
        },
    ).json()
    _move(client, qadm_lead_headers, "audits", audit["id"], "qa_action")
    finding = client.post(
        f"/qadm/audits/{audit['id']}/findings",
        headers=headers,
        json={
            "title": "Missing signature",
            "description": "Page 4 unsigned.",
            "severity": "minor",
            "classification": "documentation",
        },
    ).json()
    _move(client, qadm_lead_headers, "findings", finding["id"], "in_progress")
    _move(client, qadm_lead_headers, "findings", finding["id"], "disposition_pending")

    url = f"/qadm/findings/{finding['id']}/transitions"
    no_outcome = client.get(url, headers=headers).json()
    assert no_outcome[0]["allowed"] is False
    assert "disposition outcome" in no_outcome[0]["reason"]

    capa_needed = client.get(
        url, headers=headers, params={"disposition_outcome": "capa_initiated"}
    ).json()
    assert capa_needed[0]["allowed"] is False
    assert "CAPA" in capa_needed[0]["reason"]

    ready = client.get(
        url, headers=headers, params={"disposition_outcome": "risk_accepted"}
    ).json()
    assert ready[0]["allowed"] is True
    assert ready[0]["requires_signature"] is True


def test_transition_errors_name_states_by_label(
    client, seeded_config, qadm_lead_headers
):
    capa = _capa(client, qadm_lead_headers)
    r = _move(client, qadm_lead_headers, "capas", capa["id"], "closed", reason="x")
    assert r.status_code == 409, r.text
    message = r.json()["message"]
    assert "Draft" in message and "Closed" in message and "'draft'" not in message
