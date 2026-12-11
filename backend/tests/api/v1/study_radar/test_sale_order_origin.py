"""A study originates from a confirmed sale order.

Two facts come from the order rather than being typed in:

* **The client.** The legacy model made ``partner_id`` a computed stored field
  (``item.partner_id = item.order_id.partner_id``) so a study and its order
  could never name different customers.
* **The agreed value.** ``base_study_value`` comes from the order's total.

The legacy field was ``required=True`` but its *state* was never checked, so a
study could be built on a draft quotation whose value then changed underneath
it — and the study's recognised revenue changed with it, with nothing to explain
why. That is the gap these tests close.
"""

from decimal import Decimal

from .conftest import history


def _create(client, headers, **overrides):
    payload = {"title": "Order-derived study", **overrides}
    return client.post("/study_radar/studies", headers=headers, json=payload)


# ── Attaching an order ────────────────────────────────────────────────────────


def test_the_client_comes_from_the_order(
    client, seeded_config, sr_admin_headers, sale_order_id, sponsor_partner
):
    """Not typed in. The two could otherwise name different customers and
    nothing would notice."""
    response = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    assert response.status_code == 201, response.text

    study = response.json()
    assert study["sale_order_id"] == sale_order_id
    assert study["client_id"] == str(sponsor_partner.id)


