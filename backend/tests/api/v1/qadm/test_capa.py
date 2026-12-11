"""QADM Phase 4: CAPA — net-new (the legacy module had none of this).

Covers the full lifecycle and effectiveness-check loop, the closed-loop
finding->CAPA spawn, and — mirroring every other phase's regression
discipline — a test proving the ``capa_close`` guard actually blocks a
caller who can manage a CAPA but may not close one.
"""

from __future__ import annotations

from .conftest import SIGNATURE_PNG, auth_only, user_id, with_pin


def _create_audit_and_finding(client, headers):
    audit = client.post(
        "/qadm/audits",
        headers=auth_only(headers),
        json={
            "audit_type": "protocol",
            "lead_auditor_id": user_id(headers),
            "scope_description": "Protocol review",
        },
    ).json()
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(headers),
        json={"target": "qa_action"},
    )
    finding = client.post(
        f"/qadm/audits/{audit['id']}/findings",
        headers=auth_only(headers),
        json={
            "title": "Deviation from SOP",
            "description": "Step 4 was skipped.",
            "severity": "major",
            "classification": "procedural",
        },
    ).json()
    return audit, finding


def _create_direct_capa(client, headers, **overrides):
    payload = {
        "source_type": "management_review",
        "problem_description": "Recurring data entry errors in Q3.",
        **overrides,
    }
    response = client.post("/qadm/capas", headers=auth_only(headers), json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _transition_capa(client, headers, capa_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/capas/{capa_id}/transition", headers=auth_only(headers), json=payload
    )


def _advance_to_pending_effectiveness_check(client, headers, capa):
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={"problem_description": capa["problem_description"]},
    )
    r1 = _transition_capa(client, headers, capa["id"], "investigation")
    assert r1.status_code == 200, r1.text

    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={"root_cause_method": "five_whys", "root_cause_summary": "Training gap."},
    )
    r2 = _transition_capa(client, headers, capa["id"], "action_planning")
    assert r2.status_code == 200, r2.text

    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={
            "corrective_action_plan": "Retrain staff on data entry procedure.",
            "owner_id": user_id(headers),
            "due_date": "2026-12-31",
        },
    )
    r3 = _transition_capa(client, headers, capa["id"], "implementation")
    assert r3.status_code == 200, r3.text

    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={
            "implementation_notes": "Training completed 2026-11-01.",
            "implemented_at": "2026-01-15T00:00:00Z",
            "effectiveness_check_due_date": "2027-02-01",
        },
    )
    r4 = _transition_capa(client, headers, capa["id"], "pending_effectiveness_check")
    assert r4.status_code == 200, r4.text
    return r4.json()


# ── Creation ─────────────────────────────────────────────────────────────


def test_direct_capa_creation_draws_a_number(client, seeded_config, qadm_lead_headers):
    capa = _create_direct_capa(client, qadm_lead_headers)
    assert capa["capa_number"].startswith("QCAPA-")
    assert capa["state"] == "draft"
    assert capa["source_type"] == "management_review"
    assert capa["source_id"] is None


# ── Full lifecycle, effectiveness-check loop, and the critical regression ──


def test_full_lifecycle_requires_effective_outcome_to_close(
    client, seeded_config, qadm_lead_headers
):
    capa = _create_direct_capa(client, qadm_lead_headers)
    _advance_to_pending_effectiveness_check(client, qadm_lead_headers, capa)

    # Cannot close without an "effective" outcome recorded first.
    r_premature = _transition_capa(
        client, qadm_lead_headers, capa["id"], "closed", reason="Done."
    )
    assert r_premature.status_code == 409, r_premature.text
    assert r_premature.json()["code"] == "transition.precondition_failed"

    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_lead_headers),
        json={
            "effectiveness_check_outcome": "effective",
            "effectiveness_check_notes": "Confirmed.",
        },
    )

    r_no_sig = _transition_capa(
        client, qadm_lead_headers, capa["id"], "closed", reason="Verified effective."
    )
    assert r_no_sig.status_code == 422, r_no_sig.text
    assert r_no_sig.json()["code"] == "signature.pin_required"

    r_close = _transition_capa(
        client,
        qadm_lead_headers,
        capa["id"],
        "closed",
        reason="Verified effective.",
        pin=with_pin(qadm_lead_headers),
    )
    assert r_close.status_code == 200, r_close.text
    assert r_close.json()["state"] == "closed"

    signatures = client.get(
        f"/qadm/capas/{capa['id']}/signatures", headers=auth_only(qadm_lead_headers)
    ).json()
    assert len(signatures) == 1
    assert signatures[0]["meaning"] == "capa_closure"


def test_capa_close_requires_the_capa_close_verb(
    client, seeded_config, qadm_auditor_headers
):
    """Regression test: QA Auditor holds capa_manage (can run a CAPA through
    the whole investigation/action-plan/implementation workflow) but not
    capa_close — closing must still be refused."""
    capa = _create_direct_capa(client, qadm_auditor_headers)
    _advance_to_pending_effectiveness_check(client, qadm_auditor_headers, capa)
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"effectiveness_check_outcome": "effective"},
    )

    response = _transition_capa(
        client,
        qadm_auditor_headers,
        capa["id"],
        "closed",
        reason="Trying to self-close.",
        pin=with_pin(qadm_auditor_headers),
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "transition.forbidden"


def test_not_effective_outcome_reopens_to_action_planning(
    client, seeded_config, qadm_lead_headers
):
    capa = _create_direct_capa(client, qadm_lead_headers)
    _advance_to_pending_effectiveness_check(client, qadm_lead_headers, capa)

    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_lead_headers),
        json={"effectiveness_check_outcome": "not_effective"},
    )

    r_reopen_no_reason = _transition_capa(
        client, qadm_lead_headers, capa["id"], "action_planning"
    )
    assert r_reopen_no_reason.status_code == 422, r_reopen_no_reason.text

    r_reopen = _transition_capa(
        client,
        qadm_lead_headers,
        capa["id"],
        "action_planning",
        reason="Training alone did not fix the root cause.",
    )
    assert r_reopen.status_code == 200, r_reopen.text
    assert r_reopen.json()["state"] == "action_planning"


