"""Phase 7 hardening: ``qadm_signature``'s hash chain actually detects
tampering, not just that signing succeeds. Every other qadm test file
proves a signature gets created; this one proves it is tamper-evident,
which is the entire point of chaining hashes rather than just storing a
flag that "this was approved".
"""

from __future__ import annotations

from api.v1.qadm.models import QadmSignature
from api.v1.qadm.services import esignature as qadm_esignature

from .conftest import auth_only, user_id, with_pin


def _create_and_close_capa(client, headers):
    capa = client.post(
        "/qadm/capas",
        headers=auth_only(headers),
        json={
            "source_type": "management_review",
            "problem_description": "Recurring data entry errors.",
        },
    ).json()

    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(headers),
        json={"target": "investigation"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={"root_cause_method": "five_whys", "root_cause_summary": "Training gap."},
    )
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(headers),
        json={"target": "action_planning"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={
            "corrective_action_plan": "Retrain staff.",
            "owner_id": user_id(headers),
            "due_date": "2026-12-31",
        },
    )
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(headers),
        json={"target": "implementation"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={
            "implementation_notes": "Done.",
            "implemented_at": "2026-01-15T00:00:00Z",
            "effectiveness_check_due_date": "2027-02-01",
        },
    )
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(headers),
        json={"target": "pending_effectiveness_check"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(headers),
        json={"effectiveness_check_outcome": "effective"},
    )
    r_close = client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(headers),
        json={
            "target": "closed",
            "reason": "Verified effective.",
            "pin": with_pin(headers),
        },
    )
    assert r_close.status_code == 200, r_close.text
    return capa["id"]


def test_verify_chain_passes_on_an_untampered_signature(
    client, db, seeded_config, qadm_lead_headers
):
    capa_id = _create_and_close_capa(client, qadm_lead_headers)

    ok, broken_at = qadm_esignature.verify_chain(
        db, company_id=seeded_config.id, entity_type="qadm_capa", entity_id=capa_id
    )
    assert ok is True
    assert broken_at is None


def test_verify_chain_detects_a_tampered_signature(
    client, db, seeded_config, qadm_lead_headers
):
    """The entire reason this is a hash chain and not a boolean 'approved'
    flag: altering the signed content after the fact must be detectable."""
    capa_id = _create_and_close_capa(client, qadm_lead_headers)

    signature = (
        db.query(QadmSignature)
        .filter(
            QadmSignature.entity_type == "qadm_capa", QadmSignature.entity_id == capa_id
        )
        .one()
    )
    # Simulate exactly what the hash chain exists to catch: someone editing
    # the row directly in the database after it was signed.
    signature.content_hash = "0" * 64
    db.commit()

    ok, broken_at = qadm_esignature.verify_chain(
        db, company_id=seeded_config.id, entity_type="qadm_capa", entity_id=capa_id
    )
    assert ok is False
    assert broken_at == str(signature.id)


def test_signature_records_pin_reauthentication(
    client, db, seeded_config, qadm_lead_headers
):
    """Signing re-authenticates with the signer's PIN, and says so."""
    capa_id = _create_and_close_capa(client, qadm_lead_headers)
    signature = (
        db.query(QadmSignature)
        .filter(
            QadmSignature.entity_type == "qadm_capa", QadmSignature.entity_id == capa_id
        )
        .one()
    )
    assert signature.reauth_method == "pin"
