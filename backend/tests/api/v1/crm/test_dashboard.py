"""The CRM dashboard and targets (CRM rebuild, stage R).

What Odoo's Cybrosys dashboard got wrong and this must not: figures that
ignore who may see what, "Won" read from a hardcoded stage id, a win/loss
ratio the wrong way round. So: a salesperson's cards count only their own
deals, a manager's count everyone's, won and lost come from the state, and
the ratio is won over closed.
"""

import uuid
from datetime import date

CRM = "/crm"


def _new(client, headers, **overrides):
    payload = {"name": f"Opp {uuid.uuid4().hex[:6]}", "expected_revenue": "1000.00"}
    payload.update(overrides)
    r = client.post(f"{CRM}/opportunities", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _lose(client, headers, opp_id, reason_id):
    r = client.post(
        f"{CRM}/opportunities/{opp_id}/mark-lost",
        headers=headers,
        json={"lost_reason_id": str(reason_id)},
    )
    assert r.status_code == 200, r.text


def _win(client, headers, opp_id):
    r = client.post(f"{CRM}/opportunities/{opp_id}/mark-won", headers=headers)
    assert r.status_code == 200, r.text


def _dash(client, headers, **params):
    r = client.get(f"{CRM}/dashboard", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_dashboard_counts_what_the_caller_may_see(
    client, crm_user, crm_colleague, crm_manager, stages, customer_partner, lost_reason
):
    mine_open = _new(client, crm_user["headers"], expected_revenue="2000.00")
    mine_won = _new(
        client,
        crm_user["headers"],
        expected_revenue="500.00",
        partner_id=str(customer_partner.id),
    )
    _win(client, crm_user["headers"], mine_won["id"])
    mine_lost = _new(client, crm_user["headers"], expected_revenue="300.00")
    _lose(client, crm_user["headers"], mine_lost["id"], lost_reason.id)
    theirs = _new(client, crm_colleague["headers"], expected_revenue="9000.00")

    # The salesperson: own deals only — the colleague's 9000 is not in the pipeline.
    d = _dash(client, crm_user["headers"])
    assert d["read_all"] is False
    assert d["won_count"] >= 1 and d["lost_count"] >= 1
    assert float(d["win_ratio"]) == round(
        d["won_count"] * 100 / (d["won_count"] + d["lost_count"]), 1
    )
    my_ids = {deal["id"] for deal in d["top_deals"]}
    assert mine_open["id"] in my_ids
    assert theirs["id"] not in my_ids
    assert any(
        r["reason"] == lost_reason.name and r["count"] >= 1 for r in d["lost_by_reason"]
    )
    funnel_total = sum(s["count"] for s in d["funnel"])
    assert funnel_total == d["open_count"]
    assert [s["name"] for s in d["funnel"]][:3] == [
        "New",
        "Qualified",
        "Quotation Sent",
    ]
    assert d["avg_days_to_close"] is not None

    # The manager sees the whole company, and "mine" narrows them to their own.
    d_all = _dash(client, crm_manager["headers"])
    assert d_all["read_all"] is True
    all_ids = {deal["id"] for deal in d_all["top_deals"]}
    assert theirs["id"] in all_ids
    d_mine = _dash(client, crm_manager["headers"], mine="true")
    assert d_mine["mine"] is True
    assert theirs["id"] not in {deal["id"] for deal in d_mine["top_deals"]}
    assert mine_open["id"] not in {deal["id"] for deal in d_mine["top_deals"]}

    # The window excludes outcomes outside it.
    d_past = _dash(
        client, crm_user["headers"], date_from="2020-01-01", date_to="2020-01-31"
    )
    assert d_past["won_count"] == 0 and d_past["lost_count"] == 0
    assert d_past["win_ratio"] is None
    assert len(d_past["won_lost_by_month"]) == 12
    assert d_past["won_lost_by_month"][-1]["month"] == "2020-01-01"


def test_targets_are_configuration_and_compare_with_what_was_won(
    client, crm_user, crm_manager, stages, customer_partner
):
    month = date.today().replace(day=1)
    r = client.post(
        f"{CRM}/targets",
        headers=crm_user["headers"],
        json={"user_id": crm_user["id"], "month": month.isoformat(), "amount": "5000"},
    )
    assert r.status_code == 403

    # Without a target the dashboard says so with an absence, not a zero.
    assert _dash(client, crm_user["headers"])["target_amount"] is None

    r = client.post(
        f"{CRM}/targets",
        headers=crm_manager["headers"],
        json={
            "user_id": crm_user["id"],
            "month": date.today().isoformat(),
            "amount": "5000",
        },
    )
    assert r.status_code == 201, r.text
    target = r.json()
    assert target["month"] == month.isoformat()  # normalised to the first
    assert target["user"]["id"] == crm_user["id"]
    r = client.post(
        f"{CRM}/targets",
        headers=crm_manager["headers"],
        json={"user_id": crm_user["id"], "month": month.isoformat(), "amount": "1"},
    )
    assert r.status_code == 409

    won = _new(
        client,
        crm_user["headers"],
        expected_revenue="1200.00",
        partner_id=str(customer_partner.id),
    )
    _win(client, crm_user["headers"], won["id"])
    mine = client.get(f"{CRM}/targets", headers=crm_user["headers"]).json()
    me = next(t for t in mine if t["id"] == target["id"])
    assert float(me["won_revenue"]) >= 1200.0
    assert all(t["user"]["id"] == crm_user["id"] for t in mine)
    assert float(_dash(client, crm_user["headers"])["target_amount"]) == 5000.0

    r = client.patch(
        f"{CRM}/targets/{target['id']}",
        headers=crm_manager["headers"],
        json={"amount": "7500"},
    )
    assert r.status_code == 200 and float(r.json()["amount"]) == 7500.0
    r = client.delete(f"{CRM}/targets/{target['id']}", headers=crm_manager["headers"])
    assert r.status_code == 204
    assert _dash(client, crm_user["headers"])["target_amount"] is None
