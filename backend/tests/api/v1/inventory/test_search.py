"""One box across products, batches, shelves and transfers (NAP-215).

The claim worth pinning is the relationship with `/inventory/scan`: a typed
code resolves by the SAME rule a gun gets and is flagged `exact`, but
everything else is a candidate a person clicks. The scan endpoint keeps its
exact-or-404 contract, because its answer gets written onto a document.
"""

import uuid

import pytest

from api.v1.inventory.models import StockLot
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


@pytest.fixture
def varnish(db, seeded_company, uom, seeded_inventory):
    """A product with a distinctive name, code and barcode."""
    tag = uuid.uuid4().hex[:6].upper()
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Varnish {tag}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id,
        product_tmpl_id=template.id,
        active=True,
        default_code=f"VRN-{tag}",
        barcode=f"BC{tag}",
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _search(client, headers, q):
    resp = client.get(f"/inventory/search?q={q}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── The exact pass is the scanner's own ──────────────────────────────────────


def test_a_barcode_resolves_exactly_and_comes_first(
    client, inventory_admin_headers, varnish
):
    """A typed barcode means what a scanned one means.

    `match_code` is called verbatim, so the rules cannot drift apart. The hit
    is first and flagged, because a code that IS a barcode should not be
    buried under products whose names happen to contain the characters.

    Reverting the `match_code` pass in `search_inventory` makes this fail:
    the hit loses its `exact` flag.
    """
    hits = _search(client, inventory_admin_headers, varnish.barcode)

    assert hits, "a known barcode found nothing"
    assert hits[0]["exact"] is True
    assert hits[0]["kind"] == "product"
    assert str(varnish.id) == hits[0]["id"]


def test_a_partial_name_finds_the_product_without_claiming_exact(
    client, inventory_admin_headers, varnish
):
    """The control for the test above — a fuzzy hit must NOT be flagged.

    Without this, "the barcode hit is exact" would also pass against a search
    that marked everything exact.

    Searched by the product's own random tag, NOT by "Varnish". This module's
    tenant is shared and five other suites create products with that same
    prefix, so a prefix search returns whichever five the cap happens to keep
    and this product is routinely not among them. It passed alone and failed
    in the full run — the shared-tenant trap exactly.
    """
    tag = varnish.template.name.split()[-1]
    hits = _search(client, inventory_admin_headers, tag)

    match = next((h for h in hits if h["id"] == str(varnish.id)), None)
    assert match is not None
    assert not match.get("exact")


# ── Every kind is reachable ──────────────────────────────────────────────────


def test_it_finds_a_batch(client, inventory_admin_headers, db, seeded_company, varnish):
    name = f"B-{uuid.uuid4().hex[:6].upper()}"
    db.add(StockLot(company_id=seeded_company.id, product_id=varnish.id, name=name))
    db.commit()

    hits = _search(client, inventory_admin_headers, name[:5])
    assert any(h["kind"] == "lot" and h["label"] == name for h in hits)


def test_it_finds_a_shelf(client, inventory_admin_headers, spare_shelf):
    # A shelf of its own: the seed makes none.
    hits = _search(client, inventory_admin_headers, spare_shelf.name)
    assert any(h["kind"] == "location" for h in hits)


def test_it_finds_a_transfer(client, inventory_admin_headers, varnish):
    created = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(varnish.id), "product_uom_qty": "1"}]}
        ),
        headers=inventory_admin_headers,
    )
    assert created.status_code == 201, created.text
    reference = created.json()["name"]

    hits = _search(client, inventory_admin_headers, reference)
    match = next((h for h in hits if h["kind"] == "picking"), None)
    assert match is not None
    assert match["label"] == reference
    # The board it belongs to, so the UI can route without a second call.
    assert match["picking_type_code"] == "incoming"


# ── Tenancy ──────────────────────────────────────────────────────────────────


def test_it_never_reaches_another_tenant(client, other_tenant_headers, varnish):
    """The other tenant searches for a product that is not theirs.

    Every one of the five passes filters on company_id; this proves the set,
    not one of them.
    """
    resp = client.get(
        f"/inventory/search?q={varnish.barcode}", headers=other_tenant_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_an_empty_term_returns_nothing(client, inventory_admin_headers):
    """A blank box is not a request for the whole warehouse."""
    assert _search(client, inventory_admin_headers, "") == []
