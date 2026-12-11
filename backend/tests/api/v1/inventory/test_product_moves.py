"""Product Moves — the movement history report (NAP-171).

Odoo's ``Reporting → Product Moves`` over ``stock.move.line``. The report is
read-only, so what is worth pinning is *which rows it admits* and *what the
filters mean*:

* A movement with **no transfer document** — an adjustment or a relocation
  (NAP-134) — is still a movement and must appear. The join to ``stock_pickings``
  is therefore an OUTER join; an inner one silently drops every stock correction
  and the history stops tying to on-hand.
* **Source and destination narrow separately**, the way Odoo's search view does
  it, so "left Shelf A" is expressible.
* **Date** is the picking's ``date_done`` once validated, and when the line was
  recorded before that — the report has no date column of its own to read.

Every assertion is scoped to a product this module minted itself. The tenant is
shared across the suite and rows are not rolled back between tests, so a bare
count would be a count of everything every earlier test happened to leave
behind.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.models import StockLocation, StockQuant
from api.v1.inventory.services import update_available_quantity
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty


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


def _variant(db, company_id, uom, *, name):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    """A product nothing else in the suite touches, so its history is exact."""
    return _variant(db, seeded_company.id, uom, name=f"Widget {uuid.uuid4().hex[:8]}")


def _loc(db, company_id, path):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=path)
        .first()
    )


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return _loc(db, seeded_company.id, "WH/Stock")


@pytest.fixture
def cellar(db, seeded_company, client, inventory_admin_headers, seeded_inventory):
    """A second internal location, so a relocation has somewhere to go."""
    stock = _loc(db, seeded_company.id, "WH/Stock")
    created = client.post(
        "/inventory/locations",
        json={
            "name": f"Cellar {uuid.uuid4().hex[:4]}",
            "usage": "internal",
            "location_id": str(stock.id),
        },
        headers=inventory_admin_headers,
    ).json()
    return db.query(StockLocation).filter_by(id=created["id"]).first()


# ── Helpers ───────────────────────────────────────────────────────────────────


def _receipt(client, headers, product_id, qty, *, validate=True):
    created = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "origin": "PO-MOVES",
                "moves": [{"product_id": str(product_id), "product_uom_qty": str(qty)}],
            }
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    picking = created.json()
    if validate:
        done = client.post(
            f"/inventory/receipts/{picking['id']}/validate", json={}, headers=headers
        )
        assert done.status_code == 200, done.text
    return picking


def _quant(db, product_id, location_id, quantity):
    variant = db.query(ProductVariant).filter_by(id=product_id).first()
    location = db.query(StockLocation).filter_by(id=location_id).first()
    update_available_quantity(db, variant, location, quantity)
    db.commit()
    return (
        db.query(StockQuant)
        .filter_by(product_id=product_id, location_id=location_id)
        .first()
    )


def _moves(client, headers, **params):
    """The report, always narrowed to one product so counts are exact."""
    params.setdefault("size", 100)
    resp = client.get("/inventory/moves", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _refs(page):
    return [row["reference"] for row in page["items"]]


# ── What the report admits ────────────────────────────────────────────────────


def test_a_validated_receipt_shows_up_as_a_movement(
    client, inventory_admin_headers, widget
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 7)

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    assert page["total"] == 1
    row = page["items"][0]

    assert row["reference"] == receipt["name"]
    assert row["picking_id"] == receipt["id"]
    assert row["picking_type_code"] == "incoming"
    assert Decimal(row["quantity"]) == Decimal("7")
    assert row["location_name"] == "Vendors"
    assert row["location_dest_name"].startswith("WH/")
    assert row["state"] == "done"
    assert row["date"] is not None
    assert row["origin_kind"] is None


def test_an_adjustment_appears_even_though_it_has_no_transfer(
    client, inventory_admin_headers, db, widget, stock_loc
):
    """The outer-join regression test.

    An adjustment hangs off no picking (NAP-134). If the report inner-joins
    ``stock_pickings`` this row vanishes, the history stops reconciling with
    on-hand, and nothing else in the suite notices.
    """
    quant = _quant(db, widget.id, stock_loc.id, 10)
    resp = client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "8"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    assert page["total"] == 1
    row = page["items"][0]

    assert row["picking_id"] is None
    assert row["reference"] == "Adjustment"
    assert row["origin_kind"] == "adjustment"
    assert Decimal(row["quantity"]) == Decimal("2"), "the difference, not the count"
    assert row["state"] == "done"


def test_a_relocation_is_named_by_why_it_happened(
    client, inventory_admin_headers, db, widget, stock_loc, cellar
):
    quant = _quant(db, widget.id, stock_loc.id, 10)
    resp = client.post(
        f"/inventory/quants/{quant.id}/relocate",
        json={"location_dest_id": str(cellar.id), "quantity": "4"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    assert _refs(page) == ["Relocation"]
    row = page["items"][0]
    assert row["origin_kind"] == "relocation"
    assert row["location_name"] == stock_loc.complete_name
    assert row["location_dest_name"] == cellar.complete_name


def test_a_draft_transfer_is_dated_from_when_it_was_recorded(
    client, inventory_admin_headers, widget
):
    """Nothing has moved yet, so there is no ``date_done`` to report — the row
    falls back to when the line was written rather than showing nothing."""
    _receipt(client, inventory_admin_headers, widget.id, 3, validate=False)

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    row = page["items"][0]
    assert row["state"] == "draft"
    assert row["date"] is not None


def test_movements_come_back_newest_first(
    client, inventory_admin_headers, db, widget, stock_loc
):
    first = _receipt(client, inventory_admin_headers, widget.id, 5)
    second = _receipt(client, inventory_admin_headers, widget.id, 6)

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    assert _refs(page) == [second["name"], first["name"]]


# ── Filters ───────────────────────────────────────────────────────────────────


def test_source_and_destination_narrow_separately(
    client, inventory_admin_headers, db, widget, stock_loc, cellar
):
    """One combined "touched this shelf" filter would read the same and could
    not express "left WH/Stock"."""
    quant = _quant(db, widget.id, stock_loc.id, 10)
    client.post(
        f"/inventory/quants/{quant.id}/relocate",
        json={"location_dest_id": str(cellar.id), "quantity": "4"},
        headers=inventory_admin_headers,
    )

    left = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        location_id=str(stock_loc.id),
    )
    arrived = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        location_dest_id=str(cellar.id),
    )
    backwards = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        location_id=str(cellar.id),
    )

    assert left["total"] == 1
    assert arrived["total"] == 1
    assert backwards["total"] == 0, "nothing has left the cellar"


def test_the_operation_type_filter_drops_movements_with_no_transfer(
    client, inventory_admin_headers, db, widget, stock_loc
):
    """Asking for one operation type is asking about transfers, and an
    adjustment is not one — so it is correctly absent rather than uncategorised.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id, 10)
    picking = client.get(
        f"/inventory/receipts/{receipt['id']}", headers=inventory_admin_headers
    ).json()

    quant = _quant(db, widget.id, stock_loc.id, 10)
    client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "9"},
        headers=inventory_admin_headers,
    )

    everything = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    by_type = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        picking_type_id=picking["picking_type_id"],
    )

    assert "Adjustment" in _refs(everything)
    assert "Adjustment" not in _refs(by_type)
    assert _refs(by_type) == [receipt["name"]]


