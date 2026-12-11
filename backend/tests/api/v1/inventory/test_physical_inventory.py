"""Physical Inventory — the on-hand read surface (NAP-132 / S3).

Quants are read-only over HTTP: levels change through receipts, deliveries and
adjustments, never by writing a quant. This covers the list endpoint's shape,
its filters, and the tenancy boundary.
"""

import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest

from api.v1.inventory.models import StockLocation
from api.v1.inventory.services import update_available_quantity
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)


@pytest.fixture
def product_reader_headers(client, db, seeded_company):
    """Reading a product needs the `products` app, not `inventory` — the two
    are separate RBAC apps even though one Inventory shell hosts both."""
    from .conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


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


def _variant(db, company_id, uom, *, name, is_storable=True, code=None):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=is_storable,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id,
        product_tmpl_id=template.id,
        active=True,
        default_code=code,
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _location(db, company_id, path):
    return (
        db.query(StockLocation)
        .filter_by(company_id=company_id, complete_name=path)
        .first()
    )


@pytest.fixture
def stocked(db, seeded_company, uom, seeded_inventory, spare_shelf):
    """Varnish: 10 at WH/Stock, 4 on a shelf beneath it. Screws: untracked, no quants."""
    varnish = _variant(
        db, seeded_company.id, uom, name=f"Varnish {uuid.uuid4().hex[:4]}", code="VRN"
    )
    screws = _variant(
        db,
        seeded_company.id,
        uom,
        name=f"Screws {uuid.uuid4().hex[:4]}",
        is_storable=False,
    )
    stock = _location(db, seeded_company.id, "WH/Stock")
    shelf = spare_shelf  # the seed makes no shelves

    update_available_quantity(db, varnish, stock, 10)
    update_available_quantity(db, varnish, shelf, 4)
    update_available_quantity(db, screws, stock, 50)  # untracked — no row
    db.commit()
    return {"varnish": varnish, "screws": screws, "stock": stock, "shelf": shelf}


