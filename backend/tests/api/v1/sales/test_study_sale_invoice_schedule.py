"""Study Sale orders and their Invoice Schedule.

A Sale Order flagged ``study_sale`` carries its own billing-stage percentages,
picked from Study Radar's Invoice Schedule Config, instead of typing product
lines alone. Three rules cover it:

* The stages must never total more than 100% (checked on every line write).
* A Study Sale order needs at least one stage before it can be confirmed.
* An ordinary order (``study_sale=False``) is unaffected by any of this.
"""

from decimal import Decimal


def _create_order(client, headers, partner_id, **overrides):
    payload = {
        "partner_id": partner_id,
        "date_order": "2026-01-15",
        **overrides,
    }
    return client.post("/sales/orders", headers=headers, json=payload)


def _add_product_line(client, headers, order_id, *, price_unit="1000.00", qty="1"):
    """A line that gives the order revenue — confirming needs one regardless
    of Study Sale, the same as any other order."""
    return client.post(
        f"/sales/orders/{order_id}/lines",
        headers=headers,
        json={"description": "Study services", "qty": qty, "price_unit": price_unit},
    )


def _add_stage(client, headers, order_id, stage, percentage, **overrides):
    return client.post(
        f"/sales/orders/{order_id}/invoice-schedule-lines",
        headers=headers,
        json={
            "stage_id": str(stage.id),
            "stage_name": stage.name,
            "percentage": percentage,
            **overrides,
        },
    )


# ── Study Sale enabled, with a valid schedule ───────────────────────────────


