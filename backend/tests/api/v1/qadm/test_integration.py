"""End-to-end closed-loop integration tests tying multiple QADM phases
together — the scenarios the approved plan calls out explicitly: a finding
that spawns a CAPA all the way through to the audit itself completing, and
(covered in test_deviation.py) a deviation that spawns a CAPA through to its
own closure. Each phase's own test file already covers its transitions in
isolation; this file proves the phases actually compose.
"""

from __future__ import annotations

from .conftest import SIGNATURE_PNG, auth_only, user_id, with_pin


def test_finding_to_capa_to_closure_to_audit_completion(
    client, seeded_config, qadm_lead_headers
):
    """The full closed loop: raise a finding, convert it to a CAPA (without
    waiting for the CAPA itself to close), close the finding as
    capa_initiated, then complete the audit — proving the audit's
    "every finding closed, or capa_initiated with capa_id set" precondition
    is satisfied by a *real* spawned-and-linked CAPA, not just the claim."""
    audit = client.post(
        "/qadm/audits",
        headers=auth_only(qadm_lead_headers),
        json={
            "audit_type": "protocol",
            "lead_auditor_id": user_id(qadm_lead_headers),
            "scope_description": "Final report review",
        },
    ).json()
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "qa_action"},
    )
    finding = client.post(
        f"/qadm/audits/{audit['id']}/findings",
        headers=auth_only(qadm_lead_headers),
        json={
            "title": "Deviation from SOP",
            "description": "Step 4 was skipped.",
            "severity": "major",
            "classification": "procedural",
        },
    ).json()

    capa = client.post(
        f"/qadm/findings/{finding['id']}/convert-to-capa",
        headers=auth_only(qadm_lead_headers),
    ).json()
    assert capa["state"] == "draft"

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
    r_close_finding = client.post(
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
    assert r_close_finding.status_code == 200, r_close_finding.text

    # The audit does not wait for the CAPA itself to close — only that
    # follow-up was properly initiated and actually linked.
    r_sd = client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "sd_action"},
    )
    assert r_sd.status_code == 200, r_sd.text

    r_complete = client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={
            "target": "completed",
            "reason": "All findings closed or properly routed to CAPA.",
            "pin": with_pin(qadm_lead_headers),
            "signature_image": SIGNATURE_PNG,
        },
    )
    assert r_complete.status_code == 200, r_complete.text
    assert r_complete.json()["state"] == "completed"

    # The CAPA itself is still mid-lifecycle — completing the audit never
    # required it to close, only that it exist and be linked.
    capa_after = client.get(
        f"/qadm/capas/{capa['id']}", headers=auth_only(qadm_lead_headers)
    ).json()
    assert capa_after["state"] == "draft"
    assert capa_after["source_id"] == finding["id"]