def test_the_base_value_comes_from_the_order_total(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    financials = study["financials"]
    assert Decimal(financials["base_study_value"]) == Decimal("125000.00")
    # The invariant holds: no change orders yet, so the total is the base.
    assert Decimal(financials["study_value"]) == Decimal("125000.00")


def test_the_sponsor_defaults_to_the_client(
    client, seeded_config, sr_admin_headers, sale_order_id, sponsor_partner
):
    """Defaulted, not forced: the two differ when work is placed through an
    agent, and the sponsor stays separately editable."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    assert study["sponsor_id"] == str(sponsor_partner.id)


def test_an_explicit_sponsor_is_left_alone(
    client,
    seeded_config,
    sr_admin_headers,
    sale_order_id,
    other_partner,
    sponsor_partner,
):
    """Work placed through an agent: the client is the order's customer, the
    sponsor is somebody else."""
    study = _create(
        client,
        sr_admin_headers,
        sale_order_id=sale_order_id,
        sponsor_id=str(other_partner.id),
    ).json()
    assert study["sponsor_id"] == str(other_partner.id)
    assert study["client_id"] == str(sponsor_partner.id)


# ── Refusals ──────────────────────────────────────────────────────────────────


def test_an_unconfirmed_order_is_refused(
    client, seeded_config, sr_admin_headers, draft_sale_order_id
):
    """The named gap. A draft quotation's value and even its customer can still
    change, so a study derived from one would be derived from a guess."""
    response = _create(client, sr_admin_headers, sale_order_id=draft_sale_order_id)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "sales.order_not_confirmed"
    assert response.json()["details"]["state"] == "draft"


def test_an_explicit_client_overrides_the_orders(
    client, seeded_config, sr_admin_headers, sale_order_id, other_partner
):
    """The derivation is a default, not a lock.

    Work is placed through an agent or a parent company often enough that
    refusing this would mean the system could not describe an arrangement the
    business routinely has -- and a rule with no override is one people work
    around by not attaching the order at all, which loses the link entirely.
    """
    response = _create(
        client,
        sr_admin_headers,
        sale_order_id=sale_order_id,
        client_id=str(other_partner.id),
    )
    assert response.status_code == 201, response.text

    study = response.json()
    assert study["client_id"] == str(other_partner.id)
    # The order is still attached, and its value still derived.
    assert study["sale_order_id"] == sale_order_id
    assert Decimal(study["financials"]["base_study_value"]) == Decimal("125000.00")


def test_naming_the_same_client_as_the_order_is_fine(
    client, seeded_config, sr_admin_headers, sale_order_id, sponsor_partner
):
    """Redundant, not contradictory — a caller echoing what they read back
    should not be punished for it."""
    response = _create(
        client,
        sr_admin_headers,
        sale_order_id=sale_order_id,
        client_id=str(sponsor_partner.id),
    )
    assert response.status_code == 201, response.text
    assert response.json()["client_id"] == str(sponsor_partner.id)


def test_an_order_from_another_company_is_not_found(
    client, seeded_config, sr_admin_headers
):
    import uuid

    response = _create(client, sr_admin_headers, sale_order_id=str(uuid.uuid4()))
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "sales.order_not_found"


# ── A study without an order ──────────────────────────────────────────────────


def test_a_study_can_still_start_as_an_enquiry(client, seeded_config, sr_admin_headers):
    """The legacy field was `required=True`, which made an enquiry unrecordable
    until sales had raised a quotation. Here the order is required to *progress*
    — the `new -> negotiation` transition checks for one — not to exist.
    """
    response = _create(client, sr_admin_headers)
    assert response.status_code == 201, response.text
    assert response.json()["sale_order_id"] is None
    assert response.json()["state"] == "new"


def test_an_enquiry_can_still_name_its_client(
    client, seeded_config, sr_admin_headers, other_partner
):
    """With no order there is nothing to derive from, so the field is the
    caller's to set."""
    response = _create(client, sr_admin_headers, client_id=str(other_partner.id))
    assert response.status_code == 201, response.text
    assert response.json()["client_id"] == str(other_partner.id)


# ── Attaching later ───────────────────────────────────────────────────────────


def test_attaching_an_order_afterwards_derives_the_same_things(
    client, seeded_config, sr_admin_headers, sale_order_id, sponsor_partner
):
    """An enquiry that becomes a quotation. The derivation is the same whether
    the order arrives with the study or after it."""
    study = _create(client, sr_admin_headers).json()
    assert study["client_id"] is None

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": sale_order_id},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["client_id"] == str(sponsor_partner.id)
    assert Decimal(updated.json()["financials"]["base_study_value"]) == Decimal(
        "125000.00"
    )


def test_attaching_an_unconfirmed_order_afterwards_is_refused(
    client, seeded_config, sr_admin_headers, draft_sale_order_id
):
    study = _create(client, sr_admin_headers).json()
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": draft_sale_order_id},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "sales.order_not_confirmed"


def test_attaching_an_order_is_recorded(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The client and the value both moved. A reader should not have to know
    which came from the caller and which from the order."""
    study = _create(client, sr_admin_headers).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": sale_order_id},
    )

    text = history(client, sr_admin_headers, study["id"])
    # The link and the client are tracked columns; the value lives on a
    # satellite table and is posted to the same thread by the service. A reader
    # sees one account of the change, not two.
    assert "sale_order_id" in text
    assert "client_id" in text
    assert "base_study_value" in text


def test_the_derived_value_still_feeds_the_billing_schedule(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """End to end: the order's total becomes the study's value, and the billing
    stages are percentages of it."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    assert containers.status_code == 200, containers.text
    assert sum(Decimal(c["amount_to_invoice"]) for c in containers.json()) == Decimal(
        "125000.00"
    )


# ── Editable afterwards ───────────────────────────────────────────────────────


def test_the_client_can_be_changed_after_the_order_is_attached(
    client,
    seeded_config,
    sr_admin_headers,
    sale_order_id,
    other_partner,
    sponsor_partner,
):
    """Derived on attach, and editable thereafter like any other field.

    Billing arrangements change without the order changing, and a study nobody
    can correct is one that stops being trusted.
    """
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    assert study["client_id"] == str(sponsor_partner.id)

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"client_id": str(other_partner.id)},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["client_id"] == str(other_partner.id)
    assert updated.json()["sale_order_id"] == sale_order_id


def test_changing_the_client_is_recorded(
    client, seeded_config, sr_admin_headers, sale_order_id, other_partner
):
    """An override against the order is exactly the change worth being able to
    find later."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"client_id": str(other_partner.id)},
    )

    assert "client_id" in history(client, sr_admin_headers, study["id"])


def test_the_base_value_can_be_corrected_by_hand(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The order sets it; it does not own it. A study whose agreed value cannot
    be corrected is one people keep in a spreadsheet instead."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "130000.00"}},
    )
    assert updated.status_code == 200, updated.text
    financials = updated.json()["financials"]
    assert Decimal(financials["base_study_value"]) == Decimal("130000.00")
    # The invariant still holds after a hand correction.
    assert Decimal(financials["study_value"]) == Decimal(
        financials["base_study_value"]
    ) + Decimal(financials["change_order_value"])


def test_a_resync_pulls_the_order_value_back(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The way back from a hand correction, and audited because it restates a
    number finance may already have reported."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "1.00"}},
    )

    resynced = client.post(
        f"/study_radar/studies/{study['id']}/resync-base-value",
        headers=sr_admin_headers,
        json={"reason": "Corrected back to the agreed order total."},
    )
    assert resynced.status_code == 200, resynced.text
    assert Decimal(resynced.json()["financials"]["base_study_value"]) == Decimal(
        "125000.00"
    )


# ── Changing the order ────────────────────────────────────────────────────────


def test_swapping_the_order_re_derives_the_client_and_the_value(
    client,
    seeded_config,
    sr_admin_headers,
    sale_order_id,
    second_sale_order_id,
    other_partner,
):
    """The wrong order gets attached -- two studies quoted together, a
    renumbered quotation. Swapping it derives from the new order exactly as
    attaching it would have."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": second_sale_order_id},
    )
    assert updated.status_code == 200, updated.text

    body = updated.json()
    assert body["sale_order_id"] == second_sale_order_id
    assert body["client_id"] == str(other_partner.id)
    assert Decimal(body["financials"]["base_study_value"]) == Decimal("80000.00")


