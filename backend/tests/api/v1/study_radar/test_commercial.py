"""Change orders, the billing schedule and invoicing (spec 4.2, 5.4).

The commercial layer either moves a study's value or decides when to bill it,
so most of what is tested here is the refusals: a draft that must not count, a
container that must not be billed twice, a stage that must not be deleted out
from under the invoices raised from it.
"""

from datetime import date
from decimal import Decimal

TODAY = date(2026, 6, 15)


def _study(client, headers, sponsor_partner, db, *, value="100000.00"):
    """A priced, numbered study. Numbered directly via the ORM rather than
    walked through "won" -- see test_revenue.py::_study_ready_to_bill for why."""
    import uuid

    from api.v1.study_radar.models import Study

    study = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": "Commercial study", "sponsor_id": str(sponsor_partner.id)},
    )
    assert study.status_code == 201, study.text
    study = study.json()

    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.study_number = f"TEST{study['id'][:8].upper()}"
    db.commit()
    study["study_number"] = row.study_number

    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": value}},
    )
    return study


def _financials(client, headers, study_id):
    return client.get(f"/study_radar/studies/{study_id}", headers=headers).json()[
        "financials"
    ]


def _change_order(client, headers, study_id, *, name="CO-1", prices=("5000.00",)):
    response = client.post(
        f"/study_radar/studies/{study_id}/change-orders",
        headers=headers,
        json={
            "name": name,
            "lines": [
                {"description": f"Extra work {i}", "price": price}
                for i, price in enumerate(prices, start=1)
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


# ── Change orders ─────────────────────────────────────────────────────────────


def test_a_change_order_totals_its_lines(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(
        client, sr_admin_headers, study["id"], prices=("5000.00", "2500.50")
    )
    assert Decimal(order["total_value"]) == Decimal("7500.50")
    assert order["status"] == "draft"


def test_a_draft_change_order_moves_no_money(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """The legacy model had no status at all, so a half-written change order
    moved the study's value -- and its recognised revenue -- the moment somebody
    added a line."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    before = _financials(client, sr_admin_headers, study["id"])

    _change_order(client, sr_admin_headers, study["id"], prices=("5000.00",))

    after = _financials(client, sr_admin_headers, study["id"])
    assert after["change_order_value"] == before["change_order_value"]
    assert after["study_value"] == before["study_value"]


def test_approving_moves_the_studys_value(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("5000.00",))

    approved = client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Sponsor agreed the added endpoint."},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by_id"]
    assert approved.json()["approved_at"]

    financials = _financials(client, sr_admin_headers, study["id"])
    assert Decimal(financials["change_order_value"]) == Decimal("5000.00")
    assert Decimal(financials["study_value"]) == Decimal("105000.00")


def test_the_total_stays_equal_to_its_parts_after_an_approval(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """`study_value = base + change orders` is a database CHECK."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    for name, price in (("CO-A", "1000.00"), ("CO-B", "2000.00")):
        order = _change_order(
            client, sr_admin_headers, study["id"], name=name, prices=(price,)
        )
        client.post(
            f"/study_radar/change-orders/{order['id']}/approve",
            headers=sr_admin_headers,
            json={"reason": "Agreed."},
        )

    financials = _financials(client, sr_admin_headers, study["id"])
    assert Decimal(financials["change_order_value"]) == Decimal("3000.00")
    assert Decimal(financials["study_value"]) == Decimal(
        financials["base_study_value"]
    ) + Decimal(financials["change_order_value"])


def test_cancelling_an_approved_order_takes_its_value_back_out(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Cancelled rather than deleted: "agreed and then undone" and "never
    existed" are different facts, and only one explains a value that moved
    twice."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("5000.00",))
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )

    cancelled = client.post(
        f"/study_radar/change-orders/{order['id']}/cancel",
        headers=sr_admin_headers,
        json={"reason": "The sponsor withdrew the request."},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["approved_by_id"] is None

    financials = _financials(client, sr_admin_headers, study["id"])
    assert Decimal(financials["change_order_value"]) == Decimal("0.00")
    assert Decimal(financials["study_value"]) == Decimal("100000.00")

    # And the record survives, which is the whole reason for cancelling.
    listed = client.get(
        f"/study_radar/change-orders?study_id={study['id']}", headers=sr_admin_headers
    ).json()
    assert order["id"] in {o["id"] for o in listed}


def test_an_approved_order_cannot_be_edited(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"])
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )

    response = client.patch(
        f"/study_radar/change-orders/{order['id']}",
        headers=sr_admin_headers,
        json={"name": "Renamed after the fact"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "change_order.not_draft"


def test_an_approved_order_cannot_be_approved_twice(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Otherwise its value would be added to the study a second time."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("5000.00",))
    for _ in range(2):
        response = client.post(
            f"/study_radar/change-orders/{order['id']}/approve",
            headers=sr_admin_headers,
            json={"reason": "Agreed."},
        )
    assert response.status_code == 409, response.text

    financials = _financials(client, sr_admin_headers, study["id"])
    assert Decimal(financials["change_order_value"]) == Decimal("5000.00")


def test_an_empty_change_order_cannot_be_approved(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = client.post(
        f"/study_radar/studies/{study['id']}/change-orders",
        headers=sr_admin_headers,
        json={"name": "Nothing in it", "lines": []},
    ).json()

    response = client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "change_order.empty"


def test_a_negative_line_is_rejected(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """A credit against a study is a credit note through accounting, not a line
    that quietly reduces its value."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    response = client.post(
        f"/study_radar/studies/{study['id']}/change-orders",
        headers=sr_admin_headers,
        json={
            "name": "Credit",
            "lines": [{"description": "Refund", "price": "-500.00"}],
        },
    )
    assert response.status_code == 422, response.text


def test_the_total_cannot_be_set_directly(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """It is the sum of the lines; a caller who could set it could make the
    two disagree."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"])
    response = client.patch(
        f"/study_radar/change-orders/{order['id']}",
        headers=sr_admin_headers,
        json={"total_value": "999999.00"},
    )
    assert response.status_code == 422, response.text


def test_change_orders_are_behind_view_financials(
    client, db, seeded_config, sr_technician_headers, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    response = client.get(
        f"/study_radar/change-orders?study_id={study['id']}",
        headers=sr_technician_headers,
    )
    assert response.status_code == 403


# ── Billing stages ────────────────────────────────────────────────────────────


def test_the_seeded_billing_stages_add_up_to_100(
    client, seeded_config, sr_admin_headers
):
    """Spec 9.10. A ladder that does not sum to 100 either leaves part of every
    study unbilled or over-bills it."""
    check = client.get(
        "/study_radar/invoice-schedule-templates/ladder-check", headers=sr_admin_headers
    )
    assert check.status_code == 200, check.text
    assert check.json()["is_balanced"] is True
    assert check.json()["total_percentage"] == 100.0


def test_generating_gives_a_study_one_container_per_stage(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    templates = client.get(
        "/study_radar/invoice-schedule-templates", headers=sr_admin_headers
    ).json()

    generated = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert generated.status_code == 200, generated.text
    containers = generated.json()
    assert len(containers) == len(templates)
    # 100% of the study value, split across the stages.
    assert sum(Decimal(c["amount_to_invoice"]) for c in containers) == Decimal(
        "100000.00"
    )


def test_generating_twice_does_not_duplicate_the_schedule(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    first = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()
    again = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()
    assert len(again) == len(first)


def test_a_study_with_no_value_has_nothing_to_bill(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db, value="0.00")
    response = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "invoice_schedule.no_value"


def test_an_unapproved_change_order_cannot_be_billed(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("5000.00",))

    response = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "invoice_schedule.change_order_not_approved"


def test_an_approved_change_order_gets_one_container_for_its_full_value(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """A change order is a discrete addition to scope, agreed and priced in
    one act -- not something a sponsor expects spread across the rest of the
    study's lifecycle the way the base value is. So it bills as one
    container, at 100%, not one container per stage."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    base_count = len(
        client.get(
            f"/study_radar/studies/{study['id']}/invoice-schedule",
            headers=sr_admin_headers,
        ).json()
    )

    order = _change_order(client, sr_admin_headers, study["id"], prices=("10000.00",))
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )
    after = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    ).json()

    assert len(after) == base_count + 1
    change_order_containers = [c for c in after if c["change_order_id"] == order["id"]]
    assert len(change_order_containers) == 1
    container = change_order_containers[0]
    assert Decimal(container["percentage"]) == Decimal("100")
    assert Decimal(container["amount_to_invoice"]) == Decimal("10000.00")
    assert container["name"] == order["name"]


def test_generating_a_change_orders_schedule_twice_does_not_duplicate_it(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("10000.00",))
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )

    first = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    ).json()
    again = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    ).json()
    assert len(again) == len(first)


def test_a_change_order_bills_on_demand_before_the_study_has_a_status(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """No status to point the trigger at yet, so the container waits for
    finance to bill it explicitly rather than the queue guessing when."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    order = _change_order(client, sr_admin_headers, study["id"], prices=("10000.00",))
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    ).json()

    container = next(c for c in containers if c["change_order_id"] == order["id"])
    assert container["status_to_invoice_at_id"] is None
    assert container["needs_invoicing"] is False


def test_a_change_order_bills_immediately_once_the_study_has_reached_a_status(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Due as soon as it exists -- the study has, by definition, already
    reached its own current status."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_admin_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_admin_headers,
        json={"template_id": template["id"]},
    ).json()
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/complete",
        headers=sr_admin_headers,
        json={"reason": "Test system ordered."},
    )

    order = _change_order(client, sr_admin_headers, study["id"], prices=("10000.00",))
    client.post(
        f"/study_radar/change-orders/{order['id']}/approve",
        headers=sr_admin_headers,
        json={"reason": "Agreed."},
    )
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={"change_order_id": order["id"]},
    ).json()

    container = next(c for c in containers if c["change_order_id"] == order["id"])
    assert container["status_to_invoice_at_id"] is not None
    assert container["needs_invoicing"] is True


def test_a_container_amount_cannot_be_patched(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Fixed at generation so it keeps matching the invoice raised against it."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()
    response = client.patch(
        f"/study_radar/invoice-schedule/{containers[0]['id']}",
        headers=sr_admin_headers,
        json={"amount_to_invoice": "1.00"},
    )
    assert response.status_code == 422, response.text


def test_the_queue_flag_cannot_be_patched(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """It is derived from the study's status. Setting it by hand is how the
    legacy queue came to disagree with the work."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()
    response = client.patch(
        f"/study_radar/invoice-schedule/{containers[0]['id']}",
        headers=sr_admin_headers,
        json={"needs_invoicing": True},
    )
    assert response.status_code == 422, response.text


def test_a_stage_billed_from_cannot_be_deleted(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """A container has to keep saying which stage it billed, years after
    somebody tidied the configuration."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()

    response = client.delete(
        f"/study_radar/invoice-schedule-templates/{containers[0]['template_id']}",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "invoice_template.in_use"


def test_completing_work_puts_a_container_on_the_finance_queue(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """The queue follows the work rather than being maintained by hand."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert not any(
        c["needs_invoicing"]
        for c in client.get(
            f"/study_radar/studies/{study['id']}/invoice-schedule",
            headers=sr_admin_headers,
        ).json()
    )

    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_admin_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_admin_headers,
        json={"template_id": template["id"]},
    ).json()
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/complete",
        headers=sr_admin_headers,
        json={"reason": "Test system ordered."},
    )

    containers = client.get(
        f"/study_radar/studies/{study['id']}/invoice-schedule", headers=sr_admin_headers
    ).json()
    assert any(c["needs_invoicing"] for c in containers)


# ── Invoicing ─────────────────────────────────────────────────────────────────


def test_billing_links_the_container_to_the_invoice_and_clears_the_queue(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    ).json()
    target = containers[0]

    raised = client.post(
        f"/study_radar/studies/{study['id']}/invoices",
        headers=sr_finance_headers,
        json={
            "journal_id": sr_ledger["journal_id"],
            "account_id": sr_ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [target["id"]],
        },
    )
    assert raised.status_code == 201, raised.text
    assert Decimal(raised.json()["amount_total"]) == Decimal(
        target["amount_to_invoice"]
    )

    after = client.get(
        f"/study_radar/studies/{study['id']}/invoice-schedule",
        headers=sr_finance_headers,
    ).json()
    billed = next(c for c in after if c["id"] == target["id"])
    assert billed["invoice_id"] == raised.json()["invoice_id"]
    # The CHECK insists these cannot both be true, and the service has to know
    # it -- a container on the queue twice would be billed twice.
    assert billed["needs_invoicing"] is False


def test_a_container_cannot_be_billed_twice(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    ).json()
    payload = {
        "journal_id": sr_ledger["journal_id"],
        "account_id": sr_ledger["revenue_account_id"],
        "invoice_date": TODAY.isoformat(),
        "container_ids": [containers[0]["id"]],
    }
    assert (
        client.post(
            f"/study_radar/studies/{study['id']}/invoices",
            headers=sr_finance_headers,
            json=payload,
        ).status_code
        == 201
    )
    second = client.post(
        f"/study_radar/studies/{study['id']}/invoices",
        headers=sr_finance_headers,
        json=payload,
    )
    assert second.status_code == 422, second.text
    assert second.json()["code"] == "invoicing.nothing_to_bill"


def test_billing_several_containers_raises_one_invoice(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """One invoice with a line each, which is what a sponsor expects -- and
    what makes a credit note against it attributable to the study."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    ).json()
    chosen = containers[:3]

    raised = client.post(
        f"/study_radar/studies/{study['id']}/invoices",
        headers=sr_finance_headers,
        json={
            "journal_id": sr_ledger["journal_id"],
            "account_id": sr_ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [c["id"] for c in chosen],
        },
    ).json()

    assert len(raised["container_ids"]) == 3
    assert Decimal(raised["amount_total"]) == sum(
        Decimal(c["amount_to_invoice"]) for c in chosen
    )

    after = client.get(
        f"/study_radar/studies/{study['id']}/invoice-schedule",
        headers=sr_finance_headers,
    ).json()
    invoice_ids = {
        c["invoice_id"] for c in after if c["id"] in {x["id"] for x in chosen}
    }
    assert invoice_ids == {raised["invoice_id"]}


def test_a_study_with_no_customer_cannot_be_invoiced(
    client, seeded_config, sr_finance_headers, sr_ledger
):
    study = client.post(
        "/study_radar/studies",
        headers=sr_finance_headers,
        json={"title": "Nobody to bill"},
    ).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"financials": {"base_study_value": "1000.00"}},
    )
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    ).json()

    response = client.post(
        f"/study_radar/studies/{study['id']}/invoices",
        headers=sr_finance_headers,
        json={
            "journal_id": sr_ledger["journal_id"],
            "account_id": sr_ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [containers[0]["id"]],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "invoicing.no_customer"


def test_the_work_queue_names_the_study_each_container_belongs_to(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Denormalised on purpose: the finance screen renders a flat list, and
    fetching each study to draw a row would be one request per line."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_admin_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_admin_headers,
        json={"template_id": template["id"]},
    ).json()
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/complete",
        headers=sr_admin_headers,
        json={"reason": "Ordered."},
    )

    queue = client.get("/study_radar/invoice-queue", headers=sr_admin_headers)
    assert queue.status_code == 200, queue.text
    mine = [row for row in queue.json() if row["study_id"] == study["id"]]
    assert mine
    assert mine[0]["study_title"] == "Commercial study"
    assert mine[0]["currency"] == "USD"


def test_cancelling_a_study_clears_its_finance_queue(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """The legacy system cleared nothing, so the queue accumulated dead work
    somebody had to recognise and skip by hand every month."""
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_admin_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_admin_headers,
        json={"template_id": template["id"]},
    ).json()
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/complete",
        headers=sr_admin_headers,
        json={"reason": "Ordered."},
    )
    assert any(
        c["needs_invoicing"]
        for c in client.get(
            f"/study_radar/studies/{study['id']}/invoice-schedule",
            headers=sr_admin_headers,
        ).json()
    )

    cancelled = client.patch(
        f"/study_radar/studies/{study['id']}/state",
        headers=sr_admin_headers,
        json={"target": "cancelled", "reason": "The sponsor withdrew."},
    )
    assert cancelled.status_code == 200, cancelled.text

    after = client.get(
        f"/study_radar/studies/{study['id']}/invoice-schedule", headers=sr_admin_headers
    ).json()
    assert not any(c["needs_invoicing"] for c in after)


# ── Costing assumptions ───────────────────────────────────────────────────────


def test_a_default_assumption_may_not_belong_to_a_study(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    response = client.post(
        "/study_radar/assumptions",
        headers=sr_admin_headers,
        json={
            "study_id": study["id"],
            "text_body": "Sponsor supplies the test article.",
            "is_default": True,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "assumption.default_has_no_study"


def test_defaults_are_copied_to_a_study_not_referenced(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    """Editing the default later must not restate what a sponsor already agreed
    to -- which is exactly what a shared reference would do, retroactively, to
    every study ever quoted."""
    text = "Sponsor supplies the test article."
    default = client.post(
        "/study_radar/assumptions",
        headers=sr_admin_headers,
        json={"text_body": text, "is_default": True, "sequence": 10},
    )
    assert default.status_code == 201, default.text
    default = default.json()

    study = _study(client, sr_admin_headers, sponsor_partner, db)
    copied = client.post(
        f"/study_radar/studies/{study['id']}/assumptions/copy-defaults",
        headers=sr_admin_headers,
    )
    assert copied.status_code == 200, copied.text
    assert text in {a["text_body"] for a in copied.json()}
    assert default["id"] not in {a["id"] for a in copied.json()}

    client.patch(
        f"/study_radar/assumptions/{default['id']}",
        headers=sr_admin_headers,
        json={"text_body": "Rewritten later."},
    )
    still = client.get(
        f"/study_radar/assumptions?study_id={study['id']}", headers=sr_admin_headers
    ).json()
    assert text in {a["text_body"] for a in still}


def test_copying_defaults_twice_does_not_duplicate_them(
    client, db, seeded_config, sr_admin_headers, sponsor_partner
):
    client.post(
        "/study_radar/assumptions",
        headers=sr_admin_headers,
        json={"text_body": "Idempotence check.", "is_default": True},
    )
    study = _study(client, sr_admin_headers, sponsor_partner, db)
    url = f"/study_radar/studies/{study['id']}/assumptions/copy-defaults"
    first = client.post(url, headers=sr_admin_headers).json()
    again = client.post(url, headers=sr_admin_headers).json()
    assert len(again) == len(first)
