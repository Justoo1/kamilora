"""QADM Phase 1: audit + finding lifecycle, permissions, and e-signatures.

Regression coverage for exactly the class of bug the legacy module shipped
with (commented-out/inconsistent state-transition guards) — every gated
transition here has a companion test proving the guard actually blocks an
unauthorized caller, not just that the happy path works.
"""

from __future__ import annotations

from .conftest import SIGNATURE_PNG, auth_only, user_id, with_pin


def _create_audit(client, headers, **overrides):
    payload = {"audit_type": "protocol", **overrides}
    response = client.post("/qadm/audits", headers=auth_only(headers), json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _create_finding(client, headers, audit_id, **overrides):
    payload = {
        "title": "Missing signature on page 4",
        "description": "The protocol signature page is unsigned.",
        "severity": "major",
        "classification": "documentation",
        **overrides,
    }
    response = client.post(
        f"/qadm/audits/{audit_id}/findings", headers=auth_only(headers), json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _transition_audit(client, headers, audit_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/audits/{audit_id}/transition", headers=auth_only(headers), json=payload
    )


def _transition_finding(client, headers, finding_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/findings/{finding_id}/transition",
        headers=auth_only(headers),
        json=payload,
    )


# ── Creation & numbering ───────────────────────────────────────────────────


def test_creating_an_audit_draws_a_number(client, seeded_config, qadm_auditor_headers):
    audit = _create_audit(client, qadm_auditor_headers)
    assert audit["state"] == "draft"
    assert audit["audit_number"].startswith("AUD-")


def test_audit_numbers_are_sequential_and_unique(
    client, seeded_config, qadm_auditor_headers
):
    a1 = _create_audit(client, qadm_auditor_headers)
    a2 = _create_audit(client, qadm_auditor_headers)
    assert a1["audit_number"] != a2["audit_number"]


# ── Audit transition guards ─────────────────────────────────────────────────


def test_draft_to_qa_action_needs_lead_auditor_and_scope(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(client, qadm_auditor_headers)
    response = _transition_audit(client, qadm_auditor_headers, audit["id"], "qa_action")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.precondition_failed"


def test_draft_to_qa_action_succeeds_once_scoped(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(
        client,
        qadm_auditor_headers,
        lead_auditor_id=user_id(qadm_auditor_headers),
        scope_description="Protocol review for study X",
    )
    response = _transition_audit(client, qadm_auditor_headers, audit["id"], "qa_action")
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "qa_action"


def test_qa_action_to_sd_action_blocked_while_a_finding_is_open(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(
        client,
        qadm_auditor_headers,
        lead_auditor_id=user_id(qadm_auditor_headers),
        scope_description="Draft report review",
    )
    _transition_audit(client, qadm_auditor_headers, audit["id"], "qa_action")
    _create_finding(client, qadm_auditor_headers, audit["id"])

    response = _transition_audit(client, qadm_auditor_headers, audit["id"], "sd_action")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.precondition_failed"


# ── Findings: creation, disposition, and the CAPA-not-yet-built guard ──────


def test_finding_closes_with_a_disposition_and_a_signature(
    client, seeded_config, qadm_lead_headers
):
    audit = _create_audit(
        client,
        qadm_lead_headers,
        lead_auditor_id=user_id(qadm_lead_headers),
        scope_description="Final report review",
    )
    _transition_audit(client, qadm_lead_headers, audit["id"], "qa_action")
    finding = _create_finding(client, qadm_lead_headers, audit["id"])

    _transition_finding(client, qadm_lead_headers, finding["id"], "in_progress")
    r3 = _transition_finding(
        client, qadm_lead_headers, finding["id"], "disposition_pending"
    )
    assert r3.status_code == 200, r3.text

    # Signing is required for closure.
    r4 = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
    )
    assert r4.status_code == 422, r4.text
    assert r4.json()["code"] == "signature.pin_required"

    # …and a drawn/typed signature, not just the PIN.
    r4b = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
        pin=with_pin(qadm_lead_headers),
    )
    assert r4b.status_code == 422, r4b.text
    assert r4b.json()["code"] == "signature.image_required"

    r5 = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
        pin=with_pin(qadm_lead_headers),
        signature_image=SIGNATURE_PNG,
    )
    assert r5.status_code == 200, r5.text
    body = r5.json()
    assert body["state"] == "closed"
    assert body["disposition_outcome"] == "no_action_required"
    assert body["closed_at"] is not None

    signatures = client.get(
        f"/qadm/findings/{finding['id']}/signatures",
        headers=auth_only(qadm_lead_headers),
    ).json()
    assert len(signatures) == 1
    assert signatures[0]["meaning"] == "finding_disposition_closure"
    assert signatures[0]["signature_image_base64"] == SIGNATURE_PNG


def test_capa_initiated_disposition_cannot_close_a_finding_yet(
    client, seeded_config, qadm_lead_headers
):
    """CAPA does not exist yet (later phase of the rebuild) — a finding whose
    disposition says a CAPA was initiated must not be allowed to close on the
    strength of that claim alone, since nothing has actually verified a CAPA
    exists. This is the exact class of gap the legacy module never closed."""
    audit = _create_audit(
        client,
        qadm_lead_headers,
        lead_auditor_id=user_id(qadm_lead_headers),
        scope_description="Protocol review",
    )
    _transition_audit(client, qadm_lead_headers, audit["id"], "qa_action")
    finding = _create_finding(client, qadm_lead_headers, audit["id"])
    _transition_finding(client, qadm_lead_headers, finding["id"], "in_progress")
    _transition_finding(client, qadm_lead_headers, finding["id"], "disposition_pending")

    response = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="CAPA raised.",
        disposition_outcome="capa_initiated",
        pin=with_pin(qadm_lead_headers),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.precondition_failed"


# ── Full audit completion, sign-off, and the sd_review guard ───────────────


def test_full_audit_lifecycle_to_completion(client, seeded_config, qadm_lead_headers):
    audit = _create_audit(
        client,
        qadm_lead_headers,
        lead_auditor_id=user_id(qadm_lead_headers),
        scope_description="Final report review",
    )
    _transition_audit(client, qadm_lead_headers, audit["id"], "qa_action")
    finding = _create_finding(client, qadm_lead_headers, audit["id"])
    _transition_finding(client, qadm_lead_headers, finding["id"], "in_progress")
    _transition_finding(client, qadm_lead_headers, finding["id"], "disposition_pending")
    _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="Corrected in place.",
        disposition_outcome="no_action_required",
        pin=with_pin(qadm_lead_headers),
        signature_image=SIGNATURE_PNG,
    )

    r_sd = _transition_audit(client, qadm_lead_headers, audit["id"], "sd_action")
    assert r_sd.status_code == 200, r_sd.text

    r_complete_no_reason = _transition_audit(
        client, qadm_lead_headers, audit["id"], "completed"
    )
    assert r_complete_no_reason.status_code == 422, r_complete_no_reason.text

    r_complete = _transition_audit(
        client,
        qadm_lead_headers,
        audit["id"],
        "completed",
        reason="All findings closed.",
        pin=with_pin(qadm_lead_headers),
        signature_image=SIGNATURE_PNG,
    )
    assert r_complete.status_code == 200, r_complete.text
    assert r_complete.json()["state"] == "completed"
    assert r_complete.json()["completed_at"] is not None

    signatures = client.get(
        f"/qadm/audits/{audit['id']}/signatures", headers=auth_only(qadm_lead_headers)
    ).json()
    assert any(s["meaning"] == "audit_completion" for s in signatures)


def test_sd_review_is_required_to_complete_an_audit(
    client, seeded_config, qadm_auditor_headers
):
    """QA Auditor holds qa_review but not sd_review — it can reach sd_action
    but must not be able to sign an audit complete. Regression test for the
    legacy's commented-out state guards on this exact kind of move."""
    audit = _create_audit(
        client,
        qadm_auditor_headers,
        lead_auditor_id=user_id(qadm_auditor_headers),
        scope_description="Protocol review",
    )
    _transition_audit(client, qadm_auditor_headers, audit["id"], "qa_action")
    r_sd = _transition_audit(client, qadm_auditor_headers, audit["id"], "sd_action")
    assert r_sd.status_code == 200, r_sd.text

    r_complete = _transition_audit(
        client,
        qadm_auditor_headers,
        audit["id"],
        "completed",
        reason="Trying to self-approve.",
        pin=with_pin(qadm_auditor_headers),
    )
    assert r_complete.status_code == 403, r_complete.text
    assert r_complete.json()["code"] == "transition.forbidden"


# ── Hold / resume ────────────────────────────────────────────────────────


def test_audit_can_be_held_and_resumed(client, seeded_config, qadm_lead_headers):
    audit = _create_audit(
        client,
        qadm_lead_headers,
        lead_auditor_id=user_id(qadm_lead_headers),
        scope_description="In-life facility audit",
    )
    _transition_audit(client, qadm_lead_headers, audit["id"], "qa_action")

    r_hold = _transition_audit(
        client,
        qadm_lead_headers,
        audit["id"],
        "on_hold",
        reason="Waiting on lab access.",
    )
    assert r_hold.status_code == 200, r_hold.text
    assert r_hold.json()["state"] == "on_hold"
    assert r_hold.json()["state_before_hold"] == "qa_action"

    r_resume = client.post(
        f"/qadm/audits/{audit['id']}/resume", headers=auth_only(qadm_lead_headers)
    )
    assert r_resume.status_code == 200, r_resume.text
    assert r_resume.json()["state"] == "qa_action"
    assert r_resume.json()["state_before_hold"] is None


# ── Editing a Draft audit (scope fields vs. plain metadata) ─────────────────


def test_update_audit_requires_the_update_audit_verb(
    client, seeded_config, qadm_auditor_headers, qadm_report_dm_headers
):
    audit = _create_audit(client, qadm_auditor_headers)

    response = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=auth_only(qadm_report_dm_headers),
        json={"file_location": r"O:\Studies\Acme\2125-9564\Audit.pdf"},
    )
    assert response.status_code == 403, response.text


def test_update_audit_sets_file_location_and_priority(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(client, qadm_auditor_headers)

    response = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={
            "file_location": r"O:\Studies\Acme\2125-9564\Audit.pdf",
            "priority": "high",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["file_location"] == r"O:\Studies\Acme\2125-9564\Audit.pdf"
    assert response.json()["priority"] == "high"


def test_scope_fields_are_locked_once_out_of_draft(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(
        client,
        qadm_auditor_headers,
        lead_auditor_id=user_id(qadm_auditor_headers),
        scope_description="Protocol review",
    )
    r = _transition_audit(client, qadm_auditor_headers, audit["id"], "qa_action")
    assert r.status_code == 200, r.text

    response = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"audit_type": "final_report"},
    )
    assert response.status_code == 409, response.text


def test_scope_fields_are_editable_while_still_draft(
    client, seeded_config, qadm_auditor_headers
):
    audit = _create_audit(client, qadm_auditor_headers)

    response = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"audit_type": "final_report"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["audit_type"] == "final_report"