def test_the_state_filter_takes_several_states(client, inventory_admin_headers, widget):
    """ "Open" spans draft and confirmed, so the parameter repeats rather than
    inventing a pseudo-state the model does not have."""
    done = _receipt(client, inventory_admin_headers, widget.id, 4)
    draft = _receipt(client, inventory_admin_headers, widget.id, 9, validate=False)

    only_done = _moves(
        client, inventory_admin_headers, product_id=str(widget.id), state="done"
    )
    assert _refs(only_done) == [done["name"]]

    open_moves = client.get(
        "/inventory/moves",
        params=[
            ("product_id", str(widget.id)),
            ("state", "draft"),
            ("state", "confirmed"),
            ("size", 100),
        ],
        headers=inventory_admin_headers,
    )
    assert open_moves.status_code == 200, open_moves.text
    assert _refs(open_moves.json()) == [draft["name"]]


def test_the_date_window_filters_on_the_reported_date(
    client, inventory_admin_headers, widget
):
    _receipt(client, inventory_admin_headers, widget.id, 2)
    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    stamped = page["items"][0]["date"]

    inside = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        date_from=stamped,
    )
    before = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        date_to="2020-01-01T00:00:00Z",
    )

    assert inside["total"] == 1, "the boundary is inclusive"
    assert before["total"] == 0


def test_the_search_box_matches_the_product_and_the_transfer(
    client, inventory_admin_headers, db, widget
):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    name = db.query(ProductTemplate).filter_by(id=widget.product_tmpl_id).first().name

    by_product = _moves(client, inventory_admin_headers, q=name)
    by_reference = _moves(client, inventory_admin_headers, q=receipt["name"])

    assert _refs(by_product) == [receipt["name"]]
    assert receipt["name"] in _refs(by_reference)
    assert _moves(client, inventory_admin_headers, q="zzz-no-such-thing")["total"] == 0