def test_study_sale_with_a_valid_schedule_confirms(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    assert order["study_sale"] is True

    _add_product_line(client, sales_admin_headers, order["id"])
    added = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "100"
    )
    assert added.status_code == 201, added.text

    confirmed = client.post(
        f"/sales/orders/{order['id']}/confirm", headers=sales_admin_headers
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["state"] == "sale"


def test_the_invoice_schedule_lines_come_back_on_the_order(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    stage = invoice_schedule_stages[0]
    _add_stage(client, sales_admin_headers, order["id"], stage, "40")

    fetched = client.get(
        f"/sales/orders/{order['id']}", headers=sales_admin_headers
    ).json()
    assert len(fetched["invoice_schedule_lines"]) == 1
    line = fetched["invoice_schedule_lines"][0]
    assert line["stage_id"] == str(stage.id)
    assert line["stage_name"] == stage.name
    assert Decimal(line["percentage"]) == Decimal("40")


# ── Study Sale enabled, no schedule ─────────────────────────────────────────


def test_study_sale_without_a_schedule_refuses_to_confirm(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    _add_product_line(client, sales_admin_headers, order["id"])

    confirmed = client.post(
        f"/sales/orders/{order['id']}/confirm", headers=sales_admin_headers
    )
    assert confirmed.status_code == 422, confirmed.text
    assert confirmed.json()["message"] == (
        "An Invoice Schedule is required when Study Sale is enabled."
    )


def test_invoice_schedule_lines_require_study_sale_to_be_enabled(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    """An ordinary order has no billing stages to speak of."""
    order = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()
    assert order["study_sale"] is False

    added = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "50"
    )
    assert added.status_code == 422, added.text
    assert "Study Sale" in added.json()["message"]


# ── The percentage ceiling ───────────────────────────────────────────────────


def test_a_schedule_totalling_below_100_percent_is_accepted(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    first = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "30"
    )
    second = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[1], "40"
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    fetched = client.get(
        f"/sales/orders/{order['id']}", headers=sales_admin_headers
    ).json()
    total = sum(
        Decimal(line["percentage"]) for line in fetched["invoice_schedule_lines"]
    )
    assert total == Decimal("70")


def test_a_schedule_totalling_exactly_100_percent_is_accepted(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    first = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "60"
    )
    second = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[1], "40"
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text


def test_a_schedule_totalling_above_100_percent_is_refused(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    first = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "60"
    )
    assert first.status_code == 201, first.text

    second = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[1], "50"
    )
    assert second.status_code == 422, second.text
    assert "100%" in second.json()["message"]

    # Refused outright: the order still has only the first stage.
    fetched = client.get(
        f"/sales/orders/{order['id']}", headers=sales_admin_headers
    ).json()
    assert len(fetched["invoice_schedule_lines"]) == 1


def test_editing_a_line_past_100_percent_is_also_refused(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    first = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "50"
    ).json()
    _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[1], "40"
    )

    # Raising the first line to 61% would total 101% against the second's 40%.
    edited = client.patch(
        f"/sales/orders/{order['id']}/invoice-schedule-lines/{first['id']}",
        headers=sales_admin_headers,
        json={"percentage": "61"},
    )
    assert edited.status_code == 422, edited.text
    assert "100%" in edited.json()["message"]


def test_editing_a_line_without_changing_the_total_is_fine(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    """The guard compares against every *other* line, not the line's own old
    value — resaving a line unchanged must not trip on itself."""
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    first = _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[0], "60"
    ).json()
    _add_stage(
        client, sales_admin_headers, order["id"], invoice_schedule_stages[1], "40"
    )

    edited = client.patch(
        f"/sales/orders/{order['id']}/invoice-schedule-lines/{first['id']}",
        headers=sales_admin_headers,
        json={"percentage": "60"},
    )
    assert edited.status_code == 200, edited.text


# ── Submitting the whole schedule at create time ────────────────────────────


def test_a_complete_schedule_submitted_at_create_time_is_accepted(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    """The create-time payload accepts the entire schedule in one shot (the
    shape the new-order form sends when it seeds defaults from Study Radar's
    Invoice Schedule Config) — unlike the one-line-at-a-time endpoint, this
    whole set must already add up to 100%."""
    stage = invoice_schedule_stages[0]
    order = _create_order(
        client,
        sales_admin_headers,
        str(customer_partner.id),
        study_sale=True,
        invoice_schedule_lines=[
            {"stage_id": str(stage.id), "stage_name": stage.name, "percentage": "100"}
        ],
    ).json()
    assert len(order["invoice_schedule_lines"]) == 1
    assert Decimal(order["invoice_schedule_lines"][0]["percentage"]) == Decimal("100")


def test_an_incomplete_schedule_submitted_at_create_time_is_refused(
    client,
    sales_admin_headers,
    customer_partner,
    seeded_sequences,
    invoice_schedule_stages,
):
    stage = invoice_schedule_stages[0]
    response = _create_order(
        client,
        sales_admin_headers,
        str(customer_partner.id),
        study_sale=True,
        invoice_schedule_lines=[
            {"stage_id": str(stage.id), "stage_name": stage.name, "percentage": "60"}
        ],
    )
    assert response.status_code == 422, response.text
    assert "100%" in response.json()["message"]


def test_creating_with_no_schedule_lines_is_still_allowed(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    """The schedule can still be left for later, same as before this guard."""
    order = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()
    assert order["invoice_schedule_lines"] == []


# ── The picker filter ────────────────────────────────────────────────────────


def test_listing_can_be_filtered_to_study_sale_orders_only(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    """What a study's own sale-order picker relies on."""
    plain = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()
    study = _create_order(
        client, sales_admin_headers, str(customer_partner.id), study_sale=True
    ).json()

    only_study_sale = client.get(
        "/sales/orders?study_sale=true", headers=sales_admin_headers
    ).json()
    ids = {row["id"] for row in only_study_sale["items"]}
    assert study["id"] in ids
    assert plain["id"] not in ids

    only_plain = client.get(
        "/sales/orders?study_sale=false", headers=sales_admin_headers
    ).json()
    ids = {row["id"] for row in only_plain["items"]}
    assert plain["id"] in ids
    assert study["id"] not in ids


# ── Ordinary orders are unaffected ──────────────────────────────────────────


def test_an_ordinary_order_confirms_with_no_invoice_schedule_at_all(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()
    assert order["study_sale"] is False
    assert order["invoice_schedule_lines"] == []

    _add_product_line(client, sales_admin_headers, order["id"])
    confirmed = client.post(
        f"/sales/orders/{order['id']}/confirm", headers=sales_admin_headers
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["state"] == "sale"


def test_study_sale_defaults_to_false(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    order = _create_order(client, sales_admin_headers, str(customer_partner.id)).json()
    assert order["study_sale"] is False
