"""Sprint 7 hardening (ERP-623): ``services/esignature.verify_chain``'s hash
chain actually detects tampering and broken ordering, not just that signing
succeeds. Mirrors ``qadm/test_signature_integrity.py``'s pattern, walking one
full Deviation chain (review -> author-sign -> final-sign) and one full Capa
chain (verification -> closure) through the real HTTP endpoints, then
exercising ``verify_chain`` directly against the resulting rows.
"""

from __future__ import annotations

from api.v1.deviation_tracker.models import DeviationTrackerSignature
from api.v1.deviation_tracker.services import esignature as dvt_esignature

from .conftest import auth_only, user_id, with_pin

#: A tiny but genuinely valid 1x1 PNG, base64-encoded as a data URL — same
#: shape `components/hr/SignaturePad.tsx` emits. Nothing server-side
#: validates it's a real image beyond non-empty truthiness, but using a real
#: one keeps this honest.
_SAMPLE_SIGNATURE_IMAGE = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0l"
    "EQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _create_deviation(client, reporter_headers, *, reported_by_id):
    resp = client.post(
        "/deviation_tracker/deviations",
        headers=auth_only(reporter_headers),
        json={
            "record_type": "deviation",
            "description": "Temperature excursion in storage freezer.",
            "date_of_occurrence": "2026-01-01",
            "reported_by_id": reported_by_id,
            "severity": "none",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def _walk_deviation_to_completed(
    client, deviation_id, *, investigator_headers, qa_reviewer_headers
):
    """draft -> in_progress -> reviewed -> author_signed -> completed.

    The investigator is the deviation's ``reported_by_id`` (set at creation),
    so it is also the identity that performs the author-sign step — the
    identity guard requires the caller to literally be ``reported_by_id``.
    """
    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(investigator_headers),
        json={"target": "in_progress"},
    )
    assert r.status_code == 200, r.text

    r = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(investigator_headers),
        json={"investigation_summary": "Root cause: door seal failure."},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(qa_reviewer_headers),
        json={
            "target": "reviewed",
            "pin": with_pin(qa_reviewer_headers),
            "signature_image": _SAMPLE_SIGNATURE_IMAGE,
        },
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(investigator_headers),
        json={
            "target": "author_signed",
            "pin": with_pin(investigator_headers),
            "signature_image": _SAMPLE_SIGNATURE_IMAGE,
        },
    )
    assert r.status_code == 200, r.text

    r = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(qa_reviewer_headers),
        json={"disposition_outcome": "closed_no_capa"},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(qa_reviewer_headers),
        json={
            "target": "completed",
            "reason": "Disposition approved, no CAPA required.",
            "pin": with_pin(qa_reviewer_headers),
            "signature_image": _SAMPLE_SIGNATURE_IMAGE,
        },
    )
    assert r.status_code == 200, r.text


def _create_and_complete_deviation(
    client, *, investigator_headers, qa_reviewer_headers
):
    deviation_id = _create_deviation(
        client, investigator_headers, reported_by_id=user_id(investigator_headers)
    )
    _walk_deviation_to_completed(
        client,
        deviation_id,
        investigator_headers=investigator_headers,
        qa_reviewer_headers=qa_reviewer_headers,
    )
    return deviation_id


