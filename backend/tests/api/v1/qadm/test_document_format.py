"""QADM Phase 3: Document Format — config, checklist, lifecycle, e-signature.

The legacy ``study.document.format`` workflow is the bug this phase fixes:
its DM/QA/SD transition guards were commented out over time until the
workflow was effectively wide open. Every test here that exercises a guarded
transition has a companion proving the guard actually blocks an unauthorized
caller — not just that the happy path works.
"""

from __future__ import annotations

import uuid

from .conftest import SIGNATURE_PNG, auth_only, with_pin


def _create_format_type(client, headers, *, optional_task=False, **overrides):
    """Names are unique per company now (ignoring case and spacing), and the
    test tenant is shared across modules, so each gets a unique suffix.

    ``optional_task`` adds one non-required checklist task: a record needs a
    checklist to be created at all (QADM-BUG-01), but tests about other
    rules shouldn't have to work through it."""
    payload = {
        "name": "Toxicokinetics (TK)",
        "standard_time_frame_days": 14,
        **overrides,
    }
    payload["name"] = f"{payload['name']} {uuid.uuid4().hex[:6]}"
    response = client.post(
        "/qadm/document-format-types", headers=auth_only(headers), json=payload
    )
    assert response.status_code == 200, response.text
    format_type = response.json()
    if optional_task:
        _create_task_template(
            client,
            headers,
            format_type["id"],
            name="Optional cross-check",
            sequence=99,
            is_required=False,
        )
    return format_type