def test_filters_compose(client, inventory_admin_headers, db, widget, stock_loc):
    receipt = _receipt(client, inventory_admin_headers, widget.id, 6)
    quant = _quant(db, widget.id, stock_loc.id, 6)
    client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "5"},
        headers=inventory_admin_headers,
    )

    narrowed = _moves(
        client,
        inventory_admin_headers,
        product_id=str(widget.id),
        state="done",
        location_id=str(stock_loc.id),
    )
    assert _refs(narrowed) == ["Adjustment"], (
        "the receipt came from Vendors, so the source filter must exclude it"
    )
    assert receipt["name"] not in _refs(narrowed)


# ── Paging, emptiness and tenancy ─────────────────────────────────────────────


def test_paging_never_repeats_or_skips_a_movement(
    client, inventory_admin_headers, widget
):
    """Every line on one validated transfer shares a timestamp, so ordering by
    date alone would let a row swap pages and be shown twice or not at all."""
    for _ in range(3):
        _receipt(client, inventory_admin_headers, widget.id, 1)

    seen = []
    for page_no in (1, 2, 3):
        page = _moves(
            client,
            inventory_admin_headers,
            product_id=str(widget.id),
            size=1,
            page=page_no,
        )
        assert page["total"] == 3
        seen.extend(row["id"] for row in page["items"])

    assert len(set(seen)) == 3, "a row was repeated or skipped across pages"


def test_a_tenant_with_no_movements_gets_an_empty_page_not_an_error(
    client, other_tenant_headers, inventory_admin_headers, widget
):
    """Also the tenancy test: these rows belong to somebody else."""
    _receipt(client, inventory_admin_headers, widget.id, 5)

    resp = client.get("/inventory/moves", headers=other_tenant_headers)
    assert resp.status_code == 200, resp.text
    page = resp.json()
    assert page["total"] == 0
    assert page["items"] == []


def test_an_operator_can_open_the_report(
    client, inventory_user_headers, inventory_admin_headers, widget
):
    """Tracing what happened to a product is reading, not configuration."""
    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)

    page = _moves(client, inventory_user_headers, product_id=str(widget.id))
    assert _refs(page) == [receipt["name"]]


# ── Who acted, and who is answerable ─────────────────────────────────────────
#
# Two different questions, and the report answers both. `user_id` is stamped at
# validate, so it is null on anything not yet done — correct, but on its own it
# left every draft and cancelled row naming nobody at exactly the moment
# somebody needs chasing.