def test_swapping_the_order_is_recorded_on_both_sides(
    client, seeded_config, sr_admin_headers, sale_order_id, second_sale_order_id
):
    """The link moved and the agreed value moved with it. A reader looking for
    why the value changed should find the order swap next to it."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": second_sale_order_id},
    )

    text = history(client, sr_admin_headers, study["id"])
    assert "sale_order_id" in text
    assert "client_id" in text
    assert "base_study_value" in text


def test_swapping_onto_an_unconfirmed_order_is_refused(
    client, seeded_config, sr_admin_headers, sale_order_id, draft_sale_order_id
):
    """The same rule as attaching. A swap is not a way in through the back."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": draft_sale_order_id},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "sales.order_not_confirmed"
    # Refused outright: the study keeps the order it had.
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).json()["sale_order_id"]
        == sale_order_id
    )


def test_an_explicit_client_survives_a_swap(
    client,
    seeded_config,
    sr_admin_headers,
    sale_order_id,
    second_sale_order_id,
    sponsor_partner,
):
    """Naming the client in the same request still wins, as it does on attach --
    otherwise correcting the order would silently undo the billing arrangement.
    """
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={
            "sale_order_id": second_sale_order_id,
            "client_id": str(sponsor_partner.id),
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["client_id"] == str(sponsor_partner.id)
    assert updated.json()["sale_order_id"] == second_sale_order_id


# ── Detaching ─────────────────────────────────────────────────────────────────


def test_the_order_can_be_detached(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """A link that can only ever be replaced, never removed, leaves a
    mis-attachment on the record with no way back."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": None},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["sale_order_id"] is None


def test_detaching_leaves_the_agreed_figures_alone(
    client, seeded_config, sr_admin_headers, sale_order_id, sponsor_partner
):
    """The client and the value are the facts as last agreed, and finance may
    already have invoiced against them. Unlinking must not quietly destroy
    numbers nobody asked to touch -- both stay editable in their own right."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": None},
    ).json()

    assert updated["client_id"] == str(sponsor_partner.id)
    assert Decimal(updated["financials"]["base_study_value"]) == Decimal("125000.00")


def test_detaching_is_recorded(client, seeded_config, sr_admin_headers, sale_order_id):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": None},
    )

    assert "sale_order_id" in history(client, sr_admin_headers, study["id"])


def test_detaching_an_order_that_is_not_there_is_a_no_op(
    client, seeded_config, sr_admin_headers
):
    """Not an error -- a caller clearing a field that is already clear got what
    they asked for -- but it must not manufacture history either."""
    study = _create(client, sr_admin_headers).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"sale_order_id": None},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["sale_order_id"] is None

    assert "sale_order_id" not in history(client, sr_admin_headers, study["id"])


def test_not_sending_the_order_leaves_it_attached(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The distinction the fix turns on: `exclude_unset` makes "not sent" and
    "sent as null" different requests, and only the second one detaches."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id).json()

    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Renamed, order untouched"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["sale_order_id"] == sale_order_id