def _create_and_close_capa(
    client, *, investigator_headers, qa_reviewer_headers, admin_headers
):
    deviation_id = _create_deviation(
        client, investigator_headers, reported_by_id=user_id(investigator_headers)
    )

    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/convert-to-capa",
        headers=auth_only(qa_reviewer_headers),
    )
    assert r.status_code == 200, r.text
    capa_id = r.json()["id"]

    # Approved by someone other than the user who raised it, re-entering
    # their PIN (DEV-BUG-03).
    r = client.post(
        f"/deviation_tracker/capas/{capa_id}/transition",
        headers=auth_only(admin_headers),
        json={"target": "approved", "pin": with_pin(admin_headers)},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/capas/{capa_id}/transition",
        headers=auth_only(qa_reviewer_headers),
        json={"target": "in_progress"},
    )
    assert r.status_code == 200, r.text

    r = client.patch(
        f"/deviation_tracker/capas/{capa_id}",
        headers=auth_only(qa_reviewer_headers),
        json={"corrective_action": "Replace freezer door seal."},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/capas/{capa_id}/transition",
        headers=auth_only(qa_reviewer_headers),
        json={"target": "completed"},
    )
    assert r.status_code == 200, r.text

    r = client.patch(
        f"/deviation_tracker/capas/{capa_id}",
        headers=auth_only(qa_reviewer_headers),
        json={"effectiveness_comments": "Verified no further excursions in 30 days."},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/capas/{capa_id}/transition",
        headers=auth_only(qa_reviewer_headers),
        json={
            "target": "verified",
            "pin": with_pin(qa_reviewer_headers),
            "signature_image": _SAMPLE_SIGNATURE_IMAGE,
        },
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/capas/{capa_id}/transition",
        headers=auth_only(admin_headers),
        json={
            "target": "closed",
            "reason": "Effectiveness verified.",
            "pin": with_pin(admin_headers),
            "signature_image": _SAMPLE_SIGNATURE_IMAGE,
        },
    )
    assert r.status_code == 200, r.text

    return capa_id


# ── (i) Untampered chains verify clean ──────────────────────────────────


def test_verify_chain_passes_on_an_untampered_deviation_chain(
    client, db, seeded_config, dvt_investigator_headers, dvt_qa_reviewer_headers
):
    deviation_id = _create_and_complete_deviation(
        client,
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
    )

    ok, broken_at = dvt_esignature.verify_chain(
        db,
        company_id=seeded_config.id,
        entity_type="dvt_deviation",
        entity_id=deviation_id,
    )
    assert ok is True
    assert broken_at is None


def test_verify_chain_passes_on_an_untampered_capa_chain(
    client,
    db,
    seeded_config,
    dvt_investigator_headers,
    dvt_qa_reviewer_headers,
    dvt_admin_headers,
):
    capa_id = _create_and_close_capa(
        client,
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
        admin_headers=dvt_admin_headers,
    )

    ok, broken_at = dvt_esignature.verify_chain(
        db, company_id=seeded_config.id, entity_type="dvt_capa", entity_id=capa_id
    )
    assert ok is True
    assert broken_at is None


# ── (ii) A tampered row is detected ─────────────────────────────────────


def test_verify_chain_detects_a_tampered_signature(
    client, db, seeded_config, dvt_investigator_headers, dvt_qa_reviewer_headers
):
    """The entire reason this is a hash chain and not a boolean 'approved'
    flag: altering the signed content after the fact must be detectable."""
    deviation_id = _create_and_complete_deviation(
        client,
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
    )

    signature = (
        db.query(DeviationTrackerSignature)
        .filter(
            DeviationTrackerSignature.entity_type == "dvt_deviation",
            DeviationTrackerSignature.entity_id == deviation_id,
        )
        .order_by(DeviationTrackerSignature.signed_at.asc())
        .first()
    )
    # Simulate exactly what the hash chain exists to catch: someone editing
    # the row directly in the database after it was signed.
    signature.content_hash = "0" * 64
    db.commit()

    ok, broken_at = dvt_esignature.verify_chain(
        db,
        company_id=seeded_config.id,
        entity_type="dvt_deviation",
        entity_id=deviation_id,
    )
    assert ok is False
    assert broken_at == str(signature.id)


# ── (iii) An out-of-order chain is detected at the first broken link ───


