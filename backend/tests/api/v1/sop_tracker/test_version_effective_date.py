"""Admin override of an approved version's effective date.

Exists so a SOP Administrator can test/force the 14-day grace period
(approve_version sets date_effective = now + 14 days) without waiting on a
clock, and to correct a mis-set date. Gated behind the `delete` verb — the
same "most privileged" tier reset_document_revision_count uses — not by
document/version ownership.
"""

import uuid
from datetime import UTC, datetime, timedelta

from .conftest import notified_users


def _new_type_payload(prefix: str = "EF") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Effective Date Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


def _create_type(client, headers) -> dict:
    resp = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_doc(client, headers, type_id: str) -> dict:
    resp = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Effective Date Doc {uuid.uuid4().hex[:6]}", "type_id": type_id},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1: do the thing.",
        "definitions": "Acronym definitions go here.",
        "safety": "PPE required.",
        "equipment_and_materials": "Pipette, gloves.",
        "references": "ISO 9001.",
        "attachments_appendices": "See Appendix A.",
        "reason_for_change": "Initial draft.",
    }


def _set_user_pin(client, headers, pin: str = "1234"):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _create_draft(client, headers, document_id: str) -> dict:
    resp = client.post(
        f"/sop_tracker/documents/{document_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_approved(client, admin_headers, super_headers, type_id: str) -> dict:
    doc = _create_doc(client, admin_headers, type_id)
    version = _create_draft(client, admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json={"signature_image": "data:image/png;base64,AAAA", "pin": "1234"},
        headers=admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text
    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json={"signature_image": "data:image/png;base64,BBBB", "pin": "1234"},
        headers=super_headers,
    )
    assert approve.status_code == 200, approve.text
    return approve.json()


def test_sop_admin_can_move_effective_date_into_the_past(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    new_date = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": new_date},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["date_effective"].startswith(new_date[:10])
    # Backdated into the past — takes effect immediately, no need to wait for
    # the nightly reconciliation task.
    assert body["is_effective"] is True


def test_sop_admin_can_move_effective_date_into_the_future(
    client, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    new_date = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": new_date},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_effective"] is False


def test_set_effective_date_by_document_user_403(
    client, sop_admin_headers, sop_super_user_headers, sop_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": datetime.now(UTC).isoformat()},
        headers=sop_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_set_effective_date_on_draft_version_409(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    draft = _create_draft(client, sop_admin_headers, doc["id"])

    resp = client.post(
        f"/sop_tracker/versions/{draft['id']}/effective-date",
        json={"date_effective": datetime.now(UTC).isoformat()},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "effective date" in resp.json()["message"]


def test_set_effective_date_unknown_version_404(client, sop_admin_headers):
    resp = client.post(
        f"/sop_tracker/versions/{uuid.uuid4()}/effective-date",
        json={"date_effective": datetime.now(UTC).isoformat()},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 404, resp.text


def test_set_effective_date_is_recorded_on_the_audit_trail(
    client, db, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    # Acting as someone other than the version owner (sop_admin_headers), so
    # the fan-out isn't filtered out as a self-mention.
    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": (datetime.now(UTC) + timedelta(days=5)).isoformat()},
        headers=sop_super_user_headers,
    )
    assert resp.status_code == 200, resp.text

    recipients = notified_users(
        db,
        res_model="sop_versions",
        res_id=uuid.UUID(approved["id"]),
        body_contains="effective date changed",
    )
    assert recipients, "expected the version owner to be notified of the change"


def _company_zone_of(db, version_id: str):
    from api.v1.sop_tracker.models import SopVersion
    from core.validators import company_zone

    company_id = db.get(SopVersion, uuid.UUID(version_id)).company_id
    return company_zone(db, company_id)


def test_picked_day_takes_effect_at_company_midnight(
    client, db, sop_admin_headers, sop_super_user_headers
):
    """Validation TS3-15: picking 11/06 showed Nov 5. A bare date is that
    day in the company's time zone, not UTC midnight (the evening before in
    Kansas)."""
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": "2099-11-06"},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    local = datetime.fromisoformat(body["date_effective"]).astimezone(
        _company_zone_of(db, approved["id"])
    )
    assert (local.date().isoformat(), local.hour, local.minute) == ("2099-11-06", 0, 0)
    assert body["is_effective"] is False


def test_picking_today_makes_the_version_effective(
    client, db, sop_admin_headers, sop_super_user_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_super_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    approved = _create_approved(
        client, sop_admin_headers, sop_super_user_headers, type_row["id"]
    )
    zone = _company_zone_of(db, approved["id"])
    today = datetime.now(zone).date()

    resp = client.post(
        f"/sop_tracker/versions/{approved['id']}/effective-date",
        json={"date_effective": today.isoformat()},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    local_day = datetime.fromisoformat(body["date_effective"]).astimezone(zone).date()
    assert local_day == today
    assert body["is_effective"] is True
