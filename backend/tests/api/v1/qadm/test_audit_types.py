"""Audit Type / In-Life Audit Type configurable catalogs.

Phase 1 shipped ``Audit.audit_type`` as a hardcoded Python enum, flagged at
the time as a gap to revisit if the user wanted it tenant-configurable (see
the QADM epic plan). This is the regression coverage for that conversion:
the catalogs are real, tenant-editable rows (not a fixed value set), every
company is auto-seeded with the same defaults the old enum implied, and an
Audit still resolves/validates its type the same way — by a stable `code`,
not by id, so a tenant renaming a catalog entry's display name never breaks
an existing Audit's reference.
"""

from __future__ import annotations

from .conftest import auth_only


def _create_audit_type(client, headers, **overrides):
    payload = {"code": "custom_type", "name": "Custom Type", **overrides}
    response = client.post(
        "/qadm/audit-types", headers=auth_only(headers), json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_in_life_audit_type(client, headers, **overrides):
    payload = {"code": "custom_sub_type", "name": "Custom Sub-Type", **overrides}
    response = client.post(
        "/qadm/in-life-audit-types", headers=auth_only(headers), json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_audit(client, headers, **overrides):
    payload = {"audit_type": "protocol", **overrides}
    return client.post("/qadm/audits", headers=auth_only(headers), json=payload)


# ── Seeding ──────────────────────────────────────────────────────────────


def test_every_company_is_seeded_with_the_legacy_default_types(
    client, seeded_config, qadm_auditor_headers
):
    response = client.get("/qadm/audit-types", headers=auth_only(qadm_auditor_headers))
    assert response.status_code == 200, response.text
    codes = {t["code"] for t in response.json()}
    assert codes == {"protocol", "draft_report", "final_report", "in_life"}

    in_life = next(t for t in response.json() if t["code"] == "in_life")
    assert in_life["is_in_life"] is True

    response = client.get(
        "/qadm/in-life-audit-types", headers=auth_only(qadm_auditor_headers)
    )
    assert response.status_code == 200, response.text
    sub_codes = {t["code"] for t in response.json()}
    assert sub_codes == {
        "facility_inspection",
        "procedure_review",
        "data_integrity_check",
        "training_verification",
    }


# ── CRUD / permissions ───────────────────────────────────────────────────


def test_audit_type_crud_requires_configure(
    client, seeded_config, qadm_lead_headers, qadm_auditor_headers
):
    created = _create_audit_type(client, qadm_lead_headers)
    assert created["is_active"] is True
    assert created["is_in_life"] is False

    response = client.patch(
        f"/qadm/audit-types/{created['id']}",
        headers=auth_only(qadm_lead_headers),
        json={"name": "Renamed Type", "sequence": 5},
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Renamed Type"
    assert response.json()["sequence"] == 5
    # Renaming never touches the stable code an Audit resolves against.
    assert response.json()["code"] == "custom_type"

    # A bare QA Auditor holds no `configure` verb.
    response = client.post(
        "/qadm/audit-types",
        headers=auth_only(qadm_auditor_headers),
        json={"code": "should_fail", "name": "Should Fail"},
    )
    assert response.status_code == 403, response.text


def test_in_life_audit_type_crud_requires_configure(
    client, seeded_config, qadm_lead_headers, qadm_auditor_headers
):
    created = _create_in_life_audit_type(client, qadm_lead_headers)
    assert created["is_active"] is True

    response = client.patch(
        f"/qadm/in-life-audit-types/{created['id']}",
        headers=auth_only(qadm_lead_headers),
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False

    response = client.post(
        "/qadm/in-life-audit-types",
        headers=auth_only(qadm_auditor_headers),
        json={"code": "should_fail", "name": "Should Fail"},
    )
    assert response.status_code == 403, response.text


def test_duplicate_audit_type_code_is_rejected(
    client, seeded_config, qadm_lead_headers
):
    response = client.post(
        "/qadm/audit-types",
        headers=auth_only(qadm_lead_headers),
        json={"code": "protocol", "name": "Duplicate Protocol"},
    )
    assert response.status_code == 409, response.text


# ── Audit creation resolves the catalog by code ─────────────────────────


def test_creating_an_audit_with_an_unknown_type_code_is_rejected(
    client, seeded_config, qadm_auditor_headers
):
    response = _create_audit(client, qadm_auditor_headers, audit_type="not_a_real_code")
    assert response.status_code == 422, response.text


def test_an_in_life_audit_can_carry_an_in_life_audit_type(
    client, seeded_config, qadm_auditor_headers
):
    response = _create_audit(
        client,
        qadm_auditor_headers,
        audit_type="in_life",
        in_life_audit_type="facility_inspection",
    )
    assert response.status_code == 200, response.text
    audit = response.json()
    assert audit["audit_type"] == "in_life"
    assert audit["in_life_audit_type"] == "facility_inspection"


def test_creating_an_audit_with_an_unknown_in_life_type_code_is_rejected(
    client, seeded_config, qadm_auditor_headers
):
    response = _create_audit(
        client,
        qadm_auditor_headers,
        audit_type="in_life",
        in_life_audit_type="not_a_real_code",
    )
    assert response.status_code == 422, response.text


def test_a_newly_created_audit_type_is_immediately_usable_on_an_audit(
    client, seeded_config, qadm_lead_headers, qadm_auditor_headers
):
    _create_audit_type(
        client, qadm_lead_headers, code="internal_review", name="Internal Review"
    )
    response = _create_audit(client, qadm_auditor_headers, audit_type="internal_review")
    assert response.status_code == 200, response.text
    assert response.json()["audit_type"] == "internal_review"