def _quants(client, headers, query=""):
    resp = client.get(f"/inventory/quants?size=100{query}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


# ── Listing ───────────────────────────────────────────────────────────────────


def test_lists_on_hand_per_product_and_location(
    client, inventory_admin_headers, stocked
):
    """AC — a product with quants at two locations shows both rows.

    Asked for by product rather than read out of page 1 of everything: the
    tenant is shared and never rolled back, so the quant table grows with every
    test that ever ran, and "the first hundred rows" stopped containing varnish
    long before anything about varnish was wrong.
    """
    rows = _quants(
        client,
        inventory_admin_headers,
        query=f"&product_id={stocked['varnish'].id}",
    )
    assert len(rows) == 2
    by_location = {r["location_name"]: Decimal(r["quantity"]) for r in rows}
    assert by_location["WH/Stock"] == Decimal("10")
    assert by_location[stocked["shelf"].complete_name] == Decimal("4")


def test_rows_carry_display_fields(client, inventory_admin_headers, stocked):
    row = next(
        r
        for r in _quants(client, inventory_admin_headers)
        if r["product_id"] == str(stocked["varnish"].id)
    )
    assert row["product_name"].startswith("Varnish")
    assert row["product_default_code"] == "VRN"
    assert row["product_tmpl_id"] == str(stocked["varnish"].product_tmpl_id)
    assert row["location_name"] is not None


def test_available_equals_quantity_while_nothing_reserves(
    client, inventory_admin_headers, stocked
):
    """Scoped to this fixture's own product, not to every quant in the tenant.

    It used to walk the whole list. That held only by accident: this module's
    tenant is shared and not rolled back, so the moment any other test
    confirmed a delivery — which is what reserves (NAP-189) — a perfectly
    correct hold elsewhere failed this. The claim was always about THIS
    product, which nothing has promised.
    """
    rows = [
        r
        for r in _quants(client, inventory_admin_headers)
        if r["product_id"] == str(stocked["varnish"].id)
    ]
    assert rows, "the fixture's own quants are missing"
    for row in rows:
        assert Decimal(row["reserved_quantity"]) == Decimal("0")
        assert Decimal(row["available_quantity"]) == Decimal(row["quantity"])


def test_untracked_product_never_appears(client, inventory_admin_headers, stocked):
    """AC — an untracked product has no quants, so Physical Inventory omits it."""
    ids = {r["product_id"] for r in _quants(client, inventory_admin_headers)}
    assert str(stocked["screws"].id) not in ids


# ── Filters ───────────────────────────────────────────────────────────────────


def test_filter_by_location(client, inventory_admin_headers, stocked):
    rows = _quants(
        client, inventory_admin_headers, f"&location_id={stocked['shelf'].id}"
    )
    assert rows
    assert all(r["location_name"] == stocked["shelf"].complete_name for r in rows)


def test_filter_by_product(client, inventory_admin_headers, stocked):
    rows = _quants(
        client, inventory_admin_headers, f"&product_id={stocked['varnish'].id}"
    )
    assert len(rows) == 2
    assert all(r["product_id"] == str(stocked["varnish"].id) for r in rows)


def test_search_matches_product_name(client, inventory_admin_headers, stocked):
    rows = _quants(client, inventory_admin_headers, "&q=Varnish")
    assert rows
    assert all("Varnish" in r["product_name"] for r in rows)


def test_search_matches_location_path(client, inventory_admin_headers, stocked):
    name = stocked["shelf"].name
    rows = _quants(client, inventory_admin_headers, f"&q={name}")
    assert rows
    assert all(name in (r["location_name"] or "") for r in rows)


def test_search_matches_internal_reference(client, inventory_admin_headers, stocked):
    rows = _quants(client, inventory_admin_headers, "&q=VRN")
    assert rows
    assert all(r["product_default_code"] == "VRN" for r in rows)


# ── Tenancy & permissions ─────────────────────────────────────────────────────


def test_another_tenant_sees_none_of_it(
    client, inventory_admin_headers, other_tenant_headers, stocked
):
    """AC — a quant in company A is never returned to company B."""
    mine = {r["id"] for r in _quants(client, inventory_admin_headers)}
    theirs = {r["id"] for r in _quants(client, other_tenant_headers)}

    assert mine
    assert mine.isdisjoint(theirs)


def test_read_tier_can_open_physical_inventory(client, inventory_user_headers, stocked):
    resp = client.get("/inventory/quants", headers=inventory_user_headers)
    assert resp.status_code == 200, resp.text


def test_anonymous_access_is_rejected(client, stocked):
    resp = client.get("/inventory/quants")
    assert resp.status_code in (401, 403), resp.text


# ── Batched stock figures ─────────────────────────────────────────────────────


@contextmanager
def _count_selects(db):
    """Collect the SELECTs issued inside the block."""
    from sqlalchemy import event

    statements: list[str] = []

    def _record(conn, cursor, statement, params, context, executemany):
        if statement.strip().upper().startswith("SELECT"):
            statements.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(bind, "before_cursor_execute", _record)


def test_batch_stock_quantities_does_not_scale_with_row_count(
    db, seeded_company, uom, seeded_inventory
):
    """The product list builds a response per row, so stock figures MUST be
    batched — a per-template query would mean ~100 extra round trips per page.

    Asserted as "the query count is the same for 1 template as for 6" rather
    than a fixed number, so adding a genuinely new batched lookup (open moves
    did exactly this in NAP-133) doesn't fail the test while a reintroduced
    N+1 still does.
    """
    from api.v1.products.services import batch_stock_quantities

    stock = _location(db, seeded_company.id, "WH/Stock")
    templates = []
    for i in range(6):
        variant = _variant(
            db, seeded_company.id, uom, name=f"Batch {i} {uuid.uuid4().hex[:4]}"
        )
        update_available_quantity(db, variant, stock, i + 1)
        templates.append(variant.template)
    db.commit()

    # commit() expires every attribute, so touch what the function reads first
    # — otherwise we'd be counting lazy-load refreshes the real list path
    # (rows straight off query.all()) never pays.
    for t in templates:
        _ = (t.id, t.is_storable)

    with _count_selects(db) as one:
        batch_stock_quantities(db, templates[:1])
    with _count_selects(db) as many:
        result = batch_stock_quantities(db, templates)

    assert len(many) == len(one), (
        f"query count grew with row count ({len(one)} -> {len(many)}): "
        "stock figures are no longer batched"
    )
    assert result[templates[5].id]["qty_available"] == Decimal("6")


def test_batch_skips_the_query_entirely_when_nothing_is_tracked(
    db, seeded_company, uom, seeded_inventory
):
    from api.v1.products.services import batch_stock_quantities

    untracked = _variant(
        db,
        seeded_company.id,
        uom,
        name=f"Untracked {uuid.uuid4().hex[:4]}",
        is_storable=False,
    )
    db.commit()

    template = untracked.template
    _ = (template.id, template.is_storable)

    with _count_selects(db) as selects:
        result = batch_stock_quantities(db, [template])

    assert not selects, "untracked products must not touch the quant table"
    assert result[template.id]["qty_available"] == Decimal("0")


# ── Product payload integration ───────────────────────────────────────────────


def test_product_response_reports_on_hand(client, product_reader_headers, stocked):
    """The product list's "Quantity on Hand" column binds to this."""
    resp = client.get(
        f"/products/{stocked['varnish'].product_tmpl_id}",
        headers=product_reader_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert Decimal(body["qty_available"]) == Decimal("14")
    assert Decimal(body["virtual_available"]) == Decimal("14")


# ── The note on the product's thread (NAP-210) ───────────────────────────────
#
# Adjusting and relocating already leave a stock move, and Product Moves
# reports it — but a movement row says *what* happened and never *why*. "Three
# went missing" and "three were written off after the freezer failed" are the
# same row, and only one answers the question asked six weeks later.


def _notes(db, variant):
    """Chatter on the product this variant belongs to, newest first."""
    from api.v1.chatter.models import Message

    return [
        m.body
        for m in db.query(Message)
        .filter_by(res_model="product.template", res_id=variant.product_tmpl_id)
        .order_by(Message.created_at.desc())
        .all()
        if m.body
    ]


def test_an_adjustment_says_what_it_corrected(
    client, db, inventory_admin_headers, stocked
):
    varnish = stocked["varnish"]
    quant = next(
        r
        for r in _quants(client, inventory_admin_headers, f"&product_id={varnish.id}")
        if r["location_name"] == "WH/Stock"
    )

    resp = client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "7"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    note = _notes(db, varnish)[0]
    assert "WH/Stock" in note
    assert "10 → 7" in note
    assert "3 written off" in note


def test_stock_found_reads_as_found_not_lost(
    client, db, inventory_admin_headers, stocked
):
    """The direction is the whole point of the sentence."""
    varnish = stocked["varnish"]
    quant = next(
        r
        for r in _quants(client, inventory_admin_headers, f"&product_id={varnish.id}")
        if r["location_name"] == "WH/Stock"
    )

    client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "12"},
        headers=inventory_admin_headers,
    )

    assert "found" in _notes(db, varnish)[0]


