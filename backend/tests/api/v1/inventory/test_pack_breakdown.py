"""On-hand read back in batches (NAP-211).

The question this answers, in the reporter's words: a product comes 500 to a
batch, three tips come out of ten batches — what does the shelf say?

    "9 batches + 497"

Not "9.994 batches", which is arithmetically right and operationally useless —
nobody walks into a store room and finds 0.994 of a box.

Units stay the stored value throughout. Everything downstream — valuation,
reservations, FEFO, reorder points, the ledger — is in units, and a stored
batch count beside them would be a second truth to keep in step, stale the
moment somebody opened a box.

The size is one number on the product. A product tracked by batches arrives
one way; that is what tracking by batch means, and a list of named packs would
be somewhere for two answers to disagree.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.inventory.packs import breakdown, describe
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty

D = Decimal


# ── The sentence ─────────────────────────────────────────────────────────────


def test_the_reported_case():
    assert describe(D("4997"), D("500")) == "9 batches + 497"


def test_a_whole_number_of_batches_says_no_remainder():
    """ "10 batches + 0" is a worse sentence than "10 batches"."""
    assert describe(D("5000"), D("500")) == "10 batches"


def test_one_batch_is_singular():
    assert describe(D("500"), D("500")) == "1 batch"


def test_less_than_one_batch_falls_back_to_the_number():
    """ "0 batches + 300" tells you nothing the number did not already."""
    assert describe(D("300"), D("500")) is None


def test_no_size_on_the_product_means_no_sentence():
    """Most products have no batch size. They keep reading as a quantity."""
    assert describe(D("4997"), None) is None


def test_a_fractional_remainder_survives():
    """Units are not always whole — 2.5 litres is a quantity."""
    assert describe(D("1002.5"), D("500")) == "2 batches + 2.5"


# ── The split ────────────────────────────────────────────────────────────────


def test_it_splits_into_whole_batches_and_a_remainder():
    split = breakdown(D("4997"), D("500"))

    assert split.batches == 9
    assert split.loose == D("497")
    assert split.units_per_batch == D("500")


def test_the_parts_add_back_up():
    """The invariant. A breakdown that loses a unit is worse than no breakdown
    — it is a shelf count that silently disagrees with the ledger."""
    for quantity in ("1", "499", "500", "501", "4997", "5000", "12345.75"):
        total = D(quantity)
        split = breakdown(total, D("500"))
        if split is None:
            continue
        assert split.batches * split.units_per_batch + split.loose == total, quantity


# ── The states that must not raise ───────────────────────────────────────────


def test_a_size_of_zero_is_ignored_not_raised():
    """A half-filled form on a different screen must not take this one down.
    Dividing by it would."""
    assert describe(D("4997"), D("0")) is None
    assert breakdown(D("4997"), D("0")) is None


def test_a_negative_size_is_ignored_too():
    assert breakdown(D("4997"), D("-500")) is None


def test_nothing_on_hand_says_nothing():
    """A batch counted down to zero is not "0 batches"."""
    assert describe(D("0"), D("500")) is None
    assert breakdown(D("0"), D("500")) is None


# ── Reading the size off the product ─────────────────────────────────────────


class _Template:
    def __init__(self, units_per_batch=None):
        self.units_per_batch = units_per_batch


class _Variant:
    def __init__(self, units_per_batch=None):
        self.template = _Template(units_per_batch)


def test_the_size_comes_from_the_products_template():
    from api.v1.inventory.packs import units_per_batch

    assert units_per_batch(_Variant(D("500"))) == D("500")
    assert units_per_batch(_Variant(None)) is None
    assert units_per_batch(_Variant(D("0"))) is None
    assert units_per_batch(None) is None


# ── Receiving in batches (NAP-211) ───────────────────────────────────────────
#
# The tests above are pure arithmetic. These go through HTTP, because the thing
# worth pinning is WHERE the conversion happens: once, at the request boundary,
# so that nothing below it ever sees a batch count.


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


def _batched_variant(db, company_id, uom, *, per_batch):
    """A batch-tracked product, with or without a batch size."""
    template = ProductTemplate(
        company_id=company_id,
        name=f"Tips {uuid.uuid4().hex[:4]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
        uom_id=uom.id,
        uom_po_id=uom.id,
        units_per_batch=per_batch,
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


def test_a_receipt_can_be_entered_in_batches(
    client, inventory_admin_headers, db, seeded_company, seeded_inventory, uom
):
    """ "5 batches" of a 500-to-a-batch product stores 2500 units.

    The conversion happens once, at the request boundary. Everything below it —
    reservations, FEFO, backorders, the ledger — reads units and is never told
    a batch existed.

    Reverting the `qty_unit == "batches"` branch in `_add_move` makes this
    fail: the demand comes back as 5 instead of 2500.
    """
    variant = _batched_variant(db, seeded_company.id, uom, per_batch=500)

    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(variant.id),
                        "product_uom_qty": "5",
                        "qty_unit": "batches",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text

    move = resp.json()["moves"][0]
    assert Decimal(move["product_uom_qty"]) == Decimal("2500")
    # And it reads back the way it was typed.
    assert move["demand_packs"] == "5 batches"


def test_units_stay_units(
    client, inventory_admin_headers, db, seeded_company, seeded_inventory, uom
):
    """The control. Without it, the test above would also pass against a
    server that multiplied every receipt by the batch size."""
    variant = _batched_variant(db, seeded_company.id, uom, per_batch=500)

    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(variant.id), "product_uom_qty": "5"}]}
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert Decimal(resp.json()["moves"][0]["product_uom_qty"]) == Decimal("5")


def test_batches_are_refused_on_a_product_with_no_batch_size(
    client, inventory_admin_headers, db, seeded_company, seeded_inventory, uom
):
    """ "5 batches" of a thing with no batch size is not a quantity.

    422 rather than guessing a size — a guess here would put a wrong number on
    a shelf and nothing downstream could tell.
    """
    variant = _batched_variant(db, seeded_company.id, uom, per_batch=None)

    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "moves": [
                    {
                        "product_id": str(variant.id),
                        "product_uom_qty": "5",
                        "qty_unit": "batches",
                    }
                ]
            }
        ),
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "batch size" in resp.text
