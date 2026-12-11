"""Create → Build Costing → edit lines → totals → header-edit restrictions →
delete, for a STANDARD (non-PK) Cost Estimate.
"""

from __future__ import annotations

import re
from decimal import Decimal

from .conftest import (
    DIRECT_COST_VALUE,
    DIRECT_LINE_UNITS,
    EXPECTED_MARGIN_VALUE,
    EXPECTED_NET_TOTAL_NO_ADJ,
    EXPECTED_SUB_TOTAL,
    EXPECTED_TOTAL_DIRECTS,
    EXPECTED_TOTAL_LABOUR,
    MAN_HOUR_RATE,
    TASK_HOUR_PER_REPEAT,
    TASK_NUM_WORKERS,
    TASK_REPEAT,
)

BASE = "/pt_costing"
NUMBER_RE = re.compile(r"^EST/\d{5}$")


# ── Create ───────────────────────────────────────────────────────────────────


def test_create_draws_an_est_number_and_links_a_fresh_service_product(
    client,
    db,
    seeded_pt_costing_config,
    pt_user_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    response = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_user_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    )
    assert response.status_code == 201, response.text
    estimate = response.json()

    assert NUMBER_RE.match(estimate["name"]), estimate["name"]
    assert estimate["unrevisioned_name"] == estimate["name"]
    assert estimate["state"] == "draft"
    assert estimate["rel_product_id"] is not None
    assert estimate["rel_product_id"] != str(quotation_product_id)

    from api.v1.products.models import ProductTemplate, ProductVariant

    variant = (
        db.query(ProductVariant)
        .filter(ProductVariant.id == estimate["rel_product_id"])
        .first()
    )
    assert variant is not None
    template = (
        db.query(ProductTemplate)
        .filter(ProductTemplate.id == variant.product_tmpl_id)
        .first()
    )
    assert template is not None
    assert template.type.value == "service" or template.type == "service"
    assert template.purchase_ok is False
    assert template.sale_ok is False


def test_two_estimates_in_a_row_draw_distinct_numbers(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    standard_cost_type,
    make_quotation_product,
):
    numbers = []
    for _ in range(2):
        quotation_product_id = make_quotation_product()
        response = client.post(
            f"{BASE}/cost-estimates",
            headers=pt_user_headers,
            json={
                "cost_type_id": str(standard_cost_type.id),
                "quotation_product_id": str(quotation_product_id),
            },
        )
        assert response.status_code == 201, response.text
        numbers.append(response.json()["name"])
    assert len(set(numbers)) == 2, numbers


def test_create_rejects_a_quotation_product_not_flagged_for_quotation_use(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    standard_cost_type,
    make_purchasable_product,
):
    not_flagged = make_purchasable_product()
    response = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_user_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(not_flagged),
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "estimate.product_not_quotable"


def test_create_requires_a_real_cost_type(
    client, seeded_pt_costing_config, pt_user_headers, make_quotation_product
):
    quotation_product_id = make_quotation_product()
    response = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_user_headers,
        json={
            "cost_type_id": "00000000-0000-0000-0000-000000000000",
            "quotation_product_id": str(quotation_product_id),
        },
    )
    assert response.status_code == 404, response.text


# ── Build Costing ────────────────────────────────────────────────────────────


def test_build_costing_is_a_one_shot(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    response = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/build", headers=pt_manager_headers
    )
    assert response.status_code == 422, response.text


def test_pk_estimate_build_creates_zero_lines_and_just_flags_is_generated(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    pk_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    created = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(pk_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    )
    assert created.status_code == 201, created.text
    estimate_id = created.json()["id"]

    built = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/build", headers=pt_manager_headers
    )
    assert built.status_code == 200, built.text
    body = built.json()
    assert body["is_generated"] is True
    assert body["direct_lines"] == []
    assert body["task_lines"] == []