def test_a_draft_movement_names_who_is_responsible_for_it(
    client, inventory_admin_headers, widget
):
    """Nobody has moved the stock, so nobody DID it — but somebody owns it.

    Responsible defaults to whoever created the transfer, so this is never
    empty on a document a person raised.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id, 4, validate=False)

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    row = next(r for r in page["items"] if r["reference"] == receipt["name"])

    assert row["state"] == "draft"
    assert row["user_name"] is None, "nothing has moved, so nobody did it"
    assert row["responsible_name"], f"nobody answerable for a raised document: {row}"
    assert row["responsible_id"] == receipt["user_id"]


def test_a_validated_movement_reports_both(client, inventory_admin_headers, widget):
    """They are separate fields, not a fallback the server picks between.

    Who validated and who is answerable can be different people, and deciding
    which one to show is the screen's job, not this endpoint's.
    """
    receipt = _receipt(client, inventory_admin_headers, widget.id, 4)

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    row = next(r for r in page["items"] if r["reference"] == receipt["name"])

    assert row["user_name"], "somebody validated it"
    assert row["responsible_name"], "and somebody is still answerable for it"


def test_an_adjustment_has_nobody_answerable(
    client, db, inventory_admin_headers, widget, stock_loc
):
    """No transfer, so no Responsible — an adjustment happened or it did not.

    Inventing one here would put a name against a movement nobody was assigned.
    """
    quant = _quant(db, widget.id, stock_loc.id, 6)
    resp = client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "9"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    page = _moves(client, inventory_admin_headers, product_id=str(widget.id))
    row = next(r for r in page["items"] if r["reference"] == "Adjustment")

    assert row["responsible_name"] is None
    assert row["responsible_id"] is None


# ── Who each end is ──────────────────────────────────────────────────────────
# "Vendors → WH/Stock" names a kind of place, not a someone. The row carries
# the partner (or study, or room) for the end that is outside the warehouse,
# and leaves our own shelves alone.


def _partner(db, company_id, name, *, vendor=False, customer=False):
    # A receipt only takes a vendor and a delivery only a customer.
    from api.v1.partners.models import Partner

    row = Partner(
        company_id=company_id,
        name=f"{name} {uuid.uuid4().hex[:6]}",
        is_vendor=vendor,
        is_customer=customer,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_a_receipt_names_the_vendor_it_came_from(
    client, db, seeded_company, inventory_admin_headers, widget
):
    vendor = _partner(db, seeded_company.id, "BioSupply", vendor=True)
    created = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "partner_id": str(vendor.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "3"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    client.post(
        f"/inventory/receipts/{created['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    row = _moves(client, inventory_admin_headers, product_id=str(widget.id))["items"][0]
    assert row["location_party"] == vendor.name
    assert row["location_name"] == "Vendors"
    # Our own shelf is not somebody.
    assert row["location_dest_party"] is None


def test_a_delivery_names_the_customer_it_went_to(
    client, db, seeded_company, inventory_admin_headers, widget, stock_loc
):
    _quant(db, widget.id, stock_loc.id, 5)
    customer = _partner(db, seeded_company.id, "Northfield", customer=True)
    created = client.post(
        "/inventory/deliveries",
        json=with_counterparty(
            {
                "partner_id": str(customer.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "2"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    done = client.post(
        f"/inventory/deliveries/{created['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert done.status_code == 200, done.text

    rows = _moves(client, inventory_admin_headers, product_id=str(widget.id))["items"]
    out = next(r for r in rows if r["reference"] == created["name"])
    assert out["location_dest_party"] == customer.name
    assert out["location_party"] is None


def test_a_transfer_that_named_nobody_falls_back_to_the_location(
    client, db, inventory_admin_headers, widget
):
    """A receipt raised before a vendor was required names nobody."""
    from api.v1.inventory.models import StockPicking

    picking = _receipt(client, inventory_admin_headers, widget.id, 2)
    db.query(StockPicking).filter_by(id=picking["id"]).update({"partner_id": None})
    db.commit()

    row = _moves(client, inventory_admin_headers, product_id=str(widget.id))["items"][0]
    assert row["location_party"] is None
    assert row["location_name"] == "Vendors"


def test_an_adjustment_has_nobody_on_either_end(
    client, db, inventory_admin_headers, widget, stock_loc
):
    quant = _quant(db, widget.id, stock_loc.id, 4)
    client.post(
        f"/inventory/quants/{quant.id}/adjust",
        json={"counted_quantity": "6"},
        headers=inventory_admin_headers,
    )

    rows = _moves(client, inventory_admin_headers, product_id=str(widget.id))["items"]
    assert rows
    assert all(
        r["location_party"] is None and r["location_dest_party"] is None for r in rows
    )


# ── Print is what is on screen ────────────────────────────────────────────────
# Print used to send no filters at all, and the route took only four of the
# eight the screen has — so narrowing the list to one product and pressing
# Print produced the tenant's entire history.


def test_print_takes_every_filter_the_list_takes(
    db, seeded_company, client, inventory_admin_headers, widget, stock_loc
):
    from api.v1.inventory.report_contexts import product_moves_pdf_ctx

    receipt = _receipt(client, inventory_admin_headers, widget.id, 5)
    _receipt(client, inventory_admin_headers, widget.id, 3, validate=False)
    name = db.query(ProductTemplate).filter_by(id=widget.product_tmpl_id).first().name

    ctx = product_moves_pdf_ctx(
        db,
        company_id=seeded_company.id,
        q=name,
        location_dest_id=stock_loc.id,
        states=["done"],
    )

    # The draft receipt is filtered out by state, exactly as on screen.
    assert [item["reference"] for item in ctx["items"]] == [receipt["name"]]
    assert ctx["stats"]["movements"] == 1


def test_print_names_its_filters_at_the_top(
    db, seeded_company, client, inventory_admin_headers, widget, stock_loc
):
    """A printout that says it is a slice cannot be mistaken for the whole."""
    from api.v1.inventory.report_contexts import product_moves_pdf_ctx

    name = db.query(ProductTemplate).filter_by(id=widget.product_tmpl_id).first().name

    ctx = product_moves_pdf_ctx(
        db,
        company_id=seeded_company.id,
        q="PO-MOVES",
        product_id=widget.id,
        location_dest_id=stock_loc.id,
        states=["draft", "confirmed"],
    )

    lines = {f["label"]: f["value"] for f in ctx["meta"]["filters"]}
    assert lines == {
        "Search": "“PO-MOVES”",
        "Product": name,
        "To": "WH/Stock",
        "Status": "Draft, Ready",
    }
    assert ctx["meta"]["filtered"] is True


def test_nothing_on_means_no_filter_lines(db, seeded_company):
    """The template prints "Nothing — every movement" off an empty list."""
    from api.v1.inventory.report_contexts import _move_filter_lines

    assert _move_filter_lines(db, seeded_company.id) == []
    assert _move_filter_lines(db, seeded_company.id, q="   ") == []


def test_the_print_route_accepts_the_screens_filters(
    client, inventory_admin_headers, widget
):
    resp = client.get(
        "/inventory/moves/print",
        params={
            "q": "PO-MOVES",
            "product_id": str(widget.id),
            "state": ["draft", "confirmed", "in_transit"],
            "inline": "true",
        },
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
