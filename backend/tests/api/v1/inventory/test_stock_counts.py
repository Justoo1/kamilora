"""NAP-181 — counting a whole location on one sheet.

Counting was one product at a time, so counts did not get done, so on-hand
drifted from the shelves. This is the document that makes counting practical.

The four properties worth pinning, none of which is "the CRUD works":

* **A sheet changes stock the same way a single adjustment does.** Apply calls
  ``services._apply_count`` per line, so every changed line leaves an ordinary
  auditable move and posts the ordinary entry. If this ever grew its own way to
  write a quantity, the single-writer rule would be gone.
* **NULL is not zero.** An uncounted line is skipped; a line counted at zero
  writes the stock off. Conflating them would empty the warehouse of everything
  a counter did not reach.
* **The system quantity is a snapshot.** The discrepancy shown is measured
  against what the system claimed when the line was added — but the figure
  *applied* is computed against reality at apply time.
* **Apply is all-or-nothing.** A failure on line 9 must leave lines 1-8 alone.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import (
    MoveOriginKind,
    StockCount,
    StockCountState,
    StockLocation,
    StockMove,
    StockQuant,
)
from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def uom(db, seeded_company):
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


def _make_variant(db, company_id, uom, *, is_storable=True):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        categ_id=category.id,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        active=True,
        standard_price=Decimal("0"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def apple(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def pear(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom)


@pytest.fixture
def untracked(db, seeded_company, uom, seeded_inventory):
    return _make_variant(db, seeded_company.id, uom, is_storable=False)


def _loc(db, company_id, name):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=name)
        .first()
    )


def _fresh_shelf(db, company_id):
    """A shelf nobody else has touched.

    Every test here shares one tenant and the suite does not roll back between
    tests, so reusing a seeded shelf means "add all products at this location"
    sweeps up whatever a neighbouring test left on it. A per-test location is
    what makes the line counts assertable at all.
    """
    from api.v1.inventory.models import LocationUsage
    from api.v1.inventory.services import recompute_complete_name

    parent = _loc(db, company_id, "WH/Stock")
    shelf = StockLocation(
        company_id=company_id,
        name=f"Bay {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=parent.id,
    )
    db.add(shelf)
    recompute_complete_name(db, shelf)
    db.commit()
    db.refresh(shelf)
    return shelf


@pytest.fixture
def shelf(db, seeded_company, seeded_inventory):
    return _fresh_shelf(db, seeded_company.id)


@pytest.fixture
def other_shelf(db, seeded_company, seeded_inventory):
    return _fresh_shelf(db, seeded_company.id)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _stock_in(client, headers, product_id, location_id, qty):
    """Put stock on a shelf the honest way — through NAP-182's count-in."""
    resp = client.post(
        "/inventory/quants/adjust",
        json={
            "product_id": str(product_id),
            "location_id": str(location_id),
            "counted_quantity": str(qty),
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


def _create(client, headers, location_id, **over):
    body = {"location_id": str(location_id)}
    body.update(over)
    return client.post("/inventory/counts", json=body, headers=headers)


def _set_line(client, headers, count_id, line_id, qty):
    return client.patch(
        f"/inventory/counts/{count_id}/lines/{line_id}",
        json={"counted_quantity": None if qty is None else str(qty)},
        headers=headers,
    )


def _apply(client, headers, count_id):
    return client.post(f"/inventory/counts/{count_id}/apply", json={}, headers=headers)


def _line_for(count_body, product_id):
    return next(
        line for line in count_body["lines"] if line["product_id"] == str(product_id)
    )


def _on_hand(db, product_id, location_id):
    db.expire_all()
    quant = (
        db.query(StockQuant)
        .filter_by(product_id=product_id, location_id=location_id)
        .first()
    )
    return quant.quantity if quant is not None else Decimal("0")


# ── Opening a sheet ───────────────────────────────────────────────────────────


def test_a_sheet_is_prefilled_with_everything_on_the_shelf(
    client, db, apple, pear, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, pear.id, shelf.id, 4)

    resp = _create(client, inventory_admin_headers, shelf.id)
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert body["name"] == "CNT/00001" or body["name"].startswith("CNT/")
    assert body["state"] == "draft"
    assert body["line_count"] == 2
    assert body["uncounted_count"] == 2, "a fresh sheet has nothing counted yet"
    assert Decimal(_line_for(body, apple.id)["system_quantity"]) == Decimal("10")
    assert _line_for(body, apple.id)["counted_quantity"] is None


def test_a_sheet_can_be_opened_empty_and_filled_by_hand(
    client, db, apple, shelf, inventory_admin_headers
):
    resp = _create(client, inventory_admin_headers, shelf.id, add_all_products=False)
    assert resp.status_code == 201, resp.text
    assert resp.json()["line_count"] == 0

    count_id = resp.json()["id"]
    added = client.post(
        f"/inventory/counts/{count_id}/lines",
        json={"product_id": str(apple.id)},
        headers=inventory_admin_headers,
    )
    assert added.status_code == 201, added.text
    assert added.json()["line_count"] == 1


def test_a_product_the_shelf_holds_none_of_can_be_counted_in(
    client, db, apple, shelf, inventory_admin_headers
):
    """The NAP-182 dependency, exercised through the sheet.

    A count sheet that could only list what the system already believes in
    could never record finding something, which is half of what counting is.
    """
    count_id = _create(
        client, inventory_admin_headers, shelf.id, add_all_products=False
    ).json()["id"]
    body = client.post(
        f"/inventory/counts/{count_id}/lines",
        json={"product_id": str(apple.id)},
        headers=inventory_admin_headers,
    ).json()

    line = _line_for(body, apple.id)
    assert Decimal(line["system_quantity"]) == Decimal("0")

    _set_line(client, inventory_admin_headers, count_id, line["id"], 7)
    assert _apply(client, inventory_admin_headers, count_id).status_code == 200
    assert _on_hand(db, apple.id, shelf.id) == Decimal("7")


def test_only_that_location_is_on_the_sheet(
    client, db, apple, pear, shelf, other_shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 3)
    _stock_in(client, inventory_admin_headers, pear.id, other_shelf.id, 9)

    body = _create(client, inventory_admin_headers, shelf.id).json()
    assert [line["product_id"] for line in body["lines"]] == [str(apple.id)]


def test_the_same_product_cannot_be_added_twice(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 3)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]

    resp = client.post(
        f"/inventory/counts/{count_id}/lines",
        json={"product_id": str(apple.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_an_untracked_product_cannot_reach_a_sheet(
    client, db, untracked, shelf, inventory_admin_headers
):
    count_id = _create(
        client, inventory_admin_headers, shelf.id, add_all_products=False
    ).json()["id"]
    resp = client.post(
        f"/inventory/counts/{count_id}/lines",
        json={"product_id": str(untracked.id)},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_a_non_internal_location_cannot_be_counted(
    client, db, seeded_company, inventory_admin_headers
):
    view = _loc(db, seeded_company.id, "WH")
    resp = _create(client, inventory_admin_headers, view.id)
    assert resp.status_code == 422, resp.text
    assert "nothing to count there" in resp.json()["message"]


def test_references_do_not_collide(client, db, shelf, inventory_admin_headers):
    first = _create(
        client, inventory_admin_headers, shelf.id, add_all_products=False
    ).json()["name"]
    second = _create(
        client, inventory_admin_headers, shelf.id, add_all_products=False
    ).json()["name"]
    assert first != second


# ── The discrepancy column ────────────────────────────────────────────────────


def test_the_discrepancy_is_counted_minus_system(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]

    body = _set_line(client, inventory_admin_headers, count_id, line_id, 8).json()
    line = _line_for(body, apple.id)
    assert Decimal(line["discrepancy"]) == Decimal("-2")
    assert body["uncounted_count"] == 0


def test_the_system_figure_is_a_snapshot_not_a_live_read(
    client, db, apple, shelf, inventory_admin_headers
):
    """Stock moving mid-count must not silently rewrite the discrepancy.

    The counter was told 10. If a delivery takes 4 while they are walking the
    aisle, the sheet must still say "you counted 8 against the 10 I claimed",
    not quietly report agreement against a figure nobody was shown.
    """
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]

    # Stock moves while the count is open.
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 6)

    body = _set_line(client, inventory_admin_headers, count_id, line_id, 8).json()
    line = _line_for(body, apple.id)
    assert Decimal(line["system_quantity"]) == Decimal("10"), "snapshot, not live"
    assert Decimal(line["discrepancy"]) == Decimal("-2")

    # But what is APPLIED is measured against reality: 6 on the shelf, counted
    # 8, so on-hand lands on 8 rather than on 10 - 2.
    assert _apply(client, inventory_admin_headers, count_id).status_code == 200
    assert _on_hand(db, apple.id, shelf.id) == Decimal("8")


# ── Applying ──────────────────────────────────────────────────────────────────


def test_applying_sets_on_hand_to_the_counted_figures(
    client, db, apple, pear, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, pear.id, shelf.id, 4)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    body = client.get(
        f"/inventory/counts/{count_id}", headers=inventory_admin_headers
    ).json()

    _set_line(
        client, inventory_admin_headers, count_id, _line_for(body, apple.id)["id"], 8
    )
    _set_line(
        client, inventory_admin_headers, count_id, _line_for(body, pear.id)["id"], 6
    )

    resp = _apply(client, inventory_admin_headers, count_id)
    assert resp.status_code == 200, resp.text
    assert resp.json()["adjusted_count"] == 2
    assert resp.json()["count"]["state"] == "done"

    assert _on_hand(db, apple.id, shelf.id) == Decimal("8")
    assert _on_hand(db, pear.id, shelf.id) == Decimal("6")


def test_an_uncounted_line_is_skipped_not_zeroed(
    client, db, apple, pear, shelf, inventory_admin_headers
):
    """The single most destructive thing this feature could get wrong."""
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, pear.id, shelf.id, 4)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    body = client.get(
        f"/inventory/counts/{count_id}", headers=inventory_admin_headers
    ).json()

    # Only the apple is counted. The pear is never reached.
    _set_line(
        client, inventory_admin_headers, count_id, _line_for(body, apple.id)["id"], 9
    )

    assert _apply(client, inventory_admin_headers, count_id).status_code == 200
    assert _on_hand(db, apple.id, shelf.id) == Decimal("9")
    assert _on_hand(db, pear.id, shelf.id) == Decimal("4"), "untouched, not zeroed"


def test_counting_zero_does_write_the_stock_off(
    client, db, apple, shelf, inventory_admin_headers
):
    """The other half of the same rule: 0 is a real answer, unlike NULL."""
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]

    _set_line(client, inventory_admin_headers, count_id, line_id, 0)
    assert _apply(client, inventory_admin_headers, count_id).status_code == 200
    assert _on_hand(db, apple.id, shelf.id) == Decimal("0")


def test_a_line_counted_at_the_system_figure_moves_nothing(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    before = len(
        db.query(StockMove)
        .filter_by(product_id=apple.id, origin_kind=MoveOriginKind.adjustment)
        .all()
    )

    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]
    _set_line(client, inventory_admin_headers, count_id, line_id, 10)

    resp = _apply(client, inventory_admin_headers, count_id)
    assert resp.json()["adjusted_count"] == 0

    db.expire_all()
    after = len(
        db.query(StockMove)
        .filter_by(product_id=apple.id, origin_kind=MoveOriginKind.adjustment)
        .all()
    )
    assert after == before, "agreeing with the system is not an event"


def test_each_changed_line_leaves_an_ordinary_adjustment(
    client, db, apple, shelf, inventory_admin_headers
):
    """A sheet is a document, not a second way to change stock."""
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]
    _set_line(client, inventory_admin_headers, count_id, line_id, 3)
    _apply(client, inventory_admin_headers, count_id)

    resp = client.get(
        f"/inventory/moves?product_id={apple.id}", headers=inventory_admin_headers
    )
    rows = resp.json()["items"]
    assert rows[0]["reference"] == "Adjustment"
    assert rows[0]["origin_kind"] == "adjustment"
    # NAP-180 — the person who applied the sheet is on the movement.
    assert rows[0]["user_id"] is not None


