"""The CRM opportunities module (CRM rebuild, layer C, stage C1).

What the sales team will lean on, and what Odoo's addons got wrong:

- a card's probability follows the stage it enters and stays editable;
- landing in Won is Mark Won; landing in Lost needs a reason, so a drag
  there is refused and the dialog is used instead;
- a lost card remembers where it came from, and only a manager restores it;
- a salesperson sees their own and the unassigned, never a colleague's — on
  the list, on the board, on the page and on the thread;
- a quotation is raised *from* the opportunity (replacing the Odoo hook) and
  its sent / confirmed states pull the opportunity along;
- stages and teams are configuration, for managers.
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


def _get(client, headers, opp_id):
    r = client.get(f"{CRM}/opportunities/{opp_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _thread(client, headers, opp_id):
    r = client.get(f"/chatter/crm_opportunities/{opp_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"] if isinstance(body, dict) and "items" in body else body
    return [m.get("body") or "" for m in items]


# ── Seed ──────────────────────────────────────────────────────────────────────


def test_seed_is_the_live_board_and_runs_once(db, seeded_company):
    from api.v1.crm.models import CrmStage, CrmStageKind
    from api.v1.crm.seed import seed_crm_for_company

    first = seed_crm_for_company(db, seeded_company.id)
    db.commit()
    again = seed_crm_for_company(db, seeded_company.id)
    db.commit()
    assert again == {"stages": 0, "teams": 0}
    stages = (
        db.query(CrmStage)
        .filter(CrmStage.company_id == seeded_company.id)
        .order_by(CrmStage.sequence)
        .all()
    )
    assert [s.name for s in stages] == [
        "New",
        "Qualified",
        "Quotation Sent",
        "Won",
        "Lost",
    ]
    assert [int(s.probability) for s in stages] == [10, 30, 70, 100, 0]
    assert {s.name: s.kind for s in stages}["Won"] == CrmStageKind.won
    assert {s.name: s.kind for s in stages}["Lost"] == CrmStageKind.lost
    assert {s.name: s.on_quotation_sent for s in stages}["Quotation Sent"] is True
    assert first["stages"] in (0, 5)


# ── Create and move ───────────────────────────────────────────────────────────


def test_new_opportunity_starts_in_the_first_stage_owned_by_its_creator(
    client, crm_user, stages
):
    opp = _new(client, crm_user["headers"])
    assert opp["stage"]["name"] == "New"
    assert opp["state"] == "open"
    assert float(opp["probability"]) == 10
    assert opp["salesperson"]["id"] == crm_user["id"]
    # Blank means blank: no team is guessed from the creator's membership.
    assert opp["team"] is None
    assert float(opp["weighted_revenue"]) == 100.0
    assert any(
        "created in stage New" in b
        for b in _thread(client, crm_user["headers"], opp["id"])
    )


def test_moving_stage_sets_the_stage_probability_and_keeps_an_explicit_one(
    client, crm_user, stages
):
    opp = _new(client, crm_user["headers"])
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Qualified"].id)},
    )
    assert r.status_code == 200, r.text
    assert r.json()["stage"]["name"] == "Qualified"
    assert float(r.json()["probability"]) == 30
    assert any(
        "Stage: New → Qualified" in b
        for b in _thread(client, crm_user["headers"], opp["id"])
    )

    # A PATCH that moves the stage and overtypes the probability in one go:
    # the user's figure is the last word.
    r = client.patch(
        f"{CRM}/opportunities/{opp['id']}",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Quotation Sent"].id), "probability": "55"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["stage"]["name"] == "Quotation Sent"
    assert float(r.json()["probability"]) == 55


def test_landing_in_the_won_stage_marks_won_and_needs_a_customer(
    client, crm_user, stages, customer_partner
):
    opp = _new(client, crm_user["headers"])
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Won"].id)},
    )
    assert r.status_code == 422
    assert "customer" in r.json()["message"].lower()

    client.patch(
        f"{CRM}/opportunities/{opp['id']}",
        headers=crm_user["headers"],
        json={"partner_id": str(customer_partner.id)},
    )
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Won"].id)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "won"
    assert body["won_at"] is not None
    assert float(body["probability"]) == 100
    assert body["stage"]["name"] == "Won"

    # Won is closed: the figures are frozen until a manager restores it.
    r = client.patch(
        f"{CRM}/opportunities/{opp['id']}",
        headers=crm_user["headers"],
        json={"expected_revenue": "5"},
    )
    assert r.status_code == 422
    assert "restore" in r.json()["message"].lower()
    # ...but notes still take.
    r = client.patch(
        f"{CRM}/opportunities/{opp['id']}",
        headers=crm_user["headers"],
        json={"description": "Signed on the call."},
    )
    assert r.status_code == 200, r.text


def test_dragging_into_lost_is_refused_so_a_reason_gets_recorded(
    client, crm_user, stages
):
    opp = _new(client, crm_user["headers"])
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Lost"].id)},
    )
    assert r.status_code == 422
    assert "mark lost" in r.json()["message"].lower()
    assert _get(client, crm_user["headers"], opp["id"])["state"] == "open"


# ── Lost and restore ──────────────────────────────────────────────────────────


def test_mark_lost_records_reason_origin_and_note_then_only_a_manager_restores(
    client, crm_user, crm_manager, stages, lost_reason
):
    opp = _new(client, crm_user["headers"])
    client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["Qualified"].id)},
    )
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/mark-lost",
        headers=crm_user["headers"],
        json={"lost_reason_id": str(lost_reason.id), "note": "Went with another CRO."},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "lost"
    assert body["lost_at"] is not None
    assert body["lost_reason_name"] == lost_reason.name
    assert body["lost_from_stage"]["name"] == "Qualified"
    assert body["stage"]["name"] == "Lost"
    assert float(body["probability"]) == 0
    thread = _thread(client, crm_user["headers"], opp["id"])
    assert any(lost_reason.name in b and "another CRO" in b for b in thread)

    # Closed: cannot be moved, cannot be marked lost twice.
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_user["headers"],
        json={"stage_id": str(stages["New"].id)},
    )
    assert r.status_code == 422

    # A salesperson may not undo it.
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/restore", headers=crm_user["headers"]
    )
    assert r.status_code == 403

    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/restore", headers=crm_manager["headers"]
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "open"
    assert body["stage"]["name"] == "Qualified"
    assert float(body["probability"]) == 30
    assert body["lost_reason_name"] is None and body["lost_at"] is None


def test_retired_lost_reason_is_refused(client, db, crm_user, stages, seeded_crm):
    from api.v1.sales.models import SaleLostReason

    retired = SaleLostReason(
        company_id=seeded_crm.id,
        name=f"Retired {uuid.uuid4().hex[:4]}",
        is_active=False,
    )
    db.add(retired)
    db.commit()
    opp = _new(client, crm_user["headers"])
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/mark-lost",
        headers=crm_user["headers"],
        json={"lost_reason_id": str(retired.id)},
    )
    assert r.status_code == 422
    assert "retired" in r.json()["message"].lower()


def test_bulk_mark_lost_is_all_or_nothing(client, crm_user, stages, lost_reason):
    a = _new(client, crm_user["headers"])
    b = _new(client, crm_user["headers"])
    client.post(
        f"{CRM}/opportunities/{b['id']}/mark-lost",
        headers=crm_user["headers"],
        json={"lost_reason_id": str(lost_reason.id)},
    )
    r = client.post(
        f"{CRM}/opportunities/bulk-mark-lost",
        headers=crm_user["headers"],
        json={"ids": [a["id"], b["id"]], "lost_reason_id": str(lost_reason.id)},
    )
    assert r.status_code == 422
    assert b["name"] in r.json()["message"]
    assert _get(client, crm_user["headers"], a["id"])["state"] == "open"

    r = client.post(
        f"{CRM}/opportunities/bulk-mark-lost",
        headers=crm_user["headers"],
        json={"ids": [a["id"]], "lost_reason_id": str(lost_reason.id), "note": "Bulk."},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"affected": 1}
    assert _get(client, crm_user["headers"], a["id"])["state"] == "lost"


# ── Visibility ────────────────────────────────────────────────────────────────


def test_salesperson_sees_own_and_unassigned_manager_sees_all(
    client, crm_user, crm_colleague, crm_manager, stages
):
    mine = _new(client, crm_user["headers"])
    theirs = _new(client, crm_colleague["headers"])
    nobodys = _new(client, crm_manager["headers"], salesperson_id=None)
    # The manager's own default would be themselves; make it truly unassigned.
    r = client.post(
        f"{CRM}/opportunities/bulk-assign",
        headers=crm_manager["headers"],
        json={"ids": [nobodys["id"]], "salesperson_id": None},
    )
    assert r.status_code == 200, r.text

    r = client.get(f"{CRM}/opportunities?size=100", headers=crm_user["headers"])
    assert r.status_code == 200
    ids = {o["id"] for o in r.json()["items"]}
    assert mine["id"] in ids and nobodys["id"] in ids
    assert theirs["id"] not in ids

    # The board, the page and the thread agree with the list.
    r = client.get(f"{CRM}/pipeline", headers=crm_user["headers"])
    assert r.status_code == 200
    assert r.json()["read_all"] is False
    board_ids = {o["id"] for c in r.json()["columns"] for o in c["opportunities"]}
    assert mine["id"] in board_ids and theirs["id"] not in board_ids
    assert (
        client.get(
            f"{CRM}/opportunities/{theirs['id']}", headers=crm_user["headers"]
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/chatter/crm_opportunities/{theirs['id']}/messages",
            headers=crm_user["headers"],
        ).status_code
        == 404
    )

    r = client.get(f"{CRM}/opportunities?size=100", headers=crm_manager["headers"])
    ids = {o["id"] for o in r.json()["items"]}
    assert {mine["id"], theirs["id"], nobodys["id"]} <= ids
    r = client.get(f"{CRM}/pipeline?mine=true", headers=crm_manager["headers"])
    assert r.json()["read_all"] is True
    board_ids = {o["id"] for c in r.json()["columns"] for o in c["opportunities"]}
    assert mine["id"] not in board_ids and theirs["id"] not in board_ids


def test_opportunities_never_cross_tenants(
    client, crm_admin, other_company_admin, stages
):
    opp = _new(client, crm_admin["headers"])
    r = client.get(
        f"{CRM}/opportunities/{opp['id']}", headers=other_company_admin["headers"]
    )
    assert r.status_code == 404
    r = client.get(f"{CRM}/stages", headers=other_company_admin["headers"])
    assert r.status_code == 200
    assert all(s["id"] != opp["stage"]["id"] for s in r.json())


# ── Quotations ────────────────────────────────────────────────────────────────


def test_quotation_is_raised_from_the_opportunity_and_pulls_it_along(
    client, crm_user, crm_user_with_sales, stages, customer_partner, sales_admin_for_crm
):
    opp = _new(client, crm_user_with_sales["headers"])
    # No customer yet → nothing to quote to.
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/quotations",
        headers=crm_user_with_sales["headers"],
        json={},
    )
    assert r.status_code == 422
    assert "customer" in r.json()["message"].lower()

    client.patch(
        f"{CRM}/opportunities/{opp['id']}",
        headers=crm_user_with_sales["headers"],
        json={"partner_id": str(customer_partner.id)},
    )
    # Someone without Sales rights cannot raise one through CRM either —
    # the Odoo hook widened everyone's rights to make this work; this does not.
    unassigned = client.post(
        f"{CRM}/opportunities/bulk-assign",
        headers=sales_admin_for_crm["headers"],
        json={"ids": [opp["id"]], "salesperson_id": None},
    )
    assert unassigned.status_code == 200, unassigned.text
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/quotations",
        headers=crm_user["headers"],
        json={},
    )
    assert r.status_code == 403

    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/quotations",
        headers=crm_user_with_sales["headers"],
        json={"date_order": date.today().isoformat()},
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["partner_id"] == str(customer_partner.id)
    assert order["salesperson_id"] == crm_user_with_sales["id"]
    assert order["name"]

    page = _get(client, crm_user_with_sales["headers"], opp["id"])
    assert [q["id"] for q in page["quotations"]] == [order["id"]]
    assert page["stage"]["name"] == "New"

    # Sending it moves the card to "Quotation Sent" the next time CRM looks.
    r = client.post(
        f"/sales/orders/{order['id']}/send", headers=sales_admin_for_crm["headers"]
    )
    assert r.status_code == 200, r.text
    page = _get(client, crm_user_with_sales["headers"], opp["id"])
    assert page["stage"]["name"] == "Quotation Sent"
    assert float(page["probability"]) == 70

    # A quotation needs a line before Sales will confirm it.
    r = client.post(
        f"/sales/orders/{order['id']}/lines",
        headers=sales_admin_for_crm["headers"],
        json={"description": "Dog PK study", "qty": "1", "price_unit": "1000"},
    )
    assert r.status_code in (200, 201), r.text
    # Confirming it wins the deal.
    r = client.post(
        f"/sales/orders/{order['id']}/confirm", headers=sales_admin_for_crm["headers"]
    )
    assert r.status_code == 200, r.text
    page = _get(client, crm_user_with_sales["headers"], opp["id"])
    assert page["state"] == "won"
    assert page["stage"]["name"] == "Won"
    assert any(
        "was confirmed" in b
        for b in _thread(client, crm_user_with_sales["headers"], opp["id"])
    )


def test_a_quotation_links_to_one_opportunity_only(
    client, crm_admin, stages, customer_partner, sales_admin_for_crm
):
    a = _new(client, crm_admin["headers"], partner_id=str(customer_partner.id))
    b = _new(client, crm_admin["headers"], partner_id=str(customer_partner.id))
    r = client.post(
        "/sales/orders",
        headers=sales_admin_for_crm["headers"],
        json={
            "partner_id": str(customer_partner.id),
            "date_order": date.today().isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]
    r = client.post(
        f"{CRM}/opportunities/{a['id']}/quotations/{order_id}",
        headers=crm_admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert [q["id"] for q in r.json()["quotations"]] == [order_id]
    r = client.post(
        f"{CRM}/opportunities/{b['id']}/quotations/{order_id}",
        headers=crm_admin["headers"],
    )
    assert r.status_code == 409
    r = client.delete(
        f"{CRM}/opportunities/{a['id']}/quotations/{order_id}",
        headers=crm_admin["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["quotations"] == []


# ── Hand-over ─────────────────────────────────────────────────────────────────


def test_hand_over_creates_the_enquiry_study_once_with_study_radar_rights(
    client, crm_manager, crm_manager_with_studies, stages, customer_partner
):
    opp = _new(client, crm_manager["headers"], partner_id=str(customer_partner.id))
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/hand-over",
        headers=crm_manager["headers"],
        json={},
    )
    assert r.status_code == 403

    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/hand-over",
        headers=crm_manager_with_studies["headers"],
        json={"enquiry_number": "ENQ-7"},
    )
    assert r.status_code == 200, r.text
    study = r.json()["study"]
    assert study is not None
    assert study["title"] == opp["name"]
    assert study["state"] == "new"
    assert any(
        "Enquiry study" in b for b in _thread(client, crm_manager["headers"], opp["id"])
    )

    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/hand-over",
        headers=crm_manager_with_studies["headers"],
        json={},
    )
    assert r.status_code == 409


# ── Duplicates ────────────────────────────────────────────────────────────────


def test_duplicates_warn_on_same_customer_and_name_while_open(
    client, crm_admin, stages, customer_partner, lost_reason
):
    name = f"Dog PK {uuid.uuid4().hex[:5]}"
    first = _new(
        client, crm_admin["headers"], name=name, partner_id=str(customer_partner.id)
    )
    r = client.get(
        f"{CRM}/opportunities/duplicates",
        headers=crm_admin["headers"],
        params={"name": name.lower(), "partner_id": str(customer_partner.id)},
    )
    assert r.status_code == 200
    assert [d["id"] for d in r.json()] == [first["id"]]
    assert r.json()[0]["match"] == "partner_and_name"

    client.post(
        f"{CRM}/opportunities/{first['id']}/mark-lost",
        headers=crm_admin["headers"],
        json={"lost_reason_id": str(lost_reason.id)},
    )
    r = client.get(
        f"{CRM}/opportunities/duplicates",
        headers=crm_admin["headers"],
        params={"name": name, "partner_id": str(customer_partner.id)},
    )
    assert r.json() == []


# ── Configuration ─────────────────────────────────────────────────────────────


def test_stages_are_managers_configuration(client, crm_user, crm_manager, stages):
    r = client.post(f"{CRM}/stages", headers=crm_user["headers"], json={"name": "Nope"})
    assert r.status_code == 403

    name = f"Proposal {uuid.uuid4().hex[:4]}"
    r = client.post(
        f"{CRM}/stages",
        headers=crm_manager["headers"],
        json={"name": name, "sequence": 9, "probability": "45"},
    )
    assert r.status_code == 201, r.text
    stage_id = r.json()["id"]
    r = client.post(
        f"{CRM}/stages", headers=crm_manager["headers"], json={"name": name.lower()}
    )
    assert r.status_code == 409

    # In use → retire, not delete; retiring with open cards is refused.
    opp = _new(client, crm_manager["headers"], stage_id=stage_id)
    r = client.delete(f"{CRM}/stages/{stage_id}", headers=crm_manager["headers"])
    assert r.status_code == 409
    r = client.patch(
        f"{CRM}/stages/{stage_id}",
        headers=crm_manager["headers"],
        json={"is_active": False},
    )
    assert r.status_code == 422
    client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_manager["headers"],
        json={"stage_id": str(stages["New"].id)},
    )
    r = client.patch(
        f"{CRM}/stages/{stage_id}",
        headers=crm_manager["headers"],
        json={"is_active": False},
    )
    assert r.status_code == 200, r.text
    # A retired stage is not a target.
    r = client.post(
        f"{CRM}/opportunities/{opp['id']}/move",
        headers=crm_manager["headers"],
        json={"stage_id": stage_id},
    )
    assert r.status_code == 422

    # Reorder: the given ids take the front, the rest keep their order.
    r = client.put(
        f"{CRM}/stages/order",
        headers=crm_manager["headers"],
        json={"ids": [str(stages["Qualified"].id), str(stages["New"].id)]},
    )
    assert r.status_code == 200, r.text
    names = [s["name"] for s in r.json() if s["is_active"]]
    assert names[:2] == ["Qualified", "New"]
    assert names.index("Won") < names.index("Lost")
    # Put it back for the other tests on this tenant.
    client.put(
        f"{CRM}/stages/order",
        headers=crm_manager["headers"],
        json={
            "ids": [
                str(stages[n].id)
                for n in ("New", "Qualified", "Quotation Sent", "Won", "Lost")
            ]
        },
    )


def test_teams_carry_members_and_their_open_pipeline(
    client, crm_user, crm_manager, crm_colleague, stages
):
    name = f"Team {uuid.uuid4().hex[:4]}"
    r = client.post(
        f"{CRM}/teams",
        headers=crm_manager["headers"],
        json={
            "name": name,
            "leader_id": crm_manager["id"],
            "member_ids": [crm_colleague["id"]],
        },
    )
    assert r.status_code == 201, r.text
    team = r.json()
    assert team["leader"]["id"] == crm_manager["id"]
    assert [m["id"] for m in team["members"]] == [crm_colleague["id"]]
    assert team["open_count"] == 0

    _new(client, crm_manager["headers"], team_id=team["id"], expected_revenue="2500.00")
    # The member's own new deal is not put on their team for them (Q3): the
    # team is whatever was picked, blank included.
    assert _new(client, crm_colleague["headers"])["team"] is None
    r = client.get(f"{CRM}/teams", headers=crm_user["headers"])
    assert r.status_code == 200
    mine = next(t for t in r.json() if t["id"] == team["id"])
    assert mine["open_count"] == 1
    assert float(mine["open_expected_revenue"]) == 2500.0

    r = client.delete(f"{CRM}/teams/{team['id']}", headers=crm_manager["headers"])
    assert r.status_code == 409
    r = client.post(f"{CRM}/teams", headers=crm_user["headers"], json={"name": "x"})
    assert r.status_code == 403