# ── Closed-loop linkage: finding -> CAPA ────────────────────────────────────


def test_convert_finding_to_capa_links_both_directions(
    client, seeded_config, qadm_lead_headers
):
    _audit, finding = _create_audit_and_finding(client, qadm_lead_headers)

    response = client.post(
        f"/qadm/findings/{finding['id']}/convert-to-capa",
        headers=auth_only(qadm_lead_headers),
    )
    assert response.status_code == 200, response.text
    capa = response.json()
    assert capa["source_type"] == "audit_finding"
    assert capa["source_id"] == finding["id"]

    updated_finding = client.get(
        f"/qadm/findings/{finding['id']}", headers=auth_only(qadm_lead_headers)
    ).json()
    assert updated_finding["capa_id"] == capa["id"]
    assert updated_finding["disposition_outcome"] == "capa_initiated"


def test_a_finding_cannot_be_converted_to_capa_twice(
    client, seeded_config, qadm_lead_headers
):
    _audit, finding = _create_audit_and_finding(client, qadm_lead_headers)
    client.post(
        f"/qadm/findings/{finding['id']}/convert-to-capa",
        headers=auth_only(qadm_lead_headers),
    )
    response = client.post(
        f"/qadm/findings/{finding['id']}/convert-to-capa",
        headers=auth_only(qadm_lead_headers),
    )
    assert response.status_code == 409, response.text


def test_a_linked_finding_can_now_close_with_capa_initiated_disposition(
    client, seeded_config, qadm_lead_headers
):
    """The Phase 1 regression test proved this fails *without* a real link.
    Once spawn_capa_from_finding has actually run, closing must succeed."""
    _audit, finding = _create_audit_and_finding(client, qadm_lead_headers)
    client.post(
        f"/qadm/findings/{finding['id']}/convert-to-capa",
        headers=auth_only(qadm_lead_headers),
    )

    client.post(
        f"/qadm/findings/{finding['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "in_progress"},
    )
    client.post(
        f"/qadm/findings/{finding['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "disposition_pending"},
    )
    response = client.post(
        f"/qadm/findings/{finding['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={
            "target": "closed",
            "reason": "CAPA initiated and linked.",
            "disposition_outcome": "capa_initiated",
            "pin": with_pin(qadm_lead_headers),
            "signature_image": SIGNATURE_PNG,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "closed"


# ── CAPA actions: row-scoping ────────────────────────────────────────────


def test_capa_action_owner_can_only_update_their_own_row(
    client, seeded_config, qadm_lead_headers, qadm_capa_action_owner_headers
):
    capa = _create_direct_capa(client, qadm_lead_headers)
    action = client.post(
        f"/qadm/capas/{capa['id']}/actions",
        headers=auth_only(qadm_lead_headers),
        json={"description": "Update the SOP.", "owner_id": user_id(qadm_lead_headers)},
    ).json()

    # Not the owner of this action.
    response = client.patch(
        f"/qadm/capas/{capa['id']}/actions/{action['id']}",
        headers=auth_only(qadm_capa_action_owner_headers),
        json={"state": "in_progress"},
    )
    assert response.status_code == 403, response.text

    own_action = client.post(
        f"/qadm/capas/{capa['id']}/actions",
        headers=auth_only(qadm_lead_headers),
        json={
            "description": "Update the training log.",
            "owner_id": user_id(qadm_capa_action_owner_headers),
        },
    ).json()

    response2 = client.patch(
        f"/qadm/capas/{capa['id']}/actions/{own_action['id']}",
        headers=auth_only(qadm_capa_action_owner_headers),
        json={"state": "in_progress"},
    )
    assert response2.status_code == 200, response2.text
    assert response2.json()["state"] == "in_progress"


def test_owning_a_capa_action_is_not_enough_without_the_verb(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    """Regression test for a real gap found during Phase 7 hardening:
    ownership alone used to be sufficient to update a CAPA action, with no
    check for the `capa_action_update` verb at all — meaning *any* qadm user
    assigned as owner_id, holding no CAPA-related permission whatsoever,
    could act on it. 'Report Production DM' holds neither `capa_manage` nor
    `capa_action_update`; being the row's owner must not be enough."""
    capa = _create_direct_capa(client, qadm_lead_headers)
    action = client.post(
        f"/qadm/capas/{capa['id']}/actions",
        headers=auth_only(qadm_lead_headers),
        json={
            "description": "Update the SOP.",
            "owner_id": user_id(qadm_report_dm_headers),
        },
    ).json()

    response = client.patch(
        f"/qadm/capas/{capa['id']}/actions/{action['id']}",
        headers=auth_only(qadm_report_dm_headers),
        json={"state": "in_progress"},
    )
    assert response.status_code == 403, response.text