def test_applying_records_who_applied_it(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]
    _set_line(client, inventory_admin_headers, count_id, line_id, 2)

    body = _apply(client, inventory_admin_headers, count_id).json()["count"]
    assert body["applied_by_id"] is not None
    assert body["applied_by_name"] is not None
    assert body["date_done"] is not None


def test_applying_a_sheet_with_nothing_counted_is_refused(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]

    resp = _apply(client, inventory_admin_headers, count_id)
    assert resp.status_code == 422, resp.text
    assert "Nothing has been counted yet" in resp.json()["message"]


def test_a_count_is_terminal_once_applied(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]
    _set_line(client, inventory_admin_headers, count_id, line_id, 2)
    _apply(client, inventory_admin_headers, count_id)

    assert _apply(client, inventory_admin_headers, count_id).status_code == 409
    assert (
        _set_line(client, inventory_admin_headers, count_id, line_id, 3).status_code
        == 409
    )


def test_a_failing_line_rolls_the_whole_sheet_back(
    client, db, apple, pear, shelf, inventory_admin_headers
):
    """All-or-nothing. Half an applied count is worse than none.

    The pear's product row is deleted out from under the sheet, so its line
    fails at apply time. The apple's line must not have landed.
    """
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    _stock_in(client, inventory_admin_headers, pear.id, shelf.id, 4)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    body = client.get(
        f"/inventory/counts/{count_id}", headers=inventory_admin_headers
    ).json()
    _set_line(
        client, inventory_admin_headers, count_id, _line_for(body, apple.id)["id"], 1
    )
    _set_line(
        client, inventory_admin_headers, count_id, _line_for(body, pear.id)["id"], 1
    )

    # Make the pear untrackable, which `_apply_count` refuses.
    pear.template.is_storable = False
    db.commit()

    resp = _apply(client, inventory_admin_headers, count_id)
    assert resp.status_code == 422, resp.text

    assert _on_hand(db, apple.id, shelf.id) == Decimal("10"), "must not have applied"
    db.expire_all()
    assert (
        db.query(StockCount).filter_by(id=count_id).one().state == StockCountState.draft
    )


