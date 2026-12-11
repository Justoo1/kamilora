"""The substance registers and the chain of custody, over HTTP.

The legacy ``substance_tracker`` module is four near-identical entities with
four near-identical screens. These tests cover the one set of endpoints that
replaces them, and name the legacy defect each guarantee closes.
"""

import re
from decimal import Decimal

import pytest

OUT = "2026-05-04T09:00:00Z"
BACK = "2026-05-04T11:00:00Z"


def _ref(client, headers, domain, code):
    rows = client.get(
        f"/substance_tracker/reference-values?domain={domain}", headers=headers
    ).json()
    return next(r for r in rows if r["code"] == code)["id"]


def _create(client, headers, **overrides):
    payload = {
        "kind": "reagent",
        "name": "Sodium chloride",
        "amount_received": "100.0000",
        **overrides,
    }
    response = client.post(
        "/substance_tracker/substances", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _controlled(client, headers, **overrides):
    return _create(
        client,
        headers,
        kind="controlled",
        name=None,
        name_ref_id=_ref(client, headers, "controlled_substance_name", "ketamine"),
        dea_schedule="iii",
        **overrides,
    )


def _history(client, headers, substance_id) -> str:
    """A substance's Chatter thread, flattened to one searchable string.

    ``Substance`` is registered under ``app_name="substance_tracker"``, so
    reading its thread needs only this module's own ``read``.
    """
    response = client.get(
        f"/chatter/st_substance/{substance_id}/messages?limit=200", headers=headers
    )
    assert response.status_code == 200, response.text
    parts: list[str] = []
    for message in response.json():
        if message.get("body"):
            parts.append(message["body"])
        for value in message.get("tracking_values") or []:
            parts.append(
                f"{value['field_name']}: {value.get('old_value')}"
                f" -> {value.get('new_value')}"
            )
    return "\n".join(parts)


def _checkout(client, headers, substance_id, **overrides):
    payload = {"datetime_out": OUT, "starting_weight": "50.0000", **overrides}
    return client.post(
        f"/substance_tracker/substances/{substance_id}/custody",
        headers=headers,
        json=payload,
    )


# ── Registers ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["test_article", "reagent", "veterinary"])
def test_each_register_numbers_with_its_own_prefix(
    client, seeded_substance_config, st_manager_headers, kind
):
    """Four legacy models became one table with a `kind`; only the numbering
    prefix and the controlled extras actually differed. test_article carries
    no letters at all -- its number is the date and the day's counter
    (`261205-01`); the others are the prefix first (`R261205-01`)."""
    substance = _create(client, st_manager_headers, kind=kind)
    prefix = {"test_article": "", "reagent": "R", "veterinary": "V"}[kind]
    assert re.fullmatch(rf"{prefix}\d{{6}}-\d{{2,}}", substance["number"])


def test_a_controlled_substance_is_numbered_after_its_drug(
    client, seeded_substance_config, st_manager_headers
):
    substance = _controlled(client, st_manager_headers)
    assert re.fullmatch(r"KET\d{6}-\d{2,}", substance["number"])


def _on_company_day(monkeypatch, day):
    """Register substances as if the company's clock read `day`."""
    from api.v1.substance_tracker.services import substances

    monkeypatch.setattr(substances, "company_today", lambda db, company_id: day)


def test_numbers_restart_at_01_each_day(
    client, seeded_substance_config, st_manager_headers, monkeypatch
):
    """`R311204-02` is the second reagent registered on 4 Dec 2031; the first
    one on the 5th is `R311205-01` again, not `-03`."""
    from datetime import date

    _on_company_day(monkeypatch, date(2031, 12, 4))
    day_1 = [_create(client, st_manager_headers)["number"] for _ in range(2)]
    _on_company_day(monkeypatch, date(2031, 12, 5))
    day_2 = _create(client, st_manager_headers)["number"]

    assert day_1 == ["R311204-01", "R311204-02"]
    assert day_2 == "R311205-01"


def test_a_number_already_used_that_day_is_skipped(
    client, db, seeded_substance_config, st_manager_headers, monkeypatch
):
    """The day a sequence switches to daily, that day's numbers so far came
    from the old counter; a restarted counter must not fail on them."""
    from datetime import date

    from api.v1.sequences.models import Sequence, SequenceDateRange

    day = date(2031, 11, 3)
    _on_company_day(monkeypatch, day)
    first = _create(client, st_manager_headers)["number"]

    sequence_id = (
        db.query(Sequence.id)
        .filter(
            Sequence.code == "st_reagent",
            Sequence.company_id == seeded_substance_config.id,
        )
        .scalar()
    )
    db.query(SequenceDateRange).filter(
        SequenceDateRange.sequence_id == sequence_id,
        SequenceDateRange.date_from == day,
    ).update({"number_next": 1})
    db.commit()

    second = _create(client, st_manager_headers)["number"]

    assert (first, second) == ("R311103-01", "R311103-02")


def test_numbers_are_unique_within_a_register(
    client, seeded_substance_config, st_manager_headers
):
    """Three of the four legacy models built a daily counter by comparing a
    Date column against `datetime.now()` — a comparison that never matches — so
    the count was almost always zero and numbers collided."""
    numbers = [_create(client, st_manager_headers)["number"] for _ in range(5)]
    assert len(set(numbers)) == 5


def test_registers_number_independently(
    client, seeded_substance_config, st_manager_headers
):
    """A gap in the reagent numbers appearing in the controlled-substance log
    is exactly what a DEA inspection asks about."""
    first_reagent = _create(client, st_manager_headers, kind="reagent")["number"]
    _create(client, st_manager_headers, kind="test_article")
    second_reagent = _create(client, st_manager_headers, kind="reagent")["number"]

    counter_of = lambda number: int(re.sub(r"\D", "", number))  # noqa: E731
    assert counter_of(second_reagent) == counter_of(first_reagent) + 1


def test_every_substance_gets_a_valid_unique_barcode(
    client, seeded_substance_config, st_manager_headers
):
    """The legacy unique constraint was spelled `_sql_contraints` in all four
    models, so Odoo silently never created it."""
    from api.v1.substance_tracker.domain.barcode import is_valid_ean13

    barcodes = [_create(client, st_manager_headers)["barcode"] for _ in range(5)]
    assert len(set(barcodes)) == 5
    assert all(is_valid_ean13(b) for b in barcodes)


def test_a_substance_can_be_found_by_scanning_it(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    scanned = client.get(
        f"/substance_tracker/substances/scan?barcode={substance['barcode']}",
        headers=st_manager_headers,
    )
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["id"] == substance["id"]


def test_an_unknown_barcode_is_reported_clearly(
    client, seeded_substance_config, st_manager_headers
):
    response = client.get(
        "/substance_tracker/substances/scan?barcode=0000000000000",
        headers=st_manager_headers,
    )
    assert response.status_code == 404
    assert response.json()["code"] == "substance.unknown_barcode"


def test_a_caller_chosen_barcode_is_used_instead_of_a_generated_one(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, barcode="CUSTOM-0001")
    assert substance["barcode"] == "CUSTOM-0001"


def test_a_caller_chosen_barcode_is_trimmed(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, barcode="  CUSTOM-0002  ")
    assert substance["barcode"] == "CUSTOM-0002"


def test_a_duplicate_caller_chosen_barcode_is_refused_on_create(
    client, seeded_substance_config, st_manager_headers
):
    _create(client, st_manager_headers, barcode="CUSTOM-0003")
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={"kind": "reagent", "name": "Y", "barcode": "CUSTOM-0003"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "substance.barcode_taken"


def test_a_blank_barcode_on_create_still_auto_generates(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, barcode="   ")
    assert substance["barcode"]
    assert substance["barcode"] != "   "


def test_the_barcode_can_be_changed_after_creation(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"barcode": "REPRINTED-0001", "expected_version": substance["version"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["barcode"] == "REPRINTED-0001"


def test_changing_the_barcode_to_one_already_taken_is_refused(
    client, seeded_substance_config, st_manager_headers
):
    other = _create(client, st_manager_headers, barcode="TAKEN-0001")
    substance = _create(client, st_manager_headers)
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"barcode": other["barcode"], "expected_version": substance["version"]},
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "substance.barcode_taken"


def test_changing_the_barcode_to_blank_is_refused(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"barcode": "   ", "expected_version": substance["version"]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "substance.barcode_required"


def test_a_substance_keeps_its_own_barcode_when_changing_something_else(
    client, seeded_substance_config, st_manager_headers
):
    """Re-validating uniqueness against yourself would refuse every ordinary
    save that doesn't touch the barcode at all."""
    substance = _create(client, st_manager_headers)
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"catalog_number": "CAT-1", "expected_version": substance["version"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["barcode"] == substance["barcode"]


def test_print_size_defaults_to_100_and_is_bounded(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    assert substance["barcode_print_size"] == 100

    too_big = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={"kind": "reagent", "name": "Z", "barcode_print_size": 101},
    )
    assert too_big.status_code == 422

    updated = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"barcode_print_size": 50, "expected_version": substance["version"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["barcode_print_size"] == 50


def test_a_substance_needs_a_name_of_some_kind(
    client, seeded_substance_config, st_manager_headers
):
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={"kind": "reagent"},
    )
    assert response.status_code == 422, response.text


def test_a_pick_list_field_must_point_at_its_own_list(
    client, seeded_substance_config, st_manager_headers
):
    """The cost of collapsing eighteen tables into one is that nothing stops a
    fate being used as a container. This is where that is paid."""
    a_fate = _ref(client, st_manager_headers, "fate", "dispose")
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={"kind": "reagent", "name": "X", "container_id": a_fate},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "substance.reference_wrong_domain"


def test_amount_unit_points_at_the_real_uom_table_not_the_local_pick_list(
    client, db, seeded_substance_config, st_manager_headers
):
    """`amount_received_unit_id`/`container_weight_unit_id` FK into
    `products.uoms` now (CLAUDE.md's `substance_tracker` dependency notes) --
    a real UoM id is accepted, and the OLD local `st_reference_value` id for
    the same label (still seeded, now used by concentration only) is refused
    as not found, proving the FK boundary actually moved rather than merely
    widening to accept both."""
    from api.v1.products.models import UoM, UoMCategory

    company_id = seeded_substance_config.id
    real_uom = (
        db.query(UoM).filter(UoM.company_id == company_id, UoM.name == "g").first()
    )
    if real_uom is None:
        # products' seed skips a company that already has ANY UoM category, and
        # in a full run the products suite has usually given the shared tenant
        # one first — so the seeded "g" can be absent. Any real `uoms` row
        # proves the FK boundary; make one rather than depend on run order.
        category = UoMCategory(company_id=company_id, name="ST Weight", active=True)
        db.add(category)
        db.flush()
        real_uom = UoM(
            company_id=company_id,
            category_id=category.id,
            name="g",
            uom_type="reference",
            active=True,
        )
        db.add(real_uom)
        db.commit()

    old_style_id = _ref(client, st_manager_headers, "unit", "g")
    assert str(real_uom.id) != old_style_id

    accepted = _create(
        client,
        st_manager_headers,
        amount_received_unit_id=str(real_uom.id),
    )
    assert accepted["amount_received_unit_id"] == str(real_uom.id)

    refused = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={
            "kind": "reagent",
            "name": "Y",
            "amount_received_unit_id": old_style_id,
        },
    )
    assert refused.status_code == 404, refused.text


def test_the_register_can_be_filtered_by_kind(
    client, seeded_substance_config, st_manager_headers
):
    _create(client, st_manager_headers, kind="reagent")
    _create(client, st_manager_headers, kind="test_article")
    rows = client.get(
        "/substance_tracker/substances?kind=reagent", headers=st_manager_headers
    ).json()["items"]
    assert rows
    assert {r["kind"] for r in rows} == {"reagent"}


def test_disposed_substances_can_be_listed_separately(
    client, seeded_substance_config, st_manager_headers
):
    """The legacy "Substance Disposed List" filtered on `fate_id != False`."""
    disposed = _create(client, st_manager_headers)
    client.patch(
        f"/substance_tracker/substances/{disposed['id']}",
        headers=st_manager_headers,
        json={"fate_id": _ref(client, st_manager_headers, "fate", "dispose")},
    )
    ids = {
        r["id"]
        for r in client.get(
            "/substance_tracker/substances?disposed=true", headers=st_manager_headers
        ).json()["items"]
    }
    assert disposed["id"] in ids


def test_a_substance_cannot_expire_before_it_arrived(
    client, seeded_substance_config, st_manager_headers
):
    """A database CHECK constraint (``ck_st_substance_received_before_expiry``)
    backstops this, but the schema catches it first so the caller sees a
    clean, field-attributed 422 instead of a generic 409 conflict (CB-01,
    CB-19)."""
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={
            "kind": "reagent",
            "name": "Backwards",
            "date_received": "2026-06-01",
            "expiration_date": "2026-01-01",
        },
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["message"] == "Expiration date must be on or after Date received."
    assert body["details"]["fields"]["expiration_date"] == (
        "Expiration date must be on or after Date received."
    )


def test_expiring_before_arrival_is_also_refused_on_edit(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, date_received="2026-06-01")
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={
            "expiration_date": "2026-01-01",
            "expected_version": substance["version"],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["message"] == (
        "Expiration date must be on or after Date received."
    )


def test_an_equal_received_and_expiration_date_is_allowed(
    client, seeded_substance_config, st_manager_headers
):
    """Unlike a strict end-after-start pair, same-day is fine here -- a
    substance can legitimately arrive already at its expiry date."""
    substance = _create(
        client,
        st_manager_headers,
        date_received="2026-06-01",
        expiration_date="2026-06-01",
    )
    assert substance["expiration_date"] == "2026-06-01"


def test_retested_date_can_be_set_on_create_and_changed_on_edit(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, retested_date="2026-07-01")
    assert substance["retested_date"] == "2026-07-01"

    updated = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"retested_date": "2026-08-15"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["retested_date"] == "2026-08-15"


def test_retested_date_is_optional(client, seeded_substance_config, st_manager_headers):
    substance = _create(client, st_manager_headers)
    assert substance["retested_date"] is None


# ── Sorting ───────────────────────────────────────────────────────────────────


def test_sort_by_name_ascending_and_descending(
    client, seeded_substance_config, st_manager_headers
):
    for name in ("Sort Probe Charlie", "Sort Probe Alpha", "Sort Probe Bravo"):
        _create(client, st_manager_headers, name=name)

    def names(sort: str) -> list[str]:
        items = client.get(
            f"/substance_tracker/substances?q=Sort+Probe&sort={sort}&size=50",
            headers=st_manager_headers,
        ).json()["items"]
        return [r["name"] for r in items]

    assert names("name") == [
        "Sort Probe Alpha",
        "Sort Probe Bravo",
        "Sort Probe Charlie",
    ]
    assert names("-name") == [
        "Sort Probe Charlie",
        "Sort Probe Bravo",
        "Sort Probe Alpha",
    ]


def test_the_default_order_is_date_received_newest_first(
    client, seeded_substance_config, st_manager_headers
):
    for name, received in (
        ("Default Order Old", "2026-01-10"),
        ("Default Order Undated", None),
        ("Default Order New", "2026-03-05"),
        ("Default Order Middle", "2026-02-01"),
    ):
        _create(client, st_manager_headers, name=name, date_received=received)

    items = client.get(
        "/substance_tracker/substances?q=Default+Order&size=50",
        headers=st_manager_headers,
    ).json()["items"]

    assert [r["name"] for r in items] == [
        "Default Order New",
        "Default Order Middle",
        "Default Order Old",
        "Default Order Undated",
    ]


def test_an_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, seeded_substance_config, st_manager_headers
):
    _create(client, st_manager_headers)
    response = client.get(
        "/substance_tracker/substances?sort=not_a_real_column",
        headers=st_manager_headers,
    )
    assert response.status_code == 200, response.text


# ── DEA ───────────────────────────────────────────────────────────────────────


def test_a_controlled_substance_must_declare_its_schedule(
    client, seeded_substance_config, st_manager_headers
):
    """New — the legacy model had no schedule field at all."""
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={
            "kind": "controlled",
            "name_ref_id": _ref(
                client, st_manager_headers, "controlled_substance_name", "ketamine"
            ),
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "custody.dea_schedule_required"


def test_a_reagent_cannot_have_a_dea_schedule(
    client, seeded_substance_config, st_manager_headers
):
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={"kind": "reagent", "name": "Saline", "dea_schedule": "ii"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "custody.dea_schedule_not_applicable"


def test_a_controlled_substance_names_itself_from_the_curated_list(
    client, seeded_substance_config, st_manager_headers
):
    """So every DEA log entry names the drug the same way."""
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={
            "kind": "controlled",
            "name": "ketamine-ish",
            "dea_schedule": "iii",
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "substance.name_ref_required"


# ── Chain of custody ──────────────────────────────────────────────────────────


def test_a_checkout_and_return_reduces_the_remaining_amount(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, amount_received="100.0000")
    recorded = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        ending_weight="42.5000",
        datetime_in=BACK,
    )
    assert recorded.status_code == 201, recorded.text
    assert Decimal(recorded.json()["amount_removed"]) == Decimal("7.5000")

    balance = client.get(
        f"/substance_tracker/substances/{substance['id']}/balance",
        headers=st_manager_headers,
    ).json()
    assert Decimal(balance["amount_remaining"]) == Decimal("92.5000")


def test_an_open_checkout_is_visible_as_open(
    client, seeded_substance_config, st_manager_headers
):
    """ "Out on the bench" and "back on the shelf having used nothing" are
    different answers to an inspector's question; the legacy log gave the
    same one for both."""
    substance = _create(client, st_manager_headers)
    _checkout(client, st_manager_headers, substance["id"])

    balance = client.get(
        f"/substance_tracker/substances/{substance['id']}/balance",
        headers=st_manager_headers,
    ).json()
    assert balance["open_checkouts"] == 1
    assert Decimal(balance["total_removed"]) == Decimal("0.0000")

    open_rows = client.get(
        f"/substance_tracker/substances/{substance['id']}/custody?open_only=true",
        headers=st_manager_headers,
    ).json()
    assert len(open_rows) == 1
    assert open_rows[0]["is_open"] is True


def test_closing_out_a_checkout_records_the_removal(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, amount_received="100.0000")
    usage = _checkout(client, st_manager_headers, substance["id"]).json()

    closed = client.patch(
        f"/substance_tracker/substances/{substance['id']}/custody/{usage['id']}",
        headers=st_manager_headers,
        json={"ending_weight": "48.0000", "datetime_in": BACK},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["is_open"] is False
    assert Decimal(closed.json()["amount_removed"]) == Decimal("2.0000")


def test_withdrawal_is_blocked_from_an_expired_substance(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(
        client,
        st_manager_headers,
        date_received="2019-01-01",
        expiration_date="2020-01-01",
    )
    response = _checkout(client, st_manager_headers, substance["id"])
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "custody.substance_expired"


def test_withdrawal_is_allowed_from_a_substance_not_yet_expired(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(
        client,
        st_manager_headers,
        date_received="2026-01-01",
        expiration_date="2099-01-01",
    )
    response = _checkout(client, st_manager_headers, substance["id"])
    assert response.status_code == 201, response.text


def test_closing_out_an_open_checkout_is_allowed_after_the_substance_expires(
    client, seeded_substance_config, st_manager_headers
):
    """A container validly taken out before expiry must still be returnable
    and its weights correctable afterward -- only a *new* withdrawal is
    blocked, not closing out or correcting one already open."""
    substance = _create(client, st_manager_headers, amount_received="100.0000")
    usage = _checkout(client, st_manager_headers, substance["id"]).json()

    expired = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={
            "date_received": "2019-01-01",
            "expiration_date": "2020-01-01",
            "expected_version": substance["version"],
        },
    )
    assert expired.status_code == 200, expired.text

    closed = client.patch(
        f"/substance_tracker/substances/{substance['id']}/custody/{usage['id']}",
        headers=st_manager_headers,
        json={"ending_weight": "48.0000", "datetime_in": BACK},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["is_open"] is False


def test_a_withdrawal_beyond_the_remaining_amount_is_refused(
    client, seeded_substance_config, st_manager_headers
):
    """The guard that exists, commented out, in all four legacy models — which
    is why their remaining amounts could go negative in silence."""
    substance = _create(client, st_manager_headers, amount_received="10.0000")
    response = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        starting_weight="50.0000",
        ending_weight="30.0000",
        datetime_in=BACK,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "custody.insufficient_quantity"


def test_a_container_cannot_come_back_heavier(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    response = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        starting_weight="10.0000",
        ending_weight="11.0000",
        datetime_in=BACK,
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "custody.weight_increased"


def test_custody_is_counted_even_with_no_study_attached(
    client, seeded_substance_config, st_manager_headers
):
    """The legacy remaining-amount compute was `@api.depends('study_ids')`, so
    material drawn for method development — which belongs to no study — was
    invisible, and the substance reported its full received amount."""
    substance = _create(client, st_manager_headers, amount_received="20.0000")
    assert substance["study_ids"] == []

    _checkout(
        client,
        st_manager_headers,
        substance["id"],
        ending_weight="45.0000",
        datetime_in=BACK,
    )
    balance = client.get(
        f"/substance_tracker/substances/{substance['id']}/balance",
        headers=st_manager_headers,
    ).json()
    assert Decimal(balance["total_removed"]) == Decimal("5.0000")
    assert Decimal(balance["amount_remaining"]) == Decimal("15.0000")


def test_correcting_a_weight_is_not_refused_for_overdrawing_against_itself(
    client, seeded_substance_config, st_manager_headers
):
    """A mistyped weight has to be correctable; checking the correction against
    a balance that still includes the mistake would make it impossible."""
    substance = _create(client, st_manager_headers, amount_received="10.0000")
    usage = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        starting_weight="10.0000",
        ending_weight="1.0000",
        datetime_in=BACK,
    ).json()

    corrected = client.patch(
        f"/substance_tracker/substances/{substance['id']}/custody/{usage['id']}",
        headers=st_manager_headers,
        json={"ending_weight": "2.0000"},
    )
    assert corrected.status_code == 200, corrected.text
    assert Decimal(corrected.json()["amount_removed"]) == Decimal("8.0000")


def test_a_controlled_withdrawal_needs_no_witness(
    client, seeded_substance_config, st_manager_headers
):
    """The witness feature was removed; a controlled withdrawal records the
    same way any other register's does."""
    substance = _controlled(client, st_manager_headers)
    response = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        ending_weight="49.0000",
        datetime_in=BACK,
    )
    assert response.status_code == 201, response.text


def test_custody_records_are_recorded_on_the_substance(
    client, seeded_substance_config, st_manager_headers
):
    """On the substance's own thread, not the usage row's.

    The chain of custody is the substance's story, and a reader asks it of
    the container in their hand."""
    substance = _create(client, st_manager_headers)
    _checkout(client, st_manager_headers, substance["id"])

    text = _history(client, st_manager_headers, substance["id"])
    assert "Custody" in text
    # The actual checkout time (OUT), not whenever the note happened to be
    # posted — the thread's own timestamp is only ever shown relative ("3
    # days ago") in the UI, and a printed or exported audit trail would
    # otherwise lose it entirely.
    assert "2026-05-04" in text


def test_changing_storage_options_is_recorded_by_name(
    client, seeded_substance_config, st_manager_headers
):
    """Storage options are a link table, not a plain column — the generic
    field-by-field diff in ``update_substance`` can't see them on its own, so
    they need their own entry in the audit trail. Named, not by id: where a
    controlled substance was kept is exactly what a GLP inspection asks."""
    light = _ref(client, st_manager_headers, "storage_option", "light_protect")
    desiccate = _ref(client, st_manager_headers, "storage_option", "desiccate")
    substance = _create(client, st_manager_headers, storage_option_ids=[light])

    client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={
            "storage_option_ids": [desiccate],
            "expected_version": substance["version"],
        },
    )

    text = _history(client, st_manager_headers, substance["id"])
    assert "storage_options" in text
    assert "Light Protect" in text
    assert "Desiccate" in text


def test_changing_a_reference_field_is_recorded_by_name_not_uuid(
    client, seeded_substance_config, st_manager_headers
):
    """``update_substance``'s generic field diff logs whatever changed by raw
    value — fine for a date or a weight, unreadable for a reference field
    (name_ref_id, manufacturer_id, …), which is a UUID. Passing the substance
    itself to ``log_changes`` lets it resolve those the same way every other
    chatter-tracked reference field in the app already does."""
    buprenorphine = _ref(
        client, st_manager_headers, "controlled_substance_name", "buprenorphine"
    )
    substance = _controlled(client, st_manager_headers)

    client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"name_ref_id": buprenorphine, "expected_version": substance["version"]},
    )

    text = _history(client, st_manager_headers, substance["id"])
    assert "Ketamine" in text
    assert "Buprenorphine" in text
    assert buprenorphine not in text


def test_a_correction_records_both_sides(
    client, seeded_substance_config, st_manager_headers
):
    """Custody records are corrected, never deleted — the correction is what
    the history shows."""
    substance = _create(client, st_manager_headers)
    usage = _checkout(client, st_manager_headers, substance["id"]).json()
    client.patch(
        f"/substance_tracker/substances/{substance['id']}/custody/{usage['id']}",
        headers=st_manager_headers,
        json={"ending_weight": "49.0000", "datetime_in": BACK},
    )
    text = _history(client, st_manager_headers, substance["id"])
    assert "ending_weight" in text
    assert "49.0" in text


# ── Deletion ──────────────────────────────────────────────────────────────────


def test_a_substance_with_custody_history_cannot_be_deleted(
    client, seeded_substance_config, st_manager_headers
):
    """A controlled substance that simply vanishes from the register is the one
    thing a DEA inspection will not accept."""
    substance = _create(client, st_manager_headers)
    _checkout(client, st_manager_headers, substance["id"])

    response = client.delete(
        f"/substance_tracker/substances/{substance['id']}?reason=mistake",
        headers=st_manager_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "substance.has_custody_history"


def test_a_substance_entered_in_error_can_be_deleted(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    response = client.delete(
        f"/substance_tracker/substances/{substance['id']}?reason=Duplicate+entry",
        headers=st_manager_headers,
    )
    assert response.status_code == 204, response.text


# ── Labels ────────────────────────────────────────────────────────────────────


def test_a_label_carries_a_scannable_barcode(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers, batch_lot_number="LOT-9")
    label = client.get(
        f"/substance_tracker/substances/{substance['id']}/label",
        headers=st_manager_headers,
    ).json()
    assert label["barcode"] == substance["barcode"]
    assert label["barcode_is_valid"] is True
    assert label["batch_lot_number"] == "LOT-9"


def test_a_controlled_substance_label_names_the_drug(
    client, seeded_substance_config, st_manager_headers
):
    substance = _controlled(client, st_manager_headers)
    label = client.get(
        f"/substance_tracker/substances/{substance['id']}/label",
        headers=st_manager_headers,
    ).json()
    assert label["name"] == "Ketamine"


# ── Permissions ───────────────────────────────────────────────────────────────


def test_a_technician_may_draw_material_but_not_add_it(
    client, seeded_substance_config, st_user_headers, st_manager_headers
):
    substance = _create(client, st_manager_headers)

    assert (
        client.post(
            "/substance_tracker/substances",
            headers=st_user_headers,
            json={"kind": "reagent", "name": "Not allowed"},
        ).status_code
        == 403
    )
    assert _checkout(client, st_user_headers, substance["id"]).status_code == 201


def test_the_controlled_register_needs_a_verb_of_its_own(
    client, seeded_substance_config, st_no_controlled_headers
):
    """The legacy `substance_tracker_controlled_substance_manager` group
    existed for this, though there it only gated editing the name list."""
    response = client.post(
        "/substance_tracker/substances",
        headers=st_no_controlled_headers,
        json={
            "kind": "controlled",
            "name_ref_id": _ref(
                client,
                st_no_controlled_headers,
                "controlled_substance_name",
                "ketamine",
            ),
            "dea_schedule": "ii",
        },
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "substance.controlled_forbidden"


def test_a_coordinator_may_still_maintain_the_other_registers(
    client, seeded_substance_config, st_no_controlled_headers
):
    """Narrowing, not replacing: the controlled verb restricts one register, it
    does not gate the whole module."""
    assert (
        client.post(
            "/substance_tracker/substances",
            headers=st_no_controlled_headers,
            json={"kind": "reagent", "name": "Buffer"},
        ).status_code
        == 201
    )


def test_a_guest_can_read_the_register_but_not_touch_it(
    client, seeded_substance_config, st_readonly_headers, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    assert (
        client.get(
            "/substance_tracker/substances", headers=st_readonly_headers
        ).status_code
        == 200
    )
    assert _checkout(client, st_readonly_headers, substance["id"]).status_code == 403


def test_a_user_with_no_group_is_denied(
    client, seeded_substance_config, st_outsider_headers
):
    assert (
        client.get(
            "/substance_tracker/substances", headers=st_outsider_headers
        ).status_code
        == 403
    )
