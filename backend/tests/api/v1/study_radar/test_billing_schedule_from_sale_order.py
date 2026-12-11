"""A Study Sale order's own Invoice Schedule feeds a study's Billing Schedule.

``services/invoice_schedule.py::generate_for_study`` prefers a linked sale
order's own billing-stage percentages over the company-wide Invoice Schedule
Config templates when the order is flagged ``study_sale`` and has any lines
(see ``sales_bridge.py::read_invoice_schedule_lines``). An order with no
lines, or not flagged at all, changes nothing — the config ladder still
applies, exactly as it always has.
"""

from decimal import Decimal

import pytest


def _make_study_sale_order(db, company, partner, *, name, amount, stage_percentages):
    """A confirmed order flagged ``study_sale``, with its own schedule lines
    built from real Invoice Schedule Config rows -- constructed directly
    rather than through the sales API, the same reasoning `_make_order` in
    this directory's own conftest already documents."""
    import datetime

    from api.v1.sales.models import (
        SaleOrder,
        SaleOrderInvoiceScheduleLine,
        SaleOrderState,
    )
    from api.v1.study_radar.models import InvoiceScheduleTemplate

    order = SaleOrder(
        company_id=company.id,
        name=name,
        partner_id=partner.id,
        date_order=datetime.date(2026, 1, 15),
        state=SaleOrderState.sale,
        amount_untaxed=Decimal(amount),
        amount_tax=Decimal("0"),
        amount_total=Decimal(amount),
        study_sale=True,
    )
    db.add(order)
    db.flush()

    templates = (
        db.query(InvoiceScheduleTemplate)
        .filter(InvoiceScheduleTemplate.company_id == company.id)
        .all()
    )
    for i, (status_code, percentage) in enumerate(stage_percentages):
        stage = next(
            t
            for t in templates
            if t.status_to_invoice_at is not None
            and t.status_to_invoice_at.code == status_code
        )
        db.add(
            SaleOrderInvoiceScheduleLine(
                company_id=company.id,
                order_id=order.id,
                sequence=i,
                stage_id=stage.id,
                stage_name=stage.name,
                percentage=Decimal(percentage),
            )
        )
    db.commit()
    db.refresh(order)
    return str(order.id)


@pytest.fixture
def study_sale_order_id(db, seeded_company, seeded_config, sponsor_partner):
    """A different split than the config ladder's own defaults, so a test
    that reads the config percentages by mistake fails loudly."""
    return _make_study_sale_order(
        db,
        seeded_company,
        sponsor_partner,
        name="SR-STUDY-SALE-Q1",
        amount="200000.00",
        stage_percentages=[("uninitiated", "70"), ("protocol_issued", "30")],
    )


@pytest.fixture
def study_sale_order_with_no_lines_id(
    db, seeded_company, seeded_config, sponsor_partner
):
    import datetime

    from api.v1.sales.models import SaleOrder, SaleOrderState

    order = SaleOrder(
        company_id=seeded_company.id,
        name="SR-STUDY-SALE-EMPTY",
        partner_id=sponsor_partner.id,
        date_order=datetime.date(2026, 1, 15),
        state=SaleOrderState.sale,
        amount_untaxed=Decimal("50000.00"),
        amount_tax=Decimal("0"),
        amount_total=Decimal("50000.00"),
        study_sale=True,
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return str(order.id)


def _create(client, headers, **overrides):
    payload = {"title": "Study Sale-derived study", **overrides}
    return client.post("/study_radar/studies", headers=headers, json=payload)


def test_the_billing_schedule_follows_the_orders_own_stages(
    client, seeded_config, sr_admin_headers, study_sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=study_sale_order_id).json()

    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert containers.status_code == 200, containers.text
    rows = containers.json()

    by_percentage = sorted(Decimal(c["percentage"]) for c in rows)
    assert by_percentage == [Decimal("30"), Decimal("70")]

    total_amount = sum(Decimal(c["amount_to_invoice"]) for c in rows)
    assert total_amount == Decimal("200000.00")

    seventy = next(c for c in rows if Decimal(c["percentage"]) == Decimal("70"))
    assert Decimal(seventy["amount_to_invoice"]) == Decimal("140000.00")


def test_each_container_still_carries_the_status_that_triggers_it(
    client, seeded_config, sr_admin_headers, study_sale_order_id
):
    """The one fact the order itself does not carry -- resolved back through
    Invoice Schedule Config, so the finance queue still works unchanged."""
    study = _create(client, sr_admin_headers, sale_order_id=study_sale_order_id).json()
    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    ).json()

    assert all(c["status_to_invoice_at_id"] is not None for c in containers)


def test_an_order_with_no_lines_falls_back_to_the_config_ladder(
    client, seeded_config, sr_admin_headers, study_sale_order_with_no_lines_id
):
    """Flagged ``study_sale`` but nothing entered yet -- must not break the
    ordinary path."""
    study = _create(
        client, sr_admin_headers, sale_order_id=study_sale_order_with_no_lines_id
    ).json()

    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert containers.status_code == 200, containers.text
    total_amount = sum(Decimal(c["amount_to_invoice"]) for c in containers.json())
    assert total_amount == Decimal("50000.00")


def test_a_plain_order_is_unaffected(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """``sale_order_id`` (this directory's own fixture) is not a Study Sale
    order at all -- the pre-existing config-driven behaviour is untouched."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert containers.status_code == 200, containers.text
    total_amount = sum(Decimal(c["amount_to_invoice"]) for c in containers.json())
    assert total_amount == Decimal("125000.00")


def test_only_study_sale_orders_are_offered_to_a_study(
    client, seeded_config, sr_admin_headers, sale_order_id, study_sale_order_id
):
    """What the Study form's own sale-order picker relies on."""
    listed = client.get("/sales/orders?study_sale=true", headers=sr_admin_headers)
    assert listed.status_code == 200, listed.text
    ids = {row["id"] for row in listed.json()["items"]}
    assert study_sale_order_id in ids
    assert sale_order_id not in ids