# ── Cancel & delete ───────────────────────────────────────────────────────────


def test_cancelling_keeps_the_sheet_and_changes_no_stock(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]

    resp = client.post(
        f"/inventory/counts/{count_id}/cancel", json={}, headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "cancel"
    assert _on_hand(db, apple.id, shelf.id) == Decimal("10")

    assert _apply(client, inventory_admin_headers, count_id).status_code == 409


def test_an_applied_count_cannot_be_deleted(
    client, db, apple, shelf, inventory_admin_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]
    _set_line(client, inventory_admin_headers, count_id, line_id, 2)
    _apply(client, inventory_admin_headers, count_id)

    resp = client.delete(
        f"/inventory/counts/{count_id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text


# ── Un-counting ───────────────────────────────────────────────────────────────


def test_a_figure_can_be_cleared_again(
    client, db, apple, shelf, inventory_admin_headers
):
    """Typing on the wrong row has to be undoable, and clearing is not zeroing."""
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 10)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).json(),
        apple.id,
    )["id"]

    _set_line(client, inventory_admin_headers, count_id, line_id, 3)
    body = _set_line(client, inventory_admin_headers, count_id, line_id, None).json()

    line = _line_for(body, apple.id)
    assert line["counted_quantity"] is None
    assert line["discrepancy"] is None
    assert body["uncounted_count"] == 1


