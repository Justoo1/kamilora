"""NAP-187 — resolving a scanned code.

A barcode scanner is a keyboard: it types the code and presses Enter. So the
whole backend is one lookup, and what matters is that the lookup is **strict**
and **tenant-scoped**.

* **Exact match only.** A scan is not a search. A fuzzy hit would put the wrong
  product on a document at the moment nobody re-reads the screen.
* **Scoped to the caller's company.** `uq_variant_barcode_per_tenant` makes a
  barcode unique per tenant, *not* globally — an unscoped lookup would return
  another tenant's product, which is the worst possible failure here.
* **Resolution order is deliberate**: barcode, then internal reference, then
  lot, then location. Shelf labels are free text and most likely to collide,
  so they lose every tie.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.v1.inventory.models import LocationUsage, StockLocation, StockLot
from api.v1.inventory.services import recompute_complete_name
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


def _make_variant(
    db,
    company_id,
    uom,
    *,
    barcode=None,
    default_code=None,
    tracking=ProductTracking.none,
    active=True,
):
    category = ProductCategory(
        company_id=company_id, name=f"Cat {uuid.uuid4().hex[:6]}"
    )
    db.add(category)
    db.flush()
    template = ProductTemplate(
        company_id=company_id,
        name=f"P{uuid.uuid4().hex[:6]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=tracking,
        categ_id=category.id,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        active=active,
        barcode=barcode,
        default_code=default_code,
        standard_price=Decimal("0"),
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def token():
    """A per-test string, so codes cannot collide across the shared tenant."""
    return uuid.uuid4().hex[:10].upper()


@pytest.fixture
def scanned(db, seeded_company, uom, token, seeded_inventory):
    return _make_variant(
        db,
        seeded_company.id,
        uom,
        barcode=f"5{token}",
        default_code=f"REF-{token}",
    )


def _scan(client, headers, code):
    return client.get(f"/inventory/scan?code={code}", headers=headers)


# ── Products ──────────────────────────────────────────────────────────────────


def test_a_barcode_resolves_to_its_product(
    client, db, scanned, token, inventory_admin_headers
):
    resp = _scan(client, inventory_admin_headers, f"5{token}")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["kind"] == "product"
    assert body["product_id"] == str(scanned.id)
    assert body["code"] == f"5{token}"
    assert body["tracking"] == "none"
    assert body["archived"] is False


def test_an_internal_reference_resolves_too(
    client, db, scanned, token, inventory_admin_headers
):
    """People scan the shelf-edge label as often as the supplier's barcode."""
    resp = _scan(client, inventory_admin_headers, f"REF-{token}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["kind"] == "product"
    assert resp.json()["product_id"] == str(scanned.id)


def test_case_does_not_matter(client, db, scanned, token, inventory_admin_headers):
    """A Code128 label printed lowercase reads back lowercase."""
    resp = _scan(client, inventory_admin_headers, f"ref-{token}".lower())
    assert resp.status_code == 200, resp.text
    assert resp.json()["product_id"] == str(scanned.id)


def test_a_partial_code_matches_nothing(
    client, db, scanned, token, inventory_admin_headers
):
    """Exact only. A scan is not a search, and a near miss must not resolve."""
    resp = _scan(client, inventory_admin_headers, f"5{token}"[:-2])
    assert resp.status_code == 404, resp.text


def test_an_archived_product_still_resolves_but_says_so(
    client, db, seeded_company, uom, token, seeded_inventory, inventory_admin_headers
):
    """The label is physically on the box. Refusing leaves the operator holding
    goods the system will not name."""
    _make_variant(db, seeded_company.id, uom, barcode=f"ARCH{token}", active=False)
    resp = _scan(client, inventory_admin_headers, f"ARCH{token}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["archived"] is True


def test_a_tracked_product_reports_how_it_is_tracked(
    client, db, seeded_company, uom, token, seeded_inventory, inventory_admin_headers
):
    """The caller needs the mode to know whether to demand a lot next."""
    _make_variant(
        db,
        seeded_company.id,
        uom,
        barcode=f"SER{token}",
        tracking=ProductTracking.serial,
    )
    resp = _scan(client, inventory_admin_headers, f"SER{token}")
    assert resp.json()["tracking"] == "serial"


# ── Lots ──────────────────────────────────────────────────────────────────────


def test_a_lot_number_resolves_to_its_batch(
    client, db, seeded_company, uom, token, seeded_inventory, inventory_admin_headers
):
    variant = _make_variant(db, seeded_company.id, uom, tracking=ProductTracking.lot)
    lot = StockLot(
        company_id=seeded_company.id,
        name=f"BATCH-{token}",
        product_id=variant.id,
        expiration_date=date.today() - timedelta(days=1),
    )
    db.add(lot)
    db.commit()

    resp = _scan(client, inventory_admin_headers, f"BATCH-{token}")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["kind"] == "lot"
    assert body["id"] == str(lot.id)
    # The lot names its product, so the caller can put the right line on.
    assert body["product_id"] == str(variant.id)
    assert body["expired"] is True


# ── Locations ─────────────────────────────────────────────────────────────────


def test_a_location_resolves_by_name_or_by_path(
    client, db, seeded_company, token, seeded_inventory, inventory_admin_headers
):
    parent = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )
    shelf = StockLocation(
        company_id=seeded_company.id,
        name=f"BAY-{token}",
        usage=LocationUsage.internal,
        location_id=parent.id,
    )
    db.add(shelf)
    recompute_complete_name(db, shelf)
    db.commit()
    db.refresh(shelf)

    by_name = _scan(client, inventory_admin_headers, f"BAY-{token}")
    assert by_name.status_code == 200, by_name.text
    assert by_name.json()["kind"] == "location"
    assert by_name.json()["id"] == str(shelf.id)

    by_path = _scan(client, inventory_admin_headers, shelf.complete_name)
    assert by_path.status_code == 200, by_path.text
    assert by_path.json()["id"] == str(shelf.id)


def test_a_virtual_location_is_not_scannable(client, db, inventory_admin_headers):
    """Vendors and Customers are bookkeeping counterparties, not shelves."""
    resp = _scan(client, inventory_admin_headers, "Vendors")
    assert resp.status_code == 404, resp.text


# ── Order of resolution ───────────────────────────────────────────────────────


def test_a_product_wins_over_a_location_with_the_same_code(
    client, db, seeded_company, uom, token, seeded_inventory, inventory_admin_headers
):
    """Shelf labels are free text and lose every tie — a product is what people
    scan most, so it is tried first."""
    shared = f"DUP-{token}"
    variant = _make_variant(db, seeded_company.id, uom, barcode=shared)

    parent = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )
    shelf = StockLocation(
        company_id=seeded_company.id,
        name=shared,
        usage=LocationUsage.internal,
        location_id=parent.id,
    )
    db.add(shelf)
    recompute_complete_name(db, shelf)
    db.commit()

    resp = _scan(client, inventory_admin_headers, shared)
    assert resp.json()["kind"] == "product"
    assert resp.json()["product_id"] == str(variant.id)


