"""On-hand read back in batches (NAP-211).

4997 units is the truth and "9 batches + 497" is the sentence a person says.
Both are needed, and only one of them can be the stored value.

**Units are stored; batches are derived.** Every figure downstream —
valuation, reservations, FEFO, reorder points, the ledger — is in units, and
storing a batch count beside them would be a second truth to keep in step. It
would also go stale the first time somebody took three tips out of an open box.

So this computes, never persists. "9 batches + 497" is a reading of 4997
against a product that comes 500 to a batch, worked out when somebody looks.

**Whole batches and a remainder, not a fraction.** "9.994 batches" is
arithmetically correct and operationally useless: nobody walks into a store
room and finds 0.994 of a box. Nine sealed boxes and 497 loose tips is what is
actually on the shelf, and it is what a count sheet has to say.

**One number on the product, not a named pack per batch.** A product tracked by
batches arrives one way — that is what tracking by batch means. The size lives
on the product as `units_per_batch`, so there is nowhere for two deliveries of
the same thing to describe themselves differently.
"""

from __future__ import annotations

from decimal import Decimal
from typing import NamedTuple

_ZERO = Decimal("0")


class BatchBreakdown(NamedTuple):
    """Whole batches, what is left over, and the size they were counted in."""

    batches: int
    loose: Decimal
    units_per_batch: Decimal


def _trim(value: Decimal) -> Decimal:
    """10.000000 reads as 10; 2.5 stays 2.5."""
    return Decimal(str(value or 0)).normalize()


def units_per_batch(variant) -> Decimal | None:
    """The size off the product, or None when it does not have one.

    Reads through the variant to its template, which is where tracking lives —
    so the size sits beside the decision that makes it meaningful.
    """
    if variant is None:
        return None
    template = getattr(variant, "template", None)
    size = getattr(template, "units_per_batch", None)
    if size is None:
        return None
    size = Decimal(str(size))
    return size if size > _ZERO else None


def breakdown(quantity, size) -> BatchBreakdown | None:
    """Split ``quantity`` into whole batches of ``size`` and a remainder.

    Returns None when there is nothing useful to say — no size on the product,
    a size of zero or less, or nothing on hand. A caller that gets None shows
    the plain quantity, which is what every product did before this existed and
    what most will keep doing.

    A size of zero is not an error to raise over: it is a half-filled form on
    a different screen, and refusing to display a quantity because of one would
    take a screen down over a typo somewhere else.
    """
    if size is None:
        return None

    per = Decimal(str(size))
    if per <= _ZERO:
        return None

    total = Decimal(str(quantity or 0))
    if total <= _ZERO:
        return None

    batches = int(total // per)
    loose = total - (batches * per)
    return BatchBreakdown(
        batches=batches, loose=_trim(loose), units_per_batch=_trim(per)
    )


def describe(quantity, size) -> str | None:
    """``9 batches + 497``, or ``10 batches`` when it divides evenly.

    None when there is no size to describe it with, or when less than one full
    batch is left — "0 batches + 300" says less than the number already did.
    """
    split = breakdown(quantity, size)
    if split is None or split.batches == 0:
        return None

    noun = "batch" if split.batches == 1 else "batches"
    if split.loose == _ZERO:
        return f"{split.batches} {noun}"
    return f"{split.batches} {noun} + {split.loose:f}"


def reading(variant, quantity) -> str | None:
    """``describe`` straight off a variant — the shape a serializer wants.

    Six response builders need the same three lines (read the size, hand it to
    ``describe``, tolerate a missing product). Doing it once here is what keeps
    them from drifting into six slightly different answers about the same
    shelf.
    """
    return describe(quantity, units_per_batch(variant))


def to_units(quantity, variant) -> Decimal:
    """Convert a batch-denominated figure into the units everything else uses.

    **The conversion happens here, at the request boundary, and nowhere else.**
    Past this point the stock engine only ever sees units — reservations, FEFO,
    backorders, the ledger and valuation are all in units, and a batch count
    reaching any of them would be a second truth to keep in step.

    Raises ValueError when the product has no batch size, because "5 batches"
    of a thing with no batch size is not a quantity anyone can act on. The
    caller turns that into a 422; failing here rather than guessing a size is
    the point.
    """
    size = units_per_batch(variant)
    if size is None:
        raise ValueError(
            "This product has no batch size, so it cannot be counted in batches."
        )
    return Decimal(str(quantity or 0)) * size


def sizes_for(db, company_id, product_ids) -> dict:
    """Batch size per variant id, for the ones that have one.

    The creation form needs this before anything is saved: a Units/Batches
    toggle on a product that has no batch size is a choice that does not
    exist, and offering it only to 422 afterwards is the shape of mistake this
    module keeps trying to stop making.

    Products without a size are simply absent from the result rather than
    mapped to null — "not in the map" and "has no size" are the same fact and
    one representation is enough.
    """
    from decimal import Decimal

    from api.v1.products.models import ProductTemplate, ProductVariant

    if not product_ids:
        return {}

    rows = (
        db.query(ProductVariant.id, ProductTemplate.units_per_batch)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            ProductVariant.company_id == company_id,
            ProductVariant.id.in_(list(product_ids)),
            ProductTemplate.units_per_batch.isnot(None),
        )
        .all()
    )
    return {
        str(vid): Decimal(str(size))
        for vid, size in rows
        if size is not None and Decimal(str(size)) > 0
    }