def _create_task_template(client, headers, format_type_id, **overrides):
    payload = {
        "name": "Draft compiled",
        "sequence": 1,
        "is_required": True,
        **overrides,
    }
    response = client.post(
        f"/qadm/document-format-types/{format_type_id}/tasks",
        headers=auth_only(headers),
        json=payload,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_production(client, headers, format_type_id, **overrides):
    payload = {"format_type_id": format_type_id, **overrides}
    response = client.post(
        "/qadm/document-formats", headers=auth_only(headers), json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _transition(client, headers, production_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/document-formats/{production_id}/transition",
        headers=auth_only(headers),
        json=payload,
    )


def _transition_task(client, headers, production_id, task_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/document-formats/{production_id}/tasks/{task_id}/transition",
        headers=auth_only(headers),
        json=payload,
    )


def _list_tasks(client, headers, production_id):
    response = client.get(
        f"/qadm/document-formats/{production_id}/tasks", headers=auth_only(headers)
    )
    assert response.status_code == 200, response.text
    return response.json()


# ── Config: format types + task templates ──────────────────────────────────


def test_format_type_and_task_template_crud_requires_configure(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(client, qadm_lead_headers, name="Draft Document Format")
    assert ft["standard_time_frame_days"] == 14

    task = _create_task_template(client, qadm_lead_headers, ft["id"])
    assert task["format_type_id"] == ft["id"]

    # A bare "Report Production DM" holder has no `configure` verb.
    response = client.post(
        "/qadm/document-format-types",
        headers=auth_only(qadm_report_dm_headers),
        json={"name": "Should fail", "standard_time_frame_days": 5},
    )
    assert response.status_code == 403, response.text


# ── Creation & numbering ────────────────────────────────────────────────────


def test_creating_a_production_draws_a_number_and_instantiates_tasks(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(client, qadm_lead_headers, name="ECG Format")
    _create_task_template(
        client, qadm_lead_headers, ft["id"], name="Compile ECG traces", sequence=1
    )
    _create_task_template(
        client, qadm_lead_headers, ft["id"], name="QC review", sequence=2
    )

    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    assert production["production_number"].startswith("RPT-")
    assert production["state"] == "draft"
    assert production["due_date"] is not None

    tasks = _list_tasks(client, qadm_report_dm_headers, production["id"])
    assert [t["name"] for t in tasks] == ["Compile ECG traces", "QC review"]
    assert all(t["state"] == "pending" for t in tasks)


# ── Checklist-gated dm_action -> qa_action ──────────────────────────────────


def test_dm_action_to_qa_action_blocked_until_required_tasks_done(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(client, qadm_lead_headers, name="DFA Format")
    _create_task_template(
        client, qadm_lead_headers, ft["id"], name="Compile DFA", sequence=1
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])

    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")

    response = _transition(
        client, qadm_report_dm_headers, production["id"], "qa_action"
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.precondition_failed"

    tasks = _list_tasks(client, qadm_report_dm_headers, production["id"])
    task_id = tasks[0]["id"]
    r1 = _transition_task(
        client, qadm_report_dm_headers, production["id"], task_id, "in_progress"
    )
    assert r1.status_code == 200, r1.text
    r2 = _transition_task(
        client, qadm_report_dm_headers, production["id"], task_id, "completed"
    )
    assert r2.status_code == 200, r2.text

    response = _transition(
        client, qadm_report_dm_headers, production["id"], "qa_action"
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "qa_action"


def test_a_waived_required_task_also_satisfies_the_checklist_gate(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(client, qadm_lead_headers, name="Ophthalmology Format")
    _create_task_template(
        client, qadm_lead_headers, ft["id"], name="Exam photos", sequence=1
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")

    tasks = _list_tasks(client, qadm_report_dm_headers, production["id"])
    task_id = tasks[0]["id"]

    # Cannot waive without a reason.
    r1 = _transition_task(
        client, qadm_report_dm_headers, production["id"], task_id, "waived"
    )
    assert r1.status_code == 422, r1.text

    r2 = _transition_task(
        client,
        qadm_report_dm_headers,
        production["id"],
        task_id,
        "waived",
        reason="No photos required for this species.",
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["waived_reason"] == "No photos required for this species."

    response = _transition(
        client, qadm_report_dm_headers, production["id"], "qa_action"
    )
    assert response.status_code == 200, response.text


def test_checklist_tasks_cannot_be_worked_outside_dm_action(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Integrated Document Format"
    )
    _create_task_template(
        client, qadm_lead_headers, ft["id"], name="Compile sections", sequence=1
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    # Still in draft — never entered dm_action.
    tasks = _list_tasks(client, qadm_report_dm_headers, production["id"])
    response = _transition_task(
        client, qadm_report_dm_headers, production["id"], tasks[0]["id"], "in_progress"
    )
    assert response.status_code == 409, response.text


# ── The critical regression: report_qa_action is actually enforced ─────────


def test_qa_action_to_sd_action_requires_report_qa_action(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    """Regression test for the legacy's exact bug: ``study.document.format``'s
    DM/QA/SD guards were commented out over time until this move needed no
    permission at all. A bare 'Report Production DM' holder must be refused."""
    ft = _create_format_type(
        client, qadm_lead_headers, name="Final Document Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")
    _transition(client, qadm_report_dm_headers, production["id"], "qa_action")

    response = _transition(
        client, qadm_report_dm_headers, production["id"], "sd_action"
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "transition.forbidden"


# ── Full lifecycle to completion, with e-signature ──────────────────────────


def test_full_lifecycle_to_completion_with_signature(
    client, seeded_config, qadm_lead_headers, qadm_admin_headers, qadm_report_sd_headers
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Protocol Format", optional_task=True
    )
    # Quality Admin holds report_dm_action (among others), unlike QA Lead.
    production = _create_production(client, qadm_admin_headers, ft["id"])
    _transition(client, qadm_admin_headers, production["id"], "dm_action")
    _transition(client, qadm_admin_headers, production["id"], "qa_action")
    r_sd = _transition(client, qadm_lead_headers, production["id"], "sd_action")
    assert r_sd.status_code == 200, r_sd.text

    # QA Lead holds report_sd_action too, but exercise the standalone SD
    # add-on here to prove it is independently sufficient.
    r_no_sig = _transition(
        client,
        qadm_report_sd_headers,
        production["id"],
        "completed",
        reason="Approved.",
    )
    assert r_no_sig.status_code == 422, r_no_sig.text
    assert r_no_sig.json()["code"] == "signature.pin_required"

    # Completion needs a drawn/typed signature too, not just the PIN.
    r_no_image = _transition(
        client,
        qadm_report_sd_headers,
        production["id"],
        "completed",
        reason="Approved.",
        pin=with_pin(qadm_report_sd_headers),
    )
    assert r_no_image.status_code == 422, r_no_image.text
    assert r_no_image.json()["code"] == "signature.image_required"
    assert "signature_image" in r_no_image.json()["details"]["fields"]

    r_not_png = _transition(
        client,
        qadm_report_sd_headers,
        production["id"],
        "completed",
        reason="Approved.",
        pin=with_pin(qadm_report_sd_headers),
        signature_image="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
    )
    assert r_not_png.status_code == 422, r_not_png.text

    r_complete = _transition(
        client,
        qadm_report_sd_headers,
        production["id"],
        "completed",
        reason="Approved.",
        pin=with_pin(qadm_report_sd_headers),
        signature_image=SIGNATURE_PNG,
    )
    assert r_complete.status_code == 200, r_complete.text
    assert r_complete.json()["state"] == "completed"

    signatures = client.get(
        f"/qadm/document-formats/{production['id']}/signatures",
        headers=auth_only(qadm_report_sd_headers),
    ).json()
    assert len(signatures) == 1
    assert signatures[0]["meaning"] == "report_production_sd_approval"
    assert signatures[0]["signature_image_base64"] == SIGNATURE_PNG


# ── Hold / resume ────────────────────────────────────────────────────────


def test_production_can_be_held_and_resumed(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Safety Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")

    # A bare DM holder lacks report_qa_action, which hold/cancel require.
    r_hold_denied = _transition(
        client, qadm_report_dm_headers, production["id"], "on_hold", reason="Pause."
    )
    assert r_hold_denied.status_code == 403, r_hold_denied.text

    r_hold = _transition(
        client, qadm_lead_headers, production["id"], "on_hold", reason="Pause."
    )
    assert r_hold.status_code == 200, r_hold.text
    assert r_hold.json()["state_before_hold"] == "dm_action"

    r_resume = client.post(
        f"/qadm/document-formats/{production['id']}/resume",
        headers=auth_only(qadm_lead_headers),
    )
    assert r_resume.status_code == 200, r_resume.text
    assert r_resume.json()["state"] == "dm_action"


# ── Follow-up actions (ad-hoc, mirrors the legacy's study.format.action) ───


def _create_follow_up_action(client, headers, production_id, **overrides):
    payload = {"title": "Send back to SD", **overrides}
    return client.post(
        f"/qadm/document-formats/{production_id}/actions",
        headers=auth_only(headers),
        json=payload,
    )


def test_creating_a_follow_up_action_requires_a_dm_qa_or_sd_verb(
    client,
    seeded_config,
    qadm_lead_headers,
    qadm_report_dm_headers,
    qadm_capa_action_owner_headers,
):
    ft = _create_format_type(
        client,
        qadm_lead_headers,
        name="Amended Final Document Format",
        optional_task=True,
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])

    # "CAPA Action Owner" holds none of report_dm_action/qa_action/sd_action.
    denied = _create_follow_up_action(
        client, qadm_capa_action_owner_headers, production["id"]
    )
    assert denied.status_code == 403, denied.text

    created = _create_follow_up_action(client, qadm_report_dm_headers, production["id"])
    assert created.status_code == 200, created.text
    assert created.json()["state"] == "draft"

    listed = client.get(
        f"/qadm/document-formats/{production['id']}/actions",
        headers=auth_only(qadm_report_dm_headers),
    )
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1


def test_follow_up_action_is_row_scoped_to_its_assignee(
    client,
    seeded_config,
    qadm_lead_headers,
    qadm_report_dm_headers,
    qadm_capa_action_owner_headers,
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Validation Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])

    not_assigned = _create_follow_up_action(
        client, qadm_report_dm_headers, production["id"], title="Unassigned task"
    ).json()

    # Not the assignee, and holds none of the DM/QA/SD verbs.
    response = client.patch(
        f"/qadm/document-formats/{production['id']}/actions/{not_assigned['id']}",
        headers=auth_only(qadm_capa_action_owner_headers),
        json={"state": "in_progress"},
    )
    assert response.status_code == 403, response.text

    assignee_id = client.get(
        "/users/me", headers=auth_only(qadm_capa_action_owner_headers)
    ).json()["id"]
    own = _create_follow_up_action(
        client,
        qadm_report_dm_headers,
        production["id"],
        title="Assigned task",
        assignee_id=assignee_id,
    ).json()

    response2 = client.patch(
        f"/qadm/document-formats/{production['id']}/actions/{own['id']}",
        headers=auth_only(qadm_capa_action_owner_headers),
        json={"state": "completed"},
    )
    assert response2.status_code == 200, response2.text
    assert response2.json()["state"] == "completed"
    assert response2.json()["completed_at"] is not None


# ── Editing a Draft production (scope fields vs. plain metadata) ───────────


def test_file_location_is_plain_metadata_anyone_with_read_can_edit(
    client,
    seeded_config,
    qadm_lead_headers,
    qadm_report_dm_headers,
    qadm_auditor_headers,
):
    """QA Auditor holds `read` but none of the report_*_action verbs — proves
    file_location isn't gated like the scope fields below."""
    ft = _create_format_type(
        client, qadm_lead_headers, name="Metadata Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])

    response = client.patch(
        f"/qadm/document-formats/{production['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"file_location": r"O:\Studies\Acme\2125-9564\Report\Draft.docx"},
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["file_location"]
        == r"O:\Studies\Acme\2125-9564\Report\Draft.docx"
    )


def test_scope_fields_require_a_review_verb(
    client,
    seeded_config,
    qadm_lead_headers,
    qadm_report_dm_headers,
    qadm_auditor_headers,
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Scope Verb Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])

    response = client.patch(
        f"/qadm/document-formats/{production['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"dm_owner_id": None},
    )
    assert response.status_code == 403, response.text


def test_scope_fields_are_locked_once_out_of_draft(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = _create_format_type(
        client, qadm_lead_headers, name="Scope Lock Format", optional_task=True
    )
    production = _create_production(client, qadm_report_dm_headers, ft["id"])
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")

    response = client.patch(
        f"/qadm/document-formats/{production['id']}",
        headers=auth_only(qadm_report_dm_headers),
        json={"dm_owner_id": None},
    )
    assert response.status_code == 409, response.text


def test_changing_format_type_recomputes_due_date_and_regenerates_checklist(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft_a = _create_format_type(
        client, qadm_lead_headers, name="Swap Format A", standard_time_frame_days=5
    )
    _create_task_template(client, qadm_lead_headers, ft_a["id"], name="A-only task")
    ft_b = _create_format_type(
        client, qadm_lead_headers, name="Swap Format B", standard_time_frame_days=20
    )
    _create_task_template(client, qadm_lead_headers, ft_b["id"], name="B-only task")

    production = _create_production(client, qadm_report_dm_headers, ft_a["id"])
    original_due_date = production["due_date"]

    response = client.patch(
        f"/qadm/document-formats/{production['id']}",
        headers=auth_only(qadm_report_dm_headers),
        json={"format_type_id": ft_b["id"]},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["format_type_id"] == ft_b["id"]
    assert updated["due_date"] != original_due_date

    tasks = _list_tasks(client, qadm_report_dm_headers, production["id"])
    assert [t["name"] for t in tasks] == ["B-only task"]