def test_build_costing_structure_matches_fixed_cost_kind_and_phase_order(
    client,
    db,
    fresh_pt_company,
    make_pt_headers,
    make_quotation_product,
    make_purchasable_product,
    make_task_phase,
    make_cost_task,
    make_direct_cost,
):
    """A dedicated, empty-catalogue tenant — build_costing picks up EVERY
    ``is_default=True`` catalogue row for the company, so a test asserting
    exact section order cannot share the module's own tenant (every other
    test in this suite adds catalogue rows to it)."""
    headers = make_pt_headers(fresh_pt_company, "Manager")

    from api.v1.pt_costing.models import CostType

    cost_type = CostType(
        company_id=fresh_pt_company.id, name="Structure Test Type", is_pk=False
    )
    db.add(cost_type)
    db.commit()
    db.refresh(cost_type)

    # Direct costs: one "service" item and one "animal" item, plus a
    # non-default row that must be excluded entirely.
    service_product = make_purchasable_product(company=fresh_pt_company)
    animal_product = make_purchasable_product(company=fresh_pt_company)
    excluded_product = make_purchasable_product(company=fresh_pt_company)
    make_direct_cost(
        product_id=service_product,
        cost_kind="service",
        description="Zeta Service Item",
        is_default=True,
        company=fresh_pt_company,
    )
    make_direct_cost(
        product_id=animal_product,
        cost_kind="animal",
        description="Animal Item",
        is_default=True,
        company=fresh_pt_company,
    )
    make_direct_cost(
        product_id=excluded_product,
        cost_kind="consumable",
        description="Excluded Non-Default Item",
        is_default=False,
        company=fresh_pt_company,
    )
    # A second "service" item, alphabetically before the first, to pin the
    # within-kind ordering (by description).
    second_service_product = make_purchasable_product(company=fresh_pt_company)
    make_direct_cost(
        product_id=second_service_product,
        cost_kind="service",
        description="Alpha Service Item",
        is_default=True,
        company=fresh_pt_company,
    )

    # Phases: "B Phase" and "A Phase" — build must order them alphabetically
    # (A before B), not by creation order.
    phase_b = make_task_phase(name="B Phase", company=fresh_pt_company)
    phase_a = make_task_phase(name="A Phase", company=fresh_pt_company)
    make_cost_task(
        phase_id=phase_b.id, name="B Task", is_default=True, company=fresh_pt_company
    )
    make_cost_task(
        phase_id=phase_a.id, name="A Task", is_default=True, company=fresh_pt_company
    )
    # A non-default task must be excluded.
    make_cost_task(
        phase_id=phase_a.id,
        name="Excluded Task",
        is_default=False,
        company=fresh_pt_company,
    )

    quotation_product_id = make_quotation_product(company=fresh_pt_company)
    created = client.post(
        f"{BASE}/cost-estimates",
        headers=headers,
        json={
            "cost_type_id": str(cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    )
    assert created.status_code == 201, created.text
    estimate_id = created.json()["id"]

    built = client.post(f"{BASE}/cost-estimates/{estimate_id}/build", headers=headers)
    assert built.status_code == 200, built.text
    body = built.json()

    direct_names = [
        (line["display_type"], line["name"] if line["display_type"] else None)
        for line in body["direct_lines"]
    ]
    # Fixed cost_kind order: animal, consumable, courier, product, service,
    # study. Only "animal" and "service" have rows here, so: an Animal
    # section + its one item, then a Service section + its two items
    # (alphabetical by description).
    assert [d for d, _ in direct_names] == [
        "section",
        None,
        "section",
        None,
        None,
    ], body["direct_lines"]
    assert direct_names[0][1] == "Animal"
    assert direct_names[2][1] == "Service"
    # Within the Service section: "Alpha Service Item" sorts before "Zeta
    # Service Item" (ordered by DirectCost.description).
    alpha_seq = next(
        line["sequence"]
        for line in body["direct_lines"]
        if line["description"] == "Alpha Service Item"
    )
    zeta_seq = next(
        line["sequence"]
        for line in body["direct_lines"]
        if line["description"] == "Zeta Service Item"
    )
    assert alpha_seq < zeta_seq

    for line in body["direct_lines"]:
        if line["direct_cost_id"] is not None:
            assert line["description"] != "Excluded Non-Default Item"

    task_names = [
        (line["display_type"], line["name"] if line["display_type"] else None)
        for line in body["task_lines"]
    ]
    assert [d for d, _ in task_names] == ["section", None, "section", None], body[
        "task_lines"
    ]
    assert task_names[0][1] == "A Phase"
    assert task_names[2][1] == "B Phase"

    excluded_task_names = {
        line["name"] for line in body["task_lines"] if line["display_type"] is None
    }
    assert "Excluded Task" not in excluded_task_names


# ── Line editing + totals (compute_totals formulas, pinned by hand) ────────


def test_totals_match_the_documented_formulas(client, priced_standard_estimate):
    totals = priced_standard_estimate["estimate"]["totals"]
    assert Decimal(str(totals["total_directs"])) == EXPECTED_TOTAL_DIRECTS
    assert Decimal(str(totals["total_labour"])) == EXPECTED_TOTAL_LABOUR
    assert Decimal(str(totals["sub_total"])) == EXPECTED_SUB_TOTAL
    assert Decimal(str(totals["margin_value"])) == EXPECTED_MARGIN_VALUE
    assert Decimal(str(totals["adjustment"])) == Decimal("0")
    assert Decimal(str(totals["net_total"])) == EXPECTED_NET_TOTAL_NO_ADJ
    assert totals["study_subtotal"] is None
    assert totals["study_total_cost"] is None


def test_direct_line_total_is_catalogue_cost_times_units(
    client, priced_standard_estimate
):
    direct_lines = priced_standard_estimate["estimate"]["direct_lines"]
    item = next(
        line
        for line in direct_lines
        if line["id"] == priced_standard_estimate["direct_line_id"]
    )
    assert Decimal(str(item["cost"])) == DIRECT_COST_VALUE
    assert item["units"] == DIRECT_LINE_UNITS
    assert Decimal(str(item["total"])) == DIRECT_COST_VALUE * DIRECT_LINE_UNITS


def test_task_line_total_is_rate_times_hours_times_workers(
    client, priced_standard_estimate
):
    task_lines = priced_standard_estimate["estimate"]["task_lines"]
    item = next(
        line
        for line in task_lines
        if line["id"] == priced_standard_estimate["task_line_id"]
    )
    assert item["repeat"] == TASK_REPEAT
    assert Decimal(str(item["hour_per_repeat"])) == TASK_HOUR_PER_REPEAT
    assert item["num_of_workers"] == TASK_NUM_WORKERS
    assert Decimal(str(item["total_hours"])) == TASK_REPEAT * TASK_HOUR_PER_REPEAT
    assert (
        Decimal(str(item["total_cost"]))
        == MAN_HOUR_RATE * (TASK_REPEAT * TASK_HOUR_PER_REPEAT) * TASK_NUM_WORKERS
    )


def test_task_line_total_cost_is_zero_if_any_factor_is_missing(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    task_line_id = priced_standard_estimate["task_line_id"]

    # Clear num_of_workers alone — the documented rule is "0 if any factor is
    # missing", not just when every factor is.
    response = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}/task-lines/{task_line_id}",
        headers=pt_manager_headers,
        json={"num_of_workers": None},
    )
    assert response.status_code == 200, response.text
    assert Decimal(str(response.json()["total_cost"])) == Decimal("0")


def test_lines_are_only_editable_while_draft(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    direct_line_id = priced_standard_estimate["direct_line_id"]

    quote = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert quote.status_code == 200, quote.text
    assert quote.json()["state"] == "locked"

    locked_patch = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}/direct-lines/{direct_line_id}",
        headers=pt_manager_headers,
        json={"units": 1},
    )
    assert locked_patch.status_code == 422, locked_patch.text
    assert locked_patch.json()["code"] == "estimate.locked"


