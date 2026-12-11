"""Consultant Management org chart layout settings — the same manual / rules
switch as HR's, on its own chart (core/org_chart_layout.py)."""

import uuid

import pytest

from tests.helpers.users import bearer_for_email

from .conftest import _make_consultant_role_user

RULES = {
    "layout_mode": "rules",
    "rules": {"default_direction": "column", "teams": {"e-1": {"collapsed": True}}},
}


@pytest.fixture
def own_company(db):
    """A tenant of this test's own: the chart settings are one row per company,
    and the shared tenant's row belongs to the saved-layout tests."""
    from api.v1.company.models import Company
    from api.v1.consultant_management.models import ConsultantOrgChartData

    company = Company(id=uuid.uuid4(), company_name=f"Org Chart {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    yield company
    db.query(ConsultantOrgChartData).filter(
        ConsultantOrgChartData.company_id == company.id
    ).delete()
    db.commit()


@pytest.fixture
def own_admin_headers(client, db, own_company):
    creds = _make_consultant_role_user(client, db, own_company, "admin")
    return bearer_for_email(creds["email"])


def test_defaults_to_manual(client, own_admin_headers):
    resp = client.get(
        "/consultant_management/org-chart/settings", headers=own_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["layout_mode"] == "manual"


def test_switch_to_rules_and_back(client, own_admin_headers):
    put = client.put(
        "/consultant_management/org-chart/settings",
        json=RULES,
        headers=own_admin_headers,
    )
    assert put.status_code == 200, put.text
    assert put.json()["rules"]["teams"] == {
        "e-1": {"direction": None, "collapsed": True}
    }

    chart = client.get(
        "/consultant_management/org-chart?variant=with_images",
        headers=own_admin_headers,
    )
    assert chart.status_code == 200, chart.text
    assert chart.json()["layout_mode"] == "rules"

    client.put(
        "/consultant_management/org-chart/settings",
        json={**RULES, "layout_mode": "manual"},
        headers=own_admin_headers,
    )
    chart = client.get(
        "/consultant_management/org-chart?variant=standard",
        headers=own_admin_headers,
    )
    assert chart.json()["layout_mode"] == "manual"


def test_viewer_cannot_change_the_layout_mode(client, consultant_viewer_headers):
    resp = client.put(
        "/consultant_management/org-chart/settings",
        json=RULES,
        headers=consultant_viewer_headers,
    )
    assert resp.status_code == 403, resp.text
