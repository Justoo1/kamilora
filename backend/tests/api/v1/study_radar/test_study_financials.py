"""The money on a study, and what is deliberately not stored on it.

Spec 5.3's third defect is that the legacy system cached recognised and
invoiced revenue, and the cache did not depend on the dates that bucket them —
so editing a date left the totals wrong. The fix is structural: those figures
have no column at all. These tests pin that, and pin the one total that IS
stored staying consistent with its parts.
"""

from decimal import Decimal

from .conftest import history


def _create(client, headers, **overrides):
    payload = {"title": "Costed study", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_new_study_starts_at_zero(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    assert study["financials"]["study_value"] == "0.00"
    assert study["financials"]["currency"] == "USD"


def test_setting_the_base_value_updates_the_total(
    client, seeded_config, sr_admin_headers
):
    """`study_value = base + change orders` is a database CHECK. Without the
    service keeping it in step, a caller editing the base would get an opaque
    constraint violation instead of the total they asked for."""
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "125000.00"}},
    )
    assert updated.status_code == 200, updated.text
    financials = updated.json()["financials"]
    assert Decimal(financials["base_study_value"]) == Decimal("125000.00")
    assert Decimal(financials["study_value"]) == Decimal("125000.00")


def test_the_total_stays_equal_to_its_parts(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "80000.00"}},
    ).json()["financials"]

    assert Decimal(updated["study_value"]) == Decimal(
        updated["base_study_value"]
    ) + Decimal(updated["change_order_value"])


def test_changing_the_base_value_is_audited(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "42000.00"}},
    )
    # The financials row is a satellite with no thread of its own, so the
    # service posts its changes to the study's -- which is where a reader
    # looking for "why did this study's value move" goes.
    text = history(client, sr_admin_headers, study["id"])
    assert "base_study_value" in text
    # The derived total is recorded too, so the history explains the number a
    # reader will see rather than only the input that moved it.
    assert "study_value" in text


def test_revenue_figures_are_not_stored_on_the_study(
    client, seeded_config, sr_admin_headers
):
    """Spec 5.3, defect 3. Recognised, invoiced and variance are computed on
    read; the only place they are ever persisted is the recognition snapshot a
    report run writes. A column here would be the bug returning."""
    study = _create(client, sr_admin_headers)
    financials = study["financials"]
    for absent in ("revenue_recognized", "revenue_invoiced", "revenue_variance"):
        assert absent not in financials


def test_a_negative_base_value_is_rejected(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "-1.00"}},
    )
    assert response.status_code == 422, response.text


def test_money_keeps_two_decimal_places(client, seeded_config, sr_admin_headers):
    """Numeric(16,2) end to end, and serialised as a string so it does not
    become a float on the way to the browser."""
    study = _create(client, sr_admin_headers)
    financials = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "1234.50"}},
    ).json()["financials"]
    assert financials["base_study_value"] == "1234.50"
    assert isinstance(financials["base_study_value"], str)