# ── Header-field edit restrictions once locked ──────────────────────────────


def test_header_fields_are_draft_only(
    client, priced_standard_estimate, pt_manager_headers, make_partner
):
    estimate_id = priced_standard_estimate["estimate"]["id"]
    quote = client.post(
        f"{BASE}/cost-estimates/{estimate_id}/quotation", headers=pt_manager_headers
    )
    assert quote.status_code == 200, quote.text

    for field, value in (
        ("description", "New description"),
        ("comments", "New comments"),
        ("partner_id", str(make_partner().id)),
    ):
        response = client.patch(
            f"{BASE}/cost-estimates/{estimate_id}",
            headers=pt_manager_headers,
            json={field: value},
        )
        assert response.status_code == 422, (field, response.text)
        assert response.json()["code"] == "estimate.locked"


def test_header_fields_are_editable_while_draft(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_user_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    ).json()

    response = client.patch(
        f"{BASE}/cost-estimates/{estimate['id']}",
        headers=pt_user_headers,
        json={"description": "A fresh description", "comments": "Some notes"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"] == "A fresh description"
    assert response.json()["comments"] == "Some notes"


# ── man_hour_rate: visibility masking + configure-only edit ────────────────


def test_man_hour_rate_is_masked_for_a_plain_user_visible_to_manager(
    client, priced_standard_estimate, pt_user_headers, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]

    as_user = client.get(
        f"{BASE}/cost-estimates/{estimate_id}", headers=pt_user_headers
    )
    assert as_user.status_code == 200, as_user.text
    assert as_user.json()["man_hour_rate"] is None

    as_manager = client.get(
        f"{BASE}/cost-estimates/{estimate_id}", headers=pt_manager_headers
    )
    assert as_manager.status_code == 200, as_manager.text
    assert Decimal(str(as_manager.json()["man_hour_rate"])) == MAN_HOUR_RATE


def test_man_hour_rate_edit_requires_configure(
    client, priced_standard_estimate, pt_user_headers, pt_manager_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]

    denied = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_user_headers,
        json={"man_hour_rate": "99"},
    )
    assert denied.status_code == 403, denied.text

    allowed = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_manager_headers,
        json={"man_hour_rate": "99"},
    )
    assert allowed.status_code == 200, allowed.text
    assert Decimal(str(allowed.json()["man_hour_rate"])) == Decimal("99")


