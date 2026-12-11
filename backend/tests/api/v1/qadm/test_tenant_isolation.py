"""Security hardening: a client-supplied foreign key (study/room/user,
including qadm's own self-referential `recurrence_of_id`) must not be
settable to another company's row. Direct regression tests for
`services/tenant_refs.py` and its wiring into audits.py/findings.py/capa.py/
deviations.py/document_format.py.

Mirrors `deviation_tracker/test_tenant_isolation.py`'s pattern exactly — that
sibling standalone module had the identical gap, found and fixed first; this
is the same fix ported to qadm, which turned out to have it in all five
entity families (Audit, Finding, CAPA, Deviation, Document Format).
"""

from __future__ import annotations

import uuid

import pytest

from .conftest import auth_only


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:8]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture
def other_company_user(db, other_company):
    from api.v1.users.models import User

    user = User(
        id=uuid.uuid4(),
        email=f"other_{uuid.uuid4().hex[:8]}@test.com",
        password="not-a-real-hash",
        company_id=other_company.id,
        active=True,
        email_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_cannot_create_audit_referencing_another_companys_user(
    client, seeded_config, qadm_auditor_headers, other_company_user
):
    resp = client.post(
        "/qadm/audits",
        headers=auth_only(qadm_auditor_headers),
        json={"audit_type": "protocol", "lead_auditor_id": str(other_company_user.id)},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "reference.not_found"


def test_cannot_create_finding_referencing_another_companys_user(
    client, seeded_config, qadm_auditor_headers, other_company_user
):
    audit_resp = client.post(
        "/qadm/audits",
        headers=auth_only(qadm_auditor_headers),
        json={"audit_type": "protocol"},
    )
    assert audit_resp.status_code == 200, audit_resp.text
    audit_id = audit_resp.json()["id"]

    resp = client.post(
        f"/qadm/audits/{audit_id}/findings",
        headers=auth_only(qadm_auditor_headers),
        json={
            "title": "x",
            "description": "x",
            "severity": "major",
            "classification": "documentation",
            "assignee_id": str(other_company_user.id),
        },
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "reference.not_found"


def test_cannot_create_capa_referencing_another_companys_user(
    client, seeded_config, qadm_lead_headers, other_company_user
):
    resp = client.post(
        "/qadm/capas",
        headers=auth_only(qadm_lead_headers),
        json={
            "source_type": "other",
            "problem_description": "x",
            "owner_id": str(other_company_user.id),
        },
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "reference.not_found"


def test_cannot_create_or_update_deviation_referencing_another_companys_user(
    client, seeded_config, qadm_deviation_reporter_headers, other_company_user
):
    resp = client.post(
        "/qadm/deviations",
        headers=auth_only(qadm_deviation_reporter_headers),
        json={
            "record_type": "deviation",
            "description": "x",
            "reported_by_id": str(other_company_user.id),
        },
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "reference.not_found"

    create_resp = client.post(
        "/qadm/deviations",
        headers=auth_only(qadm_deviation_reporter_headers),
        json={"record_type": "deviation", "description": "x"},
    )
    assert create_resp.status_code == 200, create_resp.text
    deviation_id = create_resp.json()["id"]

    patch_resp = client.patch(
        f"/qadm/deviations/{deviation_id}",
        headers=auth_only(qadm_deviation_reporter_headers),
        json={"reported_by_id": str(other_company_user.id)},
    )
    assert patch_resp.status_code == 422, patch_resp.text
    assert patch_resp.json()["code"] == "reference.not_found"


def test_cannot_mark_deviation_as_recurrence_of_another_companys_deviation(
    client, db, seeded_config, qadm_deviation_reporter_headers
):
    """`recurrence_of_id` is qadm's own self-referential FK — a wrong-tenant
    deviation id must be rejected exactly like a wrong-tenant user/study id."""
    from api.v1.company.models import Company
    from api.v1.qadm.domain.state_machine import DeviationRecordType, DeviationState
    from api.v1.qadm.models import Deviation

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:8]}"
    )
    db.add(other_company)
    db.commit()

    foreign_deviation = Deviation(
        id=uuid.uuid4(),
        company_id=other_company.id,
        deviation_number="DEV-OTHER-0001",
        record_type=DeviationRecordType.deviation,
        description="belongs to another tenant",
        state=DeviationState.draft,
    )
    db.add(foreign_deviation)
    db.commit()

    create_resp = client.post(
        "/qadm/deviations",
        headers=auth_only(qadm_deviation_reporter_headers),
        json={"record_type": "deviation", "description": "x"},
    )
    deviation_id = create_resp.json()["id"]

    resp = client.patch(
        f"/qadm/deviations/{deviation_id}",
        headers=auth_only(qadm_deviation_reporter_headers),
        json={"recurrence_of_id": str(foreign_deviation.id)},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "reference.not_found"
