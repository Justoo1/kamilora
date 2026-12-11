"""CRM reports (stage R): the same rows on screen, as CSV, as Excel, as PDF,
scoped the way the pipeline is.

The traps a report can fall into: counting a colleague's deals for a
salesperson, reading won/lost from a stage instead of the state, and files
that disagree with the screen. Each is pinned here.
"""

import csv
import io
import uuid
from datetime import date

from openpyxl import load_workbook

CRM = "/crm"
REPORTS = f"{CRM}/reports"


def _new(client, headers, **overrides):
    payload = {"name": f"Opp {uuid.uuid4().hex[:6]}", "expected_revenue": "1000.00"}
    payload.update(overrides)
    r = client.post(f"{CRM}/opportunities", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _report(client, headers, key, **params):
    r = client.get(f"{REPORTS}/{key}", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _sheet(data, name):
    return next(s for s in data["sheets"] if s["name"] == name)


def _column(sheet, header):
    i = sheet["headers"].index(header)
    return [row[i] for row in sheet["rows"]]


def test_catalogue_lists_every_report_in_order(client, crm_user):
    r = client.get(REPORTS, headers=crm_user["headers"])
    assert r.status_code == 200, r.text
    keys = [x["key"] for x in r.json()]
    assert keys == [
        "pipeline-by-stage",
        "forecast",
        "pipeline-by-salesperson",
        "won-lost-by-month",
        "lost-reasons",
        "targets",
        "activities",
        "opportunities",
    ]
    by_key = {x["key"]: x for x in r.json()}
    assert by_key["pipeline-by-stage"]["filters"] == {
        "dates": False,
        "salesperson": True,
        "team": True,
    }
    assert by_key["won-lost-by-month"]["filters"]["dates"] is True
    assert all(x["allowed"] for x in r.json())
    assert (
        client.get(f"{REPORTS}/no-such-report", headers=crm_user["headers"]).status_code
        == 404
    )


def test_pipeline_by_stage_is_scoped_and_totals_add_up(
    client, crm_user, crm_colleague, crm_manager, stages
):
    mine = _new(client, crm_user["headers"], expected_revenue="2500.00")
    theirs = _new(client, crm_colleague["headers"], expected_revenue="7000.00")

    data = _report(client, crm_user["headers"], "pipeline-by-stage")
    opps = _sheet(data, "Opportunities")
    names = _column(opps, "Opportunity")
    assert mine["name"] in names
    assert theirs["name"] not in names
    by_stage = _sheet(data, "By stage")
    assert by_stage["headers"][0] == "Stage"
    assert by_stage["rows"][-1][0] == "All stages"
    assert by_stage["rows"][-1][1] == len(opps["rows"])
    assert sum(r[2] for r in by_stage["rows"][:-1]) == by_stage["rows"][-1][2]
    assert "Scope: my opportunities and unassigned ones" in opps["preamble"]

    data = _report(client, crm_manager["headers"], "pipeline-by-stage")
    names = _column(_sheet(data, "Opportunities"), "Opportunity")
    assert mine["name"] in names and theirs["name"] in names
    assert (
        "Scope: my opportunities and unassigned ones"
        not in _sheet(data, "By stage")["preamble"]
    )

    # Narrowed to one salesperson, the manager's report matches that person's.
    data = _report(
        client,
        crm_manager["headers"],
        "pipeline-by-stage",
        salesperson_id=crm_colleague["id"],
    )
    names = _column(_sheet(data, "Opportunities"), "Opportunity")
    assert theirs["name"] in names and mine["name"] not in names


def test_outcomes_read_the_state_and_the_period(
    client, crm_manager, stages, customer_partner, lost_reason
):
    won = _new(
        client,
        crm_manager["headers"],
        expected_revenue="800.00",
        partner_id=str(customer_partner.id),
    )
    assert (
        client.post(
            f"{CRM}/opportunities/{won['id']}/mark-won", headers=crm_manager["headers"]
        ).status_code
        == 200
    )
    lost = _new(client, crm_manager["headers"], expected_revenue="200.00")
    r = client.post(
        f"{CRM}/opportunities/{lost['id']}/mark-lost",
        headers=crm_manager["headers"],
        json={"lost_reason_id": str(lost_reason.id)},
    )
    assert r.status_code == 200

    today = date.today()
    data = _report(
        client,
        crm_manager["headers"],
        "won-lost-by-month",
        date_from=today.replace(day=1).isoformat(),
        date_to=today.isoformat(),
    )
    sheet = _sheet(data, "By month")
    this_month = next(
        row for row in sheet["rows"] if row[0] == today.replace(day=1).isoformat()
    )
    assert this_month[1] >= 1 and this_month[3] >= 1
    period = sheet["rows"][-1]
    assert period[0] == "Period"
    assert period[5] == round(period[1] * 100 / (period[1] + period[3]), 1)

    data = _report(
        client,
        crm_manager["headers"],
        "lost-reasons",
        date_from=today.replace(day=1).isoformat(),
        date_to=today.isoformat(),
    )
    reasons = _column(_sheet(data, "By reason"), "Reason")
    assert lost_reason.name in reasons
    assert lost["name"] in _column(_sheet(data, "Lost opportunities"), "Opportunity")

    # Outside the period: nothing, but the month still shows.
    data = _report(
        client,
        crm_manager["headers"],
        "won-lost-by-month",
        date_from="2020-01-01",
        date_to="2020-02-28",
    )
    rows = _sheet(data, "By month")["rows"]
    assert [r[0] for r in rows] == ["2020-01-01", "2020-02-01", "Period"]
    assert rows[-1][1] == 0 and rows[-1][5] is None

    r = client.get(
        f"{REPORTS}/won-lost-by-month",
        headers=crm_manager["headers"],
        params={"date_from": "2026-02-01", "date_to": "2026-01-01"},
    )
    assert r.status_code == 422


def test_files_carry_the_same_rows_as_the_screen(client, crm_manager, stages):
    opp = _new(client, crm_manager["headers"], expected_revenue="4321.00")
    screen = _report(client, crm_manager["headers"], "opportunities")
    names = _column(_sheet(screen, "Opportunities"), "Opportunity")
    assert opp["name"] in names

    r = client.get(
        f"{REPORTS}/opportunities",
        headers=crm_manager["headers"],
        params={"format": "csv"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="opportunities.csv"' in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["Opportunity", "Status", "Stage"]
    assert any(
        row[0] == opp["name"] and row[1] == "Open" and row[9] == "4321.00"
        for row in rows[1:]
    )

    r = client.get(
        f"{REPORTS}/pipeline-by-stage",
        headers=crm_manager["headers"],
        params={"format": "xlsx"},
    )
    assert r.status_code == 200, r.text
    workbook = load_workbook(io.BytesIO(r.content))
    assert workbook.sheetnames == ["By stage", "Opportunities"]
    assert workbook["By stage"]["A1"].value.startswith("Salesperson:")

    r = client.get(
        f"{REPORTS}/lost-reasons",
        headers=crm_manager["headers"],
        params={"format": "pdf", "inline": "true"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    r = client.get(
        f"{REPORTS}/lost-reasons",
        headers=crm_manager["headers"],
        params={"format": "pdf"},
    )
    assert 'filename="lost-reasons.pdf"' in r.headers["content-disposition"]


def test_targets_report_shows_own_targets_to_a_salesperson(
    client, crm_user, crm_colleague, crm_manager, stages
):
    month = date.today().replace(day=1).isoformat()
    for who, amount in ((crm_user, "1000"), (crm_colleague, "2000")):
        r = client.post(
            f"{CRM}/targets",
            headers=crm_manager["headers"],
            json={"user_id": who["id"], "month": month, "amount": amount},
        )
        assert r.status_code in (201, 409), r.text

    data = _report(client, crm_user["headers"], "targets")
    sheet = _sheet(data, "Targets")
    people = _column(sheet, "Salesperson")[:-1]
    assert people and all(
        p == crm_user["email"] or p != crm_colleague["email"] for p in people
    )
    assert sheet["rows"][-1][0] == "All"

    data = _report(client, crm_manager["headers"], "targets")
    people = _column(_sheet(data, "Targets"), "Salesperson")
    assert any(crm_colleague["email"] in p for p in people)


def test_reports_never_cross_tenants(client, crm_admin, other_company_admin, stages):
    opp = _new(client, crm_admin["headers"], expected_revenue="99.00")
    data = _report(client, other_company_admin["headers"], "opportunities")
    assert opp["name"] not in _column(_sheet(data, "Opportunities"), "Opportunity")


def test_activity_analysis_counts_the_period_and_what_is_open(
    client, crm_manager, crm_user, stages
):
    opp = _new(client, crm_manager["headers"])
    types = client.get("/chatter/activity-types", headers=crm_manager["headers"]).json()
    call = next(t["id"] for t in types if t["name"] == "Call")
    r = client.post(
        f"/chatter/crm_opportunities/{opp['id']}/activities",
        headers=crm_manager["headers"],
        json={"activity_type_id": call, "summary": "Chase", "due_on": "2020-01-01"},
    )
    assert r.status_code == 201, r.text
    overdue_id = r.json()["id"]
    r = client.post(
        f"/chatter/crm_opportunities/{opp['id']}/activities",
        headers=crm_manager["headers"],
        json={"activity_type_id": call, "summary": "Debrief"},
    )
    assert (
        client.post(
            f"/chatter/activities/{r.json()['id']}/done",
            headers=crm_manager["headers"],
            json={"feedback": "Fine"},
        ).status_code
        == 200
    )

    data = _report(
        client,
        crm_manager["headers"],
        "activities",
        date_from=date.today().isoformat(),
        date_to=date.today().isoformat(),
    )
    by_type = _sheet(data, "By type")
    call_row = next(row for row in by_type["rows"] if row[0] == "Call")
    assert (
        call_row[1] >= 2 and call_row[2] >= 1 and call_row[4] >= 1 and call_row[5] >= 1
    )
    sheet = _sheet(data, "Activities")
    assert "Chase" in _column(sheet, "Summary") and "Debrief" in _column(
        sheet, "Summary"
    )
    states = dict(zip(_column(sheet, "Summary"), _column(sheet, "State"), strict=False))
    assert states["Chase"] == "Overdue" and states["Debrief"] == "Done"

    # A salesperson who cannot see the manager's deal sees none of its activities.
    data = _report(client, crm_user["headers"], "activities")
    assert overdue_id and "Chase" not in _column(_sheet(data, "Activities"), "Summary")
