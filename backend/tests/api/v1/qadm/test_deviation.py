"""QADM Phase 5: Deviation/NCR — creation, investigation, disposition, and
the closed-loop CAPA linkage.

Net-new — the legacy module had no deviation/non-conformance concept at all.
Mirrors test_capa.py's regression discipline: every guarded transition has a
companion test proving the guard actually blocks an unauthorized caller.
"""

from __future__ import annotations

from .conftest import auth_only, with_pin


def _create_deviation(client, headers, **overrides):
    payload = {
        "record_type": "deviation",
        "description": "Animal received 2x the prescribed dose.",
        **overrides,
    }
    return client.post("/qadm/deviations", headers=auth_only(headers), json=payload)


def _transition_deviation(client, headers, deviation_id, target, **kw):
    payload = {"target": target, **kw}
    return client.post(
        f"/qadm/deviations/{deviation_id}/transition",
        headers=auth_only(headers),
        json=payload,
    )


def _advance_to_disposition_pending(client, headers, deviation):
    r1 = _transition_deviation(client, headers, deviation["id"], "investigation")
    assert r1.status_code == 200, r1.text

    client.patch(
        f"/qadm/deviations/{deviation['id']}",
        headers=auth_only(headers),
        json={"investigation_summary": "Dosing log shows a transcription error."},
    )
    r2 = _transition_deviation(client, headers, deviation["id"], "disposition_pending")
    assert r2.status_code == 200, r2.text
    return r2.json()


# ── Creation ─────────────────────────────────────────────────────────────


def test_direct_deviation_creation_draws_a_number(
    client, seeded_config, qadm_admin_headers
):
    response = _create_deviation(client, qadm_admin_headers)
    assert response.status_code == 200, response.text
    deviation = response.json()
    assert deviation["deviation_number"].startswith("QDEV-")
    assert deviation["state"] == "draft"
    assert deviation["record_type"] == "deviation"


def test_ncr_draws_from_an_independent_sequence(
    client, seeded_config, qadm_admin_headers
):
    ncr = _create_deviation(
        client,
        qadm_admin_headers,
        record_type="non_conformance",
        description="Incoming reagent lot failed identity check.",
    ).json()
    assert ncr["deviation_number"].startswith("QNCR-")


def test_creation_requires_the_deviation_report_verb(
    client, seeded_config, qadm_auditor_headers, qadm_deviation_reporter_headers
):
    """QA Auditor holds deviation_investigate (can work a deviation through
    the whole workflow) but not deviation_report — raising one must still be
    refused. The standalone 'Deviation Reporter' add-on is independently
    sufficient to raise one (and nothing else)."""
    denied = _create_deviation(client, qadm_auditor_headers)
    assert denied.status_code == 403, denied.text

    allowed = _create_deviation(client, qadm_deviation_reporter_headers)
    assert allowed.status_code == 200, allowed.text


# ── Full lifecycle, disposition gate, and the critical regression ──────────


def test_full_lifecycle_requires_disposition_to_close(
    client, seeded_config, qadm_admin_headers
):
    deviation = _create_deviation(client, qadm_admin_headers).json()
    deviation = _advance_to_disposition_pending(client, qadm_admin_headers, deviation)

    # Cannot close without a disposition outcome recorded first.
    r_premature = _transition_deviation(
        client, qadm_admin_headers, deviation["id"], "closed", reason="Done."
    )
    assert r_premature.status_code == 409, r_premature.text
    assert r_premature.json()["code"] == "transition.precondition_failed"

    client.patch(
        f"/qadm/deviations/{deviation['id']}",
        headers=auth_only(qadm_admin_headers),
        json={
            "disposition_outcome": "closed_no_capa",
            "disposition_reason": "Isolated incident.",
        },
    )

    r_no_sig = _transition_deviation(
        client,
        qadm_admin_headers,
        deviation["id"],
        "closed",
        reason="Investigated and closed.",
    )
    assert r_no_sig.status_code == 422, r_no_sig.text
    assert r_no_sig.json()["code"] == "signature.pin_required"

    r_close = _transition_deviation(
        client,
        qadm_admin_headers,
        deviation["id"],
        "closed",
        reason="Investigated and closed.",
        pin=with_pin(qadm_admin_headers),
    )
    assert r_close.status_code == 200, r_close.text
    assert r_close.json()["state"] == "closed"

    signatures = client.get(
        f"/qadm/deviations/{deviation['id']}/signatures",
        headers=auth_only(qadm_admin_headers),
    ).json()
    assert len(signatures) == 1
    assert signatures[0]["meaning"] == "deviation_disposition"