# ── Permissions & tenancy ─────────────────────────────────────────────────────


def test_an_inventory_user_can_run_a_whole_count(
    client, db, apple, shelf, inventory_admin_headers, inventory_user_headers
):
    """The tier boundary that matters.

    Counting is day-to-day work, so it sits on `update` — the same tier that
    validates a transfer. Gating it on `configure` like the warehouse screens
    would mean the people who actually walk the aisles could not record what
    they found. There is no read-only inventory group to contrast with; the
    three tiers all hold create and update by design (see `permissions.py`).
    """
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)

    count_id = _create(client, inventory_user_headers, shelf.id).json()["id"]
    line_id = _line_for(
        client.get(
            f"/inventory/counts/{count_id}", headers=inventory_user_headers
        ).json(),
        apple.id,
    )["id"]
    assert (
        _set_line(client, inventory_user_headers, count_id, line_id, 2).status_code
        == 200
    )
    assert _apply(client, inventory_user_headers, count_id).status_code == 200
    assert _on_hand(db, apple.id, shelf.id) == Decimal("2")


def test_deleting_a_sheet_needs_admin(
    client, db, apple, shelf, inventory_admin_headers, inventory_user_headers
):
    """Destructive, so Admin only — the module-wide rule for delete."""
    count_id = _create(
        client, inventory_admin_headers, shelf.id, add_all_products=False
    ).json()["id"]

    assert (
        client.delete(
            f"/inventory/counts/{count_id}", headers=inventory_user_headers
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/inventory/counts/{count_id}", headers=inventory_admin_headers
        ).status_code
        == 204
    )


def test_another_tenant_cannot_see_or_touch_the_sheet(
    client, db, apple, shelf, inventory_admin_headers, other_tenant_headers
):
    _stock_in(client, inventory_admin_headers, apple.id, shelf.id, 5)
    count_id = _create(client, inventory_admin_headers, shelf.id).json()["id"]

    assert (
        client.get(
            f"/inventory/counts/{count_id}", headers=other_tenant_headers
        ).status_code
        == 404
    )
    assert _apply(client, other_tenant_headers, count_id).status_code == 404

    listed = client.get("/inventory/counts", headers=other_tenant_headers)
    assert listed.status_code == 200
    assert all(row["id"] != count_id for row in listed.json()["items"])
