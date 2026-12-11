"""Phase 6: the 4 PDF reports actually render — lint/pytest-without-calling-
the-route would never catch a WeasyPrint/Jinja2 template error (undefined
variable, bad filter usage, etc.), so each of these calls the real route and
checks for a non-trivial PDF byte stream back."""

from __future__ import annotations

from .conftest import auth_only, user_id


def _assert_is_pdf(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content[:4] == b"%PDF"
    assert len(response.content) > 500


def test_audit_report_pdf_renders(client, seeded_config, qadm_lead_headers):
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
    client.post(
        f"/qadm/audits/{audit['id']}/findings",
        headers=auth_only(qadm_lead_headers),
        json={
            "title": "Deviation from SOP",
            "description": "Step 4 was skipped.",
            "severity": "major",
            "classification": "procedural",
        },
    )

    response = client.get(
        f"/qadm/audits/{audit['id']}/pdf", headers=auth_only(qadm_lead_headers)
    )
    _assert_is_pdf(response)


def test_capa_report_pdf_renders(client, seeded_config, qadm_lead_headers):
    capa = client.post(
        "/qadm/capas",
        headers=auth_only(qadm_lead_headers),
        json={
            "source_type": "management_review",
            "problem_description": "Recurring errors.",
        },
    ).json()
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "investigation"},
    )

    response = client.get(
        f"/qadm/capas/{capa['id']}/pdf", headers=auth_only(qadm_lead_headers)
    )
    _assert_is_pdf(response)


def test_deviation_report_pdf_renders(client, seeded_config, qadm_admin_headers):
    deviation = client.post(
        "/qadm/deviations",
        headers=auth_only(qadm_admin_headers),
        json={
            "record_type": "deviation",
            "description": "Animal received 2x the dose.",
        },
    ).json()
    client.post(
        f"/qadm/deviations/{deviation['id']}/transition",
        headers=auth_only(qadm_admin_headers),
        json={"target": "investigation"},
    )

    response = client.get(
        f"/qadm/deviations/{deviation['id']}/pdf", headers=auth_only(qadm_admin_headers)
    )
    _assert_is_pdf(response)


def test_document_format_checklist_pdf_renders(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft = client.post(
        "/qadm/document-format-types",
        headers=auth_only(qadm_lead_headers),
        json={"name": "PDF Report Test Format", "standard_time_frame_days": 14},
    ).json()
    client.post(
        f"/qadm/document-format-types/{ft['id']}/tasks",
        headers=auth_only(qadm_lead_headers),
        json={"name": "Draft compiled", "sequence": 1, "is_required": True},
    )
    production = client.post(
        "/qadm/document-formats",
        headers=auth_only(qadm_report_dm_headers),
        json={"format_type_id": ft["id"]},
    ).json()

    response = client.get(
        f"/qadm/document-formats/{production['id']}/pdf",
        headers=auth_only(qadm_lead_headers),
    )
    _assert_is_pdf(response)
