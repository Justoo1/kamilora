"""The Inventory lists page in the database, and filter before they page.

Each board used to load every row it could ever show and slice out fifty, and
the screens walked every page to filter in the browser. With a few hundred
transfers and a thousand stock rows that took over a minute to open Physical
Inventory. Two properties are pinned here for each list:

* **A page is a page.** `size` rows, a `total` for the whole filtered set, and
  no row on two pages.
* **Filters run before paging.** Page 2 of "late" is the second page of late
  transfers, not whatever late ones happen to fall on page 2 of everything.

The tenant is shared and never rolled back, so every test narrows to rows it
made itself — a unique token in the source document, or a shelf of its own.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.v1.inventory.models import LocationUsage, StockLocation
from api.v1.inventory.services import recompute_complete_name, update_available_quantity
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty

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


def _variant(db, company_id, uom, name, *, tracking=ProductTracking.none):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=True,
        tracking=tracking,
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


def _shelf(db, company_id, label):
    stock = (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name="WH/Stock")
        .one()
    )
    row = StockLocation(
        company_id=company_id,
        name=f"{label} {uuid.uuid4().hex[:6]}",
        usage=LocationUsage.internal,
        location_id=stock.id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def product(db, seeded_company, uom, seeded_inventory):
    return _variant(db, seeded_company.id, uom, f"Paged {uuid.uuid4().hex[:6]}")


@pytest.fixture
def vendor(db, seeded_company):
    from api.v1.partners.models import Partner

    partner = Partner(
        company_id=seeded_company.id,
        name=f"Pagevendor {uuid.uuid4().hex[:8]}",
        is_vendor=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _get(client, headers, url):
    resp = client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _receipt(client, headers, product, origin, **over):
    body = {
        "origin": origin,
        "moves": [{"product_id": str(product.id), "product_uom_qty": "10"}],
        **over,
    }
    resp = client.post(
        "/inventory/receipts", json=with_counterparty(body), headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── Transfers ─────────────────────────────────────────────────────────────────


def test_a_board_pages_without_repeating_a_row(
    client, product, inventory_admin_headers
):
    token = f"PG-{uuid.uuid4().hex[:8]}"
    made = {
        _receipt(client, inventory_admin_headers, product, f"{token}-{i}")["id"]
        for i in range(7)
    }

    pages = [
        _get(
            client,
            inventory_admin_headers,
            f"/inventory/receipts?q={token}&size=3&page={n}",
        )
        for n in (1, 2, 3)
    ]

    assert [p["total"] for p in pages] == [7, 7, 7]
    assert [p["pages"] for p in pages] == [3, 3, 3]
    assert [len(p["items"]) for p in pages] == [3, 3, 1]
    seen = [row["id"] for p in pages for row in p["items"]]
    assert len(seen) == len(set(seen)) == 7
    assert set(seen) == made


def test_the_search_box_finds_the_partner_on_any_page(
    client, product, vendor, inventory_admin_headers
):
    """The board's one box also searches the partner (NAP-216). It used to do
    that in the browser, over the rows already loaded — now the server answers
    it, so a vendor's receipts are found wherever they sit in the history."""
    mine = _receipt(
        client,
        inventory_admin_headers,
        product,
        f"PO-{uuid.uuid4().hex[:6]}",
        partner_id=str(vendor.id),
    )

    page = _get(client, inventory_admin_headers, f"/inventory/receipts?q={vendor.name}")

    assert [row["id"] for row in page["items"]] == [mine["id"]]
    assert page["items"][0]["partner_name"] == vendor.name


def test_state_is_repeatable(client, product, inventory_admin_headers):
    token = f"ST-{uuid.uuid4().hex[:8]}"
    draft = _receipt(client, inventory_admin_headers, product, f"{token}-a")
    done = _receipt(client, inventory_admin_headers, product, f"{token}-b")
    resp = client.post(
        f"/inventory/receipts/{done['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    only_done = _get(
        client, inventory_admin_headers, f"/inventory/receipts?q={token}&state=done"
    )
    both = _get(
        client,
        inventory_admin_headers,
        f"/inventory/receipts?q={token}&state=draft&state=done",
    )

    assert [r["id"] for r in only_done["items"]] == [done["id"]]
    assert {r["id"] for r in both["items"]} == {draft["id"], done["id"]}


def test_late_is_open_work_scheduled_before_today(
    client, product, inventory_admin_headers
):
    """The same rule the Overview card counts by, so the card's number and the
    list it links to agree."""
    token = f"LT-{uuid.uuid4().hex[:8]}"
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    late = _receipt(
        client, inventory_admin_headers, product, f"{token}-a", scheduled_date=yesterday
    )
    _receipt(
        client, inventory_admin_headers, product, f"{token}-b", scheduled_date=tomorrow
    )
    finished = _receipt(
        client, inventory_admin_headers, product, f"{token}-c", scheduled_date=yesterday
    )
    client.post(
        f"/inventory/receipts/{finished['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    page = _get(
        client, inventory_admin_headers, f"/inventory/receipts?q={token}&view=late"
    )

    assert [r["id"] for r in page["items"]] == [late["id"]]
    assert page["total"] == 1


