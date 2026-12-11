"""Phase 6: the server-aggregated Quality Dashboard — one GET, every KPI
pre-resolved with a count and a short linkable list, mirroring facility's
`get_today_activity_dashboard` precedent.

Asserts count deltas rather than list membership: `seeded_company` is reused
across the whole test session (by name, not recreated), so other test files
sharing it may have already pushed a KPI's "due soon" list past its 5-item
cap — a delta survives that; asserting "my new row is in the capped list"
would not.
"""

from __future__ import annotations

from .conftest import auth_only, user_id


def _dashboard(client, headers):
    return client.get("/qadm/dashboard", headers=auth_only(headers)).json()


def test_dashboard_reflects_an_overdue_audit(client, seeded_config, qadm_lead_headers):
    before = _dashboard(client, qadm_lead_headers)["audits_overdue"]["count"]

    client.post(
        "/qadm/audits",
        headers=auth_only(qadm_lead_headers),
        json={"audit_type": "protocol", "scheduled_date": "2020-01-01"},
    )

    after = _dashboard(client, qadm_lead_headers)["audits_overdue"]["count"]
    assert after == before + 1


def test_dashboard_reflects_a_capa_with_an_overdue_effectiveness_check(
    client, seeded_config, qadm_lead_headers
):
    before = _dashboard(client, qadm_lead_headers)
    before_open = before["open_capas"]["count"]
    before_overdue_eff = before["capas_overdue_effectiveness"]["count"]

    capa = client.post(
        "/qadm/capas",
        headers=auth_only(qadm_lead_headers),
        json={"source_type": "management_review", "problem_description": "x"},
    ).json()
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "investigation"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_lead_headers),
        json={"root_cause_method": "five_whys", "root_cause_summary": "x"},
    )
    client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "action_planning"},
    )
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_lead_headers),
        json={
            "corrective_action_plan": "x",
            "owner_id": user_id(qadm_lead_headers),
            "due_date": "2026-12-31",
        },
    )
    r_impl = client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "implementation"},
    )
    assert r_impl.status_code == 200, r_impl.text
    client.patch(
        f"/qadm/capas/{capa['id']}",
        headers=auth_only(qadm_lead_headers),
        json={
            "implementation_notes": "x",
            "implemented_at": "2020-01-01T00:00:00Z",
            "effectiveness_check_due_date": "2020-02-01",
        },
    )
    r_pending = client.post(
        f"/qadm/capas/{capa['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "pending_effectiveness_check"},
    )
    assert r_pending.status_code == 200, r_pending.text

    after = _dashboard(client, qadm_lead_headers)
    assert after["capas_overdue_effectiveness"]["count"] == before_overdue_eff + 1
    assert after["open_capas"]["count"] == before_open + 1