def test_counting_what_you_expected_says_nothing(
    client, db, inventory_admin_headers, stocked
):
    """Otherwise the corrections that matter get buried under a run of
    "nothing changed"."""
    varnish = stocked["varnish"]
    quant = next(
        r
        for r in _quants(client, inventory_admin_headers, f"&product_id={varnish.id}")
        if r["location_name"] == "WH/Stock"
    )
    before = len(_notes(db, varnish))

    client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": quant["quantity"]},
        headers=inventory_admin_headers,
    )

    assert len(_notes(db, varnish)) == before


def test_a_relocation_names_both_shelves(
    client, db, inventory_admin_headers, stocked, spare_shelf
):
    varnish = stocked["varnish"]
    quant = next(
        r
        for r in _quants(client, inventory_admin_headers, f"&product_id={varnish.id}")
        if r["location_name"] == "WH/Stock"
    )

    resp = client.post(
        f"/inventory/quants/{quant['id']}/relocate",
        json={"location_dest_id": str(spare_shelf.id), "quantity": "4"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    note = _notes(db, varnish)[0]
    assert "Relocated 4" in note
    assert "WH/Stock" in note
    assert spare_shelf.complete_name in note


def test_the_note_does_not_subscribe_you_to_the_product(
    client, db, inventory_admin_headers, stocked
):
    """Correcting a count must not put you on a product's whole future thread.
    Odoo's message_notify semantics — the author is shown, not enrolled."""
    from api.v1.chatter.models import Follower

    varnish = stocked["varnish"]
    quant = next(
        r
        for r in _quants(client, inventory_admin_headers, f"&product_id={varnish.id}")
        if r["location_name"] == "WH/Stock"
    )

    client.post(
        f"/inventory/quants/{quant['id']}/adjust",
        json={"counted_quantity": "6"},
        headers=inventory_admin_headers,
    )

    followers = (
        db.query(Follower)
        .filter_by(res_model="product.template", res_id=varnish.product_tmpl_id)
        .count()
    )
    assert followers == 0