def test_backorders_are_the_open_ones_left_behind(
    client, product, inventory_admin_headers
):
    token = f"BO-{uuid.uuid4().hex[:8]}"
    receipt = _receipt(client, inventory_admin_headers, product, token)
    line = receipt["moves"][0]["move_lines"][0]
    client.patch(
        f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
        json={"qty_done": "4"},
        headers=inventory_admin_headers,
    )
    resp = client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    page = _get(
        client,
        inventory_admin_headers,
        f"/inventory/receipts?q={token}&view=backorders",
    )

    assert page["total"] == 1
    assert page["items"][0]["backorder_id"] == receipt["id"]


# ── Physical Inventory ────────────────────────────────────────────────────────


@pytest.fixture
def shelves(db, seeded_company, uom, seeded_inventory):
    """Two shelves of our own, three products across them."""
    a = _shelf(db, seeded_company.id, "Paging A")
    b = _shelf(db, seeded_company.id, "Paging B")
    token = uuid.uuid4().hex[:6]
    p1 = _variant(db, seeded_company.id, uom, f"Alpha {token}")
    p2 = _variant(db, seeded_company.id, uom, f"Bravo {token}")
    p3 = _variant(db, seeded_company.id, uom, f"Charlie {token}")
    update_available_quantity(db, p1, a, 10)
    update_available_quantity(db, p2, a, 5)
    update_available_quantity(db, p1, b, 2)
    update_available_quantity(db, p3, b, 7)
    db.commit()
    return {"a": a, "b": b, "token": token, "p1": p1, "p2": p2, "p3": p3}


def test_physical_inventory_pages_by_row(client, shelves, inventory_admin_headers):
    token = shelves["token"]
    first = _get(
        client, inventory_admin_headers, f"/inventory/quants?q={token}&size=3&page=1"
    )
    second = _get(
        client, inventory_admin_headers, f"/inventory/quants?q={token}&size=3&page=2"
    )

    assert first["total"] == 4
    assert len(first["items"]) == 3
    assert len(second["items"]) == 1
    ids = [r["id"] for r in first["items"] + second["items"]]
    assert len(set(ids)) == 4


def test_the_summary_speaks_for_every_row_not_the_page(
    client, shelves, inventory_admin_headers
):
    summary = _get(
        client,
        inventory_admin_headers,
        f"/inventory/quants/summary?q={shelves['token']}",
    )

    assert summary["rows"] == 4
    assert Decimal(summary["quantity"]) == Decimal("24")
    assert Decimal(summary["available_quantity"]) == Decimal("24")


def test_grouping_pages_by_group_with_whole_subtotals(
    client, shelves, inventory_admin_headers
):
    """Alpha sits on both shelves. Paged by row, its two rows could land on two
    pages and each page would print a different "subtotal" for it."""
    token = shelves["token"]
    first = _get(
        client,
        inventory_admin_headers,
        f"/inventory/quants/groups?by=product&q={token}&size=2&page=1",
    )
    second = _get(
        client,
        inventory_admin_headers,
        f"/inventory/quants/groups?by=product&q={token}&size=2&page=2",
    )

    assert first["total"] == 3
    labels = [g["label"] for g in first["items"] + second["items"]]
    assert labels == [f"Alpha {token}", f"Bravo {token}", f"Charlie {token}"]

    alpha = first["items"][0]
    assert Decimal(alpha["quantity"]) == Decimal("12")
    assert len(alpha["rows"]) == 2
    assert {r["location_id"] for r in alpha["rows"]} == {
        str(shelves["a"].id),
        str(shelves["b"].id),
    }


def test_grouping_by_location(client, shelves, inventory_admin_headers):
    page = _get(
        client,
        inventory_admin_headers,
        f"/inventory/quants/groups?by=location&q={shelves['token']}",
    )

    by_label = {g["label"]: g for g in page["items"]}
    shelf_a = by_label[shelves["a"].complete_name]
    assert Decimal(shelf_a["quantity"]) == Decimal("15")
    assert len(shelf_a["rows"]) == 2
    assert Decimal(by_label[shelves["b"].complete_name]["quantity"]) == Decimal("9")


def test_a_batch_number_finds_its_row(
    client, db, seeded_company, uom, seeded_inventory, inventory_admin_headers
):
    from api.v1.inventory.lots import get_or_create_lot

    shelf = _shelf(db, seeded_company.id, "Batch")
    item = _variant(
        db,
        seeded_company.id,
        uom,
        f"Tracked {uuid.uuid4().hex[:6]}",
        tracking=ProductTracking.lot,
    )
    lot = get_or_create_lot(db, seeded_company.id, item, f"LOT-{uuid.uuid4().hex[:8]}")
    update_available_quantity(db, item, shelf, 3, lot_id=lot.id)
    db.commit()

    page = _get(client, inventory_admin_headers, f"/inventory/quants?q={lot.name}")

    assert [r["lot_name"] for r in page["items"]] == [lot.name]