# ── adj_percentage: Super User only ─────────────────────────────────────────


def test_adj_percentage_edit_requires_super_user_manager_is_denied(
    client, priced_standard_estimate, pt_manager_headers, pt_super_user_headers
):
    estimate_id = priced_standard_estimate["estimate"]["id"]

    denied = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_manager_headers,
        json={"adj_percentage": "5"},
    )
    assert denied.status_code == 403, denied.text

    allowed = client.patch(
        f"{BASE}/cost-estimates/{estimate_id}",
        headers=pt_super_user_headers,
        json={"adj_percentage": "5"},
    )
    assert allowed.status_code == 200, allowed.text
    body = allowed.json()
    assert Decimal(str(body["adj_percentage"])) == Decimal("5")

    expected_adjustment = EXPECTED_SUB_TOTAL * Decimal("5") / 100
    expected_net_total = (
        EXPECTED_SUB_TOTAL + EXPECTED_MARGIN_VALUE + expected_adjustment
    )
    assert Decimal(str(body["totals"]["adjustment"])) == expected_adjustment
    assert Decimal(str(body["totals"]["net_total"])) == expected_net_total


# ── Optimistic lock ──────────────────────────────────────────────────────────


def test_update_rejects_a_stale_expected_version(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate = priced_standard_estimate["estimate"]
    response = client.patch(
        f"{BASE}/cost-estimates/{estimate['id']}",
        headers=pt_manager_headers,
        json={"description": "x", "expected_version": estimate["version"] + 1},
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "estimate.version_conflict"


def test_update_accepts_a_correct_expected_version(
    client, priced_standard_estimate, pt_manager_headers
):
    estimate = priced_standard_estimate["estimate"]
    response = client.patch(
        f"{BASE}/cost-estimates/{estimate['id']}",
        headers=pt_manager_headers,
        json={"description": "y", "expected_version": estimate["version"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == estimate["version"] + 1


# ── Delete / bulk-delete ─────────────────────────────────────────────────────


def test_delete_requires_delete_not_just_update(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    ).json()

    denied = client.delete(
        f"{BASE}/cost-estimates/{estimate['id']}", headers=pt_user_headers
    )
    assert denied.status_code == 403, denied.text

    allowed = client.delete(
        f"{BASE}/cost-estimates/{estimate['id']}", headers=pt_manager_headers
    )
    assert allowed.status_code == 204, allowed.text


def test_delete_also_removes_the_linked_service_product(
    client,
    db,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    ).json()
    rel_product_id = estimate["rel_product_id"]
    assert rel_product_id is not None

    from api.v1.products.models import ProductTemplate, ProductVariant

    variant = (
        db.query(ProductVariant).filter(ProductVariant.id == rel_product_id).first()
    )
    template_id = variant.product_tmpl_id

    deleted = client.delete(
        f"{BASE}/cost-estimates/{estimate['id']}", headers=pt_manager_headers
    )
    assert deleted.status_code == 204, deleted.text

    db.expire_all()
    assert (
        db.query(ProductTemplate).filter(ProductTemplate.id == template_id).first()
        is None
    )
    assert (
        db.query(ProductVariant).filter(ProductVariant.id == rel_product_id).first()
        is None
    )


def test_bulk_delete_requires_delete_not_just_update(
    client,
    seeded_pt_costing_config,
    pt_user_headers,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    ).json()

    denied = client.post(
        f"{BASE}/cost-estimates/bulk-delete",
        headers=pt_user_headers,
        json={"ids": [estimate["id"]]},
    )
    assert denied.status_code == 403, denied.text


def test_bulk_delete_removes_every_selected_row(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    ids = []
    for _ in range(2):
        quotation_product_id = make_quotation_product()
        estimate = client.post(
            f"{BASE}/cost-estimates",
            headers=pt_manager_headers,
            json={
                "cost_type_id": str(standard_cost_type.id),
                "quotation_product_id": str(quotation_product_id),
            },
        ).json()
        ids.append(estimate["id"])

    response = client.post(
        f"{BASE}/cost-estimates/bulk-delete",
        headers=pt_manager_headers,
        json={"ids": ids},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": 2}

    for estimate_id in ids:
        assert (
            client.get(
                f"{BASE}/cost-estimates/{estimate_id}", headers=pt_manager_headers
            ).status_code
            == 404
        )


def test_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client,
    seeded_pt_costing_config,
    pt_manager_headers,
    standard_cost_type,
    make_quotation_product,
):
    quotation_product_id = make_quotation_product()
    estimate = client.post(
        f"{BASE}/cost-estimates",
        headers=pt_manager_headers,
        json={
            "cost_type_id": str(standard_cost_type.id),
            "quotation_product_id": str(quotation_product_id),
        },
    ).json()

    response = client.post(
        f"{BASE}/cost-estimates/bulk-delete",
        headers=pt_manager_headers,
        json={"ids": [estimate["id"], "00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 404, response.text

    assert (
        client.get(
            f"{BASE}/cost-estimates/{estimate['id']}", headers=pt_manager_headers
        ).status_code
        == 200
    )
