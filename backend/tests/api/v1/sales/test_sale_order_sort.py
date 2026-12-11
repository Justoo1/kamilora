"""Sorting the sale orders list by a selected field."""


def _create_order(client, headers, partner_id, **overrides):
    payload = {"partner_id": partner_id, "date_order": "2026-02-01", **overrides}
    r = client.post("/sales/orders", headers=headers, json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_sort_by_client_reference_ascending_and_descending(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    for ref in ("Sort Probe Charlie", "Sort Probe Alpha", "Sort Probe Bravo"):
        _create_order(
            client, sales_admin_headers, str(customer_partner.id), client_reference=ref
        )

    def refs(sort: str) -> list[str]:
        items = client.get(
            f"/sales/orders?partner_id={customer_partner.id}&sort={sort}&size=50",
            headers=sales_admin_headers,
        ).json()["items"]
        return [
            r["client_reference"]
            for r in items
            if r["client_reference"] and r["client_reference"].startswith("Sort Probe")
        ]

    assert refs("client_reference") == [
        "Sort Probe Alpha",
        "Sort Probe Bravo",
        "Sort Probe Charlie",
    ]
    assert refs("-client_reference") == [
        "Sort Probe Charlie",
        "Sort Probe Bravo",
        "Sort Probe Alpha",
    ]


def test_an_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, sales_admin_headers, customer_partner, seeded_sequences
):
    _create_order(client, sales_admin_headers, str(customer_partner.id))
    response = client.get(
        "/sales/orders?sort=not_a_real_column", headers=sales_admin_headers
    )
    assert response.status_code == 200, response.text