# ── Failure ───────────────────────────────────────────────────────────────────


def test_an_unknown_code_is_echoed_back(client, inventory_admin_headers):
    """ "Not found" alone is useless when the operator cannot see what was read.
    Half of these are a mis-scan rather than a missing record."""
    resp = _scan(client, inventory_admin_headers, "NOSUCHCODE-42")
    assert resp.status_code == 404, resp.text
    assert "NOSUCHCODE-42" in resp.json()["message"]


def test_an_empty_scan_is_refused(client, inventory_admin_headers):
    resp = _scan(client, inventory_admin_headers, "")
    assert resp.status_code == 422, resp.text


# ── Tenancy — the failure that matters most ───────────────────────────────────


def test_another_tenants_barcode_is_unknown_here(
    client, db, scanned, token, other_tenant_headers
):
    """A barcode is unique per tenant, NOT globally. An unscoped lookup would
    resolve this and put a stranger's product on the document."""
    resp = _scan(client, other_tenant_headers, f"5{token}")
    assert resp.status_code == 404, resp.text


# ── Permissions ───────────────────────────────────────────────────────────────


def test_an_operator_can_scan(client, db, scanned, token, inventory_user_headers):
    """`read` is enough — scanning identifies, it never writes."""
    assert _scan(client, inventory_user_headers, f"5{token}").status_code == 200