def test_disposition_close_requires_the_deviation_disposition_verb(
    client, seeded_config, qadm_admin_headers, qadm_auditor_headers
):
    """Regression test: QA Auditor holds deviation_investigate (can run a
    deviation through draft/investigation/disposition_pending) but not
    deviation_disposition — closing must still be refused. QA Auditor cannot
    create one directly (no deviation_report), so it's raised as admin and
    handed to the auditor to investigate."""
    deviation = _create_deviation(client, qadm_admin_headers).json()
    deviation = _advance_to_disposition_pending(client, qadm_auditor_headers, deviation)
    client.patch(
        f"/qadm/deviations/{deviation['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"disposition_outcome": "closed_no_capa"},
    )

    response = _transition_deviation(
        client,
        qadm_auditor_headers,
        deviation["id"],
        "closed",
        reason="Trying to self-close.",
        pin=with_pin(qadm_auditor_headers),
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "transition.forbidden"


def test_cancelling_a_deviation_requires_a_reason(
    client, seeded_config, qadm_admin_headers
):
    deviation = _create_deviation(client, qadm_admin_headers).json()

    r_no_reason = _transition_deviation(
        client, qadm_admin_headers, deviation["id"], "cancelled"
    )
    assert r_no_reason.status_code == 422, r_no_reason.text

    r_cancel = _transition_deviation(
        client,
        qadm_admin_headers,
        deviation["id"],
        "cancelled",
        reason="Raised in error.",
    )
    assert r_cancel.status_code == 200, r_cancel.text
    assert r_cancel.json()["state"] == "cancelled"


# ── Closed-loop linkage: deviation -> CAPA ──────────────────────────────────


def test_convert_deviation_to_capa_links_both_directions(
    client, seeded_config, qadm_admin_headers
):
    deviation = _create_deviation(client, qadm_admin_headers).json()

    response = client.post(
        f"/qadm/deviations/{deviation['id']}/convert-to-capa",
        headers=auth_only(qadm_admin_headers),
    )
    assert response.status_code == 200, response.text
    capa = response.json()
    assert capa["source_type"] == "deviation"
    assert capa["source_id"] == deviation["id"]

    updated = client.get(
        f"/qadm/deviations/{deviation['id']}", headers=auth_only(qadm_admin_headers)
    ).json()
    assert updated["capa_id"] == capa["id"]
    assert updated["disposition_outcome"] == "capa_required"


def test_a_deviation_cannot_be_converted_to_capa_twice(
    client, seeded_config, qadm_admin_headers
):
    deviation = _create_deviation(client, qadm_admin_headers).json()
    client.post(
        f"/qadm/deviations/{deviation['id']}/convert-to-capa",
        headers=auth_only(qadm_admin_headers),
    )
    response = client.post(
        f"/qadm/deviations/{deviation['id']}/convert-to-capa",
        headers=auth_only(qadm_admin_headers),
    )
    assert response.status_code == 409, response.text


def test_a_linked_deviation_can_now_close_with_capa_required_disposition(
    client, seeded_config, qadm_admin_headers
):
    """The precondition proves this fails *without* a real link — once
    spawn_capa_from_deviation has actually run, closing must succeed."""
    deviation = _create_deviation(client, qadm_admin_headers).json()
    client.post(
        f"/qadm/deviations/{deviation['id']}/convert-to-capa",
        headers=auth_only(qadm_admin_headers),
    )

    deviation = _advance_to_disposition_pending(client, qadm_admin_headers, deviation)
    response = _transition_deviation(
        client,
        qadm_admin_headers,
        deviation["id"],
        "closed",
        reason="CAPA initiated and linked.",
        pin=with_pin(qadm_admin_headers),
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "closed"