def test_verify_chain_detects_an_out_of_order_chain(
    client, db, seeded_config, dvt_investigator_headers, dvt_qa_reviewer_headers
):
    """Swap the ``signed_at`` timestamps of the first two signatures in an
    otherwise-untampered chain (their ``hash``/``prev_hash`` columns stay
    exactly as they were originally signed). ``verify_chain`` walks rows
    ordered by ``signed_at`` ascending, so this makes it process the second
    signature first — whose stored ``prev_hash`` points at the first
    signature's hash, not ``None`` as the (now-reordered) walk expects. The
    break must be reported at that signature, the first one actually
    processed in the corrupted order, not at the end of the chain.
    """
    deviation_id = _create_and_complete_deviation(
        client,
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
    )

    signatures = (
        db.query(DeviationTrackerSignature)
        .filter(
            DeviationTrackerSignature.entity_type == "dvt_deviation",
            DeviationTrackerSignature.entity_id == deviation_id,
        )
        .order_by(DeviationTrackerSignature.signed_at.asc())
        .all()
    )
    assert len(signatures) == 3, (
        "expected 3 signed steps (review, author-sign, final-sign); got "
        f"{len(signatures)}"
    )
    first, second, _third = signatures

    first.signed_at, second.signed_at = second.signed_at, first.signed_at
    db.commit()

    ok, broken_at = dvt_esignature.verify_chain(
        db,
        company_id=seeded_config.id,
        entity_type="dvt_deviation",
        entity_id=deviation_id,
    )
    assert ok is False
    # `second` now sorts first (earlier signed_at) but still carries the
    # prev_hash it was actually signed with (pointing at `first`'s hash) —
    # the walk expects `None` at the head of the chain, so the break is
    # detected right there, at `second`'s id.
    assert broken_at == str(second.id)


# ── (iv) Signature image: round-trips, but sits outside the hash chain ──


def test_signature_image_round_trips_and_is_outside_the_hash_chain(
    client, db, seeded_config, dvt_investigator_headers, dvt_qa_reviewer_headers
):
    """The drawn/typed signature image captured alongside PIN re-auth
    (ERP-606 follow-up) must come back via GET .../signatures exactly as
    sent, and must NOT be part of what verify_chain checks — editing it
    directly in the database must not break an otherwise-untampered chain."""
    deviation_id = _create_and_complete_deviation(
        client,
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
    )

    resp = client.get(
        f"/deviation_tracker/deviations/{deviation_id}/signatures",
        headers=auth_only(dvt_investigator_headers),
    )
    assert resp.status_code == 200, resp.text
    signatures = resp.json()
    assert len(signatures) == 3
    assert all(
        s["signature_image_base64"] == _SAMPLE_SIGNATURE_IMAGE for s in signatures
    )

    # Directly altering the stored image must not break verify_chain — it's
    # supplementary evidence, not part of the cryptographic attestation.
    row = (
        db.query(DeviationTrackerSignature)
        .filter(
            DeviationTrackerSignature.entity_type == "dvt_deviation",
            DeviationTrackerSignature.entity_id == deviation_id,
        )
        .first()
    )
    row.signature_image_base64 = "data:image/png;base64,tampered"
    db.commit()

    ok, broken_at = dvt_esignature.verify_chain(
        db,
        company_id=seeded_config.id,
        entity_type="dvt_deviation",
        entity_id=deviation_id,
    )
    assert ok is True
    assert broken_at is None


def test_signature_image_is_required_on_a_signed_transition(
    client, seeded_config, dvt_investigator_headers, dvt_qa_reviewer_headers
):
    """The direct regression test for the new enforcement point: a signed
    transition without a PIN already 422s (``signature.pin_required``);
    now one without an image must 422 the same way (``signature.image_required``),
    even with a valid PIN."""
    deviation_id = _create_deviation(
        client,
        dvt_investigator_headers,
        reported_by_id=user_id(dvt_investigator_headers),
    )
    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(dvt_investigator_headers),
        json={"target": "in_progress"},
    )
    assert r.status_code == 200, r.text

    r = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(dvt_investigator_headers),
        json={"investigation_summary": "Root cause: door seal failure."},
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/transition",
        headers=auth_only(dvt_qa_reviewer_headers),
        json={
            "target": "reviewed",
            "pin": with_pin(dvt_qa_reviewer_headers),
            # no signature_image
        },
    )
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "signature.image_required"
