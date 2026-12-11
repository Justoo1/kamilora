"""Quotation (create/update) and Revision — every guard, the price a
quotation's sale order line actually carries (standard vs. PK), and the
revision rename-then-insert ordering bug already fixed in services.py,
pinned so it stays fixed.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from .conftest import (
    EXPECTED_NET_TOTAL_NO_ADJ,
    EXPECTED_PK_STUDY_SUBTOTAL,
)

BASE = "/pt_costing"


def _build_estimate(
    client,
    headers,
    *,
    cost_type_id,
    quotation_product_id,
    partner_id=None,
    build=True,
):
    payload = {
        "cost_type_id": str(cost_type_id),
        "quotation_product_id": str(quotation_product_id),
    }
    if partner_id is not None:
        payload["partner_id"] = str(partner_id)
    estimate = client.post(f"{BASE}/cost-estimates", headers=headers, json=payload)
    assert estimate.status_code == 201, estimate.text
    body = estimate.json()
    if build:
        built = client.post(
            f"{BASE}/cost-estimates/{body['id']}/build", headers=headers
        )
        assert built.status_code == 200, built.text
        body = built.json()
    return body


# ── create_quotation guards ─────────────────────────────────────────────────


def test_quotation_requires_build_costing_first(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
    make_partner,
):
    estimate = _build_estimate(
        client,
        pt_manager_headers,
        cost_type_id=standard_cost_type.id,
        quotation_product_id=make_quotation_product(),
        partner_id=make_partner().id,
        build=False,
    )
    response = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 422, response.text


def test_quotation_requires_a_partner(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    estimate = _build_estimate(
        client,
        pt_manager_headers,
        cost_type_id=standard_cost_type.id,
        quotation_product_id=make_quotation_product(),
        partner_id=None,
        build=True,
    )
    response = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 422, response.text
    assert response.json()["message"] == "Select a Partner for the form!"


def test_quotation_requires_a_complete_form(
    client,
    db,
    fresh_pt_company,
    make_pt_headers,
    make_quotation_product,
    make_purchasable_product,
    make_direct_cost,
    make_partner,
):
    """A standard estimate whose catalogue only has a Direct Cost default
    row (no Task Phase/Sub Task at all) builds with direct lines but no task
    lines — "Form not complete". Needs its own tenant: the shared one
    accumulates at least one default Task from other tests in this suite."""
    headers = make_pt_headers(fresh_pt_company, "Manager")

    from api.v1.pt_costing.models import CostType

    cost_type = CostType(
        company_id=fresh_pt_company.id, name="Incomplete Form Type", is_pk=False
    )
    db.add(cost_type)
    db.commit()
    db.refresh(cost_type)

    product_id = make_purchasable_product(company=fresh_pt_company)
    make_direct_cost(
        product_id=product_id,
        cost_kind="consumable",
        is_default=True,
        company=fresh_pt_company,
    )
    partner = make_partner(company=fresh_pt_company)

    estimate = _build_estimate(
        client,
        headers,
        cost_type_id=cost_type.id,
        quotation_product_id=make_quotation_product(company=fresh_pt_company),
        partner_id=partner.id,
        build=True,
    )
    assert estimate["direct_lines"], "sanity: direct lines should exist"
    assert not estimate["task_lines"], "sanity: no task lines should exist"

    response = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/quotation", headers=headers
    )
    assert response.status_code == 422, response.text
    assert response.json()["message"] == "Form not complete"


def test_quotation_requires_a_positive_price(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
    make_purchasable_product,
    make_task_phase,
    make_cost_task,
    make_direct_cost,
    make_partner,
    set_pt_settings,
):
    """Built, complete, partnered — but no quantities have been entered on
    any line, so every total is zero."""
    set_pt_settings(cost_per_man_hour=Decimal("10"), margin_percentage=Decimal("0"))
    direct_product_id = make_purchasable_product(standard_price=Decimal("10"))
    phase = make_task_phase()
    make_cost_task(phase_id=phase.id, is_default=True)
    make_direct_cost(
        product_id=direct_product_id,
        cost_kind="consumable",
        cost=Decimal("10"),
        is_default=True,
    )

    estimate = _build_estimate(
        client,
        pt_manager_headers,
        cost_type_id=standard_cost_type.id,
        quotation_product_id=make_quotation_product(),
        partner_id=make_partner().id,
        build=True,
    )
    response = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 422, response.text


def test_quotation_cannot_be_created_twice(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    first = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert first.status_code == 200, first.text

    second = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert second.status_code == 422, second.text


# ── create_quotation: priced correctly ──────────────────────────────────────


def test_standard_quotation_prices_the_sale_order_line_at_net_total(
    client, db, priced_standard_estimate, pt_manager_headers, seeded_pt_costing_config
):
    from api.v1.sales import services as sales_services

    estimate_id = priced_standard_estimate["estimate"]["id"]
    response = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_quoted"] is True
    assert body["state"] == "locked"
    assert body["rel_sale_order_id"] is not None

    order = sales_services.get_sale_order(
        db, seeded_pt_costing_config.id, UUID(body["rel_sale_order_id"])
    )
    assert len(order.lines) == 1
    assert Decimal(str(order.lines[0].price_unit)) == EXPECTED_NET_TOTAL_NO_ADJ


def test_pk_quotation_prices_the_sale_order_line_at_study_total_cost(
    client, db, make_priced_pk_estimate, pt_manager_headers, seeded_pt_costing_config
):
    from api.v1.sales import services as sales_services

    profit_margin = Decimal("1.25")
    pk_amount = Decimal("50")
    built = make_priced_pk_estimate(profit_margin=profit_margin, pk_amount=pk_amount)
    estimate_id = built["estimate"]["id"]

    expected_study_total = profit_margin * EXPECTED_PK_STUDY_SUBTOTAL + pk_amount

    response = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Decimal(str(body["totals"]["study_total_cost"])) == expected_study_total

    order = sales_services.get_sale_order(
        db, seeded_pt_costing_config.id, UUID(body["rel_sale_order_id"])
    )
    assert len(order.lines) == 1
    assert Decimal(str(order.lines[0].price_unit)) == expected_study_total


def test_pk_quotation_with_no_profit_margin_uses_study_subtotal_plus_pk(
    client, make_priced_pk_estimate, pt_manager_headers
):
    pk_amount = Decimal("50")
    built = make_priced_pk_estimate(profit_margin=None, pk_amount=pk_amount)
    estimate_id = built["estimate"]["id"]
    expected_study_total = EXPECTED_PK_STUDY_SUBTOTAL + pk_amount

    response = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert response.status_code == 200, response.text
    assert (
        Decimal(str(response.json()["totals"]["study_total_cost"]))
        == expected_study_total
    )


# ── update_quotation ─────────────────────────────────────────────────────────


def test_update_quotation_requires_revised_flag(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    quote = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert quote.status_code == 200, quote.text
    assert quote.json()["revised"] is False

    denied = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation/update",
        headers=pt_manager_headers,
    )
    assert denied.status_code == 422, denied.text

    revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert revise.status_code == 200, revise.text
    assert revise.json()["revised"] is True

    allowed = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation/update",
        headers=pt_manager_headers,
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["revised"] is False
    assert allowed.json()["state"] == "locked"


# ── revise_cost_estimate guards ─────────────────────────────────────────────


def test_revise_requires_locked_state(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    estimate = _build_estimate(
        client,
        pt_manager_headers,
        cost_type_id=standard_cost_type.id,
        quotation_product_id=make_quotation_product(),
        build=False,
    )
    response = client.post(
        f"{BASE}/cost-estimates/{estimate['id']}/revise", headers=pt_manager_headers
    )
    assert response.status_code == 422, response.text


def test_revise_cannot_be_called_on_a_historical_copy(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert revise.status_code == 200, revise.text

    revisions = client.get(
        f"{BASE}/cost-estimates/{estimate_id}/revisions", headers=pt_manager_headers
    )
    assert revisions.status_code == 200, revisions.text
    copy_id = revisions.json()[0]["id"]

    denied = client.post(
        f"{BASE}/cost-estimates/{copy_id}/revise", headers=pt_manager_headers
    )
    assert denied.status_code == 422, denied.text


# ── revise: the rename-then-insert ordering bug, pinned ─────────────────────


def test_revise_twice_produces_no_unique_constraint_error_and_the_expected_names(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    base_name = priced_standard_estimate["estimate"]["unrevisioned_name"]

    client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )

    first_revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert first_revise.status_code == 200, first_revise.text
    assert first_revise.json()["name"] == f"{base_name}-01"
    assert first_revise.json()["state"] == "draft"
    assert first_revise.json()["revised"] is True

    relock = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation/update",
        headers=pt_manager_headers,
    )
    assert relock.status_code == 200, relock.text
    assert relock.json()["state"] == "locked"

    second_revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert second_revise.status_code == 200, second_revise.text
    assert second_revise.json()["name"] == f"{base_name}-02"

    revisions = client.get(
        f"{BASE}/cost-estimates/{estimate_id}/revisions", headers=pt_manager_headers
    ).json()
    names = sorted(r["name"] for r in revisions)
    assert names == sorted([base_name, f"{base_name}-01"])

    revision_numbers = sorted(r["revision_number"] for r in revisions)
    assert revision_numbers == [0, 1]


def test_revisions_tab_lists_the_copy(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert revise.status_code == 200, revise.text

    revisions = client.get(
        f"{BASE}/cost-estimates/{estimate_id}/revisions", headers=pt_manager_headers
    )
    assert revisions.status_code == 200, revisions.text
    body = revisions.json()
    assert len(body) == 1
    assert body[0]["revision_number"] == 0


# ── revise: every line table copied, including the 4 PK ones ────────────────


def test_revise_copies_every_standard_line_table_onto_the_historical_copy(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    live_before = priced_standard_estimate["estimate"]

    client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )

    revisions = client.get(
        f"{BASE}/cost-estimates/{estimate_id}/revisions", headers=pt_manager_headers
    ).json()
    copy_id = revisions[0]["id"]

    copy = client.get(
        f"{BASE}/cost-estimates/{copy_id}", headers=pt_manager_headers
    ).json()

    assert copy["state"] == "cancel"
    assert copy["is_revised"] is True
    assert copy["parent_id"] == estimate_id

    assert len(copy["direct_lines"]) == len(live_before["direct_lines"])
    assert len(copy["task_lines"]) == len(live_before["task_lines"])

    # Match by the live row's own catalogue reference (direct_cost_id /
    # task_id) rather than "the first item line" — the shared tenant's
    # catalogue accumulates rows across other tests, so this fixture's own
    # line is not necessarily the only (or first) one on the build.
    live_item = next(
        line
        for line in live_before["direct_lines"]
        if line["id"] == priced_standard_estimate["direct_line_id"]
    )
    copy_item = next(
        line
        for line in copy["direct_lines"]
        if line["direct_cost_id"] == live_item["direct_cost_id"]
    )
    assert copy_item["units"] == live_item["units"]
    assert Decimal(str(copy_item["total"])) == Decimal(str(live_item["total"]))

    live_task = next(
        line
        for line in live_before["task_lines"]
        if line["id"] == priced_standard_estimate["task_line_id"]
    )
    copy_task = next(
        line for line in copy["task_lines"] if line["task_id"] == live_task["task_id"]
    )
    assert copy_task["repeat"] == live_task["repeat"]
    assert copy_task["num_of_workers"] == live_task["num_of_workers"]


def test_revise_copies_all_four_pk_line_tables_onto_the_historical_copy(
    client, make_priced_pk_estimate, pt_manager_headers
):
    """Pin: the Odoo source this module ports skips PK lines on revision —
    this port fixes that, so a PK estimate's historical copy must carry its
    own model/expense/sample/production lines too."""
    built = make_priced_pk_estimate()
    estimate_id = built["estimate"]["id"]
    live_before = built["estimate"]

    quote = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert quote.status_code == 200, quote.text

    revise = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/revise", headers=pt_manager_headers
    )
    assert revise.status_code == 200, revise.text

    revisions = client.get(
        f"{BASE}/cost-estimates/{estimate_id}/revisions", headers=pt_manager_headers
    ).json()
    copy_id = revisions[0]["id"]

    copy = client.get(
        f"{BASE}/cost-estimates/{copy_id}", headers=pt_manager_headers
    ).json()

    for key in (
        "pk_model_lines",
        "pk_expense_lines",
        "pk_sample_lines",
        "pk_production_lines",
    ):
        assert len(copy[key]) == 1, f"{key} should have been copied onto the revision"
        assert len(copy[key]) == len(live_before[key])

    assert Decimal(str(copy["pk_model_lines"][0]["sub_total"])) == Decimal(
        str(live_before["pk_model_lines"][0]["sub_total"])
    )
    assert Decimal(str(copy["pk_expense_lines"][0]["sub_total"])) == Decimal(
        str(live_before["pk_expense_lines"][0]["sub_total"])
    )
    assert Decimal(str(copy["pk_sample_lines"][0]["sub_total"])) == Decimal(
        str(live_before["pk_sample_lines"][0]["sub_total"])
    )
    assert Decimal(str(copy["pk_production_lines"][0]["sub_total"])) == Decimal(
        str(live_before["pk_production_lines"][0]["sub_total"])
    )
