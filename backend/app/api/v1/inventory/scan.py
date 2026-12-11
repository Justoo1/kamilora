"""Resolving one scanned code (NAP-187 / S9).

**A barcode scanner is a keyboard.** It types the code and presses Enter. There
is no device API, no driver and no permission to ask for — which is why this
whole story is one lookup and a focused input, and why it works with the same
Zebra and Dymo hardware inFlow supports.

**Exact match only, and that is the point.** A scan is not a search. A fuzzy hit
would put the wrong product on a document with the operator's hands full of
goods and their eyes on the shelf, which is precisely when nobody re-reads the
screen. Anything that is not an exact match is "not found", and the code that
failed is echoed back so they can see what the gun actually read.

**Read-only.** Scanning identifies something; it never writes. What the caller
then does with the answer — add a line, bump a quantity, change the shelf — goes
through the same endpoints a mouse would use, so every rule already written
still applies.

Resolution order matters. A product is what people scan most, so it is tried
first; a location last, because location labels are the ones most likely to
collide with a supplier's own numbering.
"""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import LocationUsage, StockLocation, StockLot
from .schemas import ScanResult


def _exact(column, code: str):
    """Case-insensitive but otherwise exact.

    Scanners are consistent about characters and inconsistent about case —
    a Code128 label printed lowercase reads back lowercase. Nothing else about
    the comparison is loosened.
    """
    return func.lower(column) == code.lower()


def resolve_scan(db: Session, company_id: UUID, code: str) -> ScanResult:
    """What is this code? Product, lot, location, or a 404 naming what was read."""
    code = (code or "").strip()
    if not code:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nothing was scanned.",
        )

    found = match_code(db, company_id, code)
    if found is None:
        # Echo the code back. "Not found" on its own is useless when the
        # operator cannot see what the gun read — half of these are a mis-scan,
        # not a missing record.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nothing here matches '{code}'.",
        )
    return found


def match_code(db: Session, company_id: UUID, code: str) -> ScanResult | None:
    """The lookup itself, answering None rather than raising.

    Split out for the inventory search box, which has to ask without a miss
    being an error. The rules must not be duplicated: a typed code that
    resolved differently from the same characters from a gun would be its own
    kind of bug.
    """
    from api.v1.products.models import ProductVariant
    from api.v1.products.services import _variant_display_name

    from .lots import tracking_of

    code = (code or "").strip()
    if not code:
        return None

    # 1. A product's barcode — the overwhelmingly common case.
    # 2. Its internal reference. People scan those too, because the label on the
    #    shelf edge is often the internal code rather than the supplier's.
    #
    # Scoped to the tenant: `uq_variant_barcode_per_tenant` makes a barcode
    # unique per company, NOT globally, so an unscoped lookup would happily
    # return another tenant's product.
    for column in (ProductVariant.barcode, ProductVariant.default_code):
        variant = (
            db.query(ProductVariant)
            .filter(
                ProductVariant.company_id == company_id,
                _exact(column, code),
            )
            .first()
        )
        if variant is not None:
            template = variant.template
            return ScanResult(
                code=code,
                kind="product",
                id=variant.id,
                label=_variant_display_name(template, variant),
                product_id=variant.id,
                product_tmpl_id=template.id,
                default_code=variant.default_code,
                barcode=variant.barcode,
                tracking=tracking_of(variant),
                # An archived product still has its label physically on the box,
                # so the scan resolves — with a warning rather than a refusal.
                # Refusing would leave the operator holding goods the system
                # will not name.
                archived=not variant.active,
            )

    # 3. A lot or serial number. After products because a batch number is more
    #    likely to collide with something than a barcode is.
    lot = (
        db.query(StockLot)
        .filter(StockLot.company_id == company_id, _exact(StockLot.name, code))
        .first()
    )
    if lot is not None:
        from datetime import date

        variant = lot.product
        return ScanResult(
            code=code,
            kind="lot",
            id=lot.id,
            label=lot.name,
            product_id=lot.product_id,
            product_tmpl_id=variant.product_tmpl_id,
            product_name=_variant_display_name(variant.template, variant),
            tracking=tracking_of(variant),
            expiration_date=lot.expiration_date,
            expired=bool(lot.expiration_date and lot.expiration_date < date.today()),
        )

    # 4. A location, by its own name or its full path. Last, because shelf
    #    labels are free text and the most likely to collide.
    location = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id == company_id,
            StockLocation.usage == LocationUsage.internal,
        )
        .filter(
            _exact(StockLocation.name, code) | _exact(StockLocation.complete_name, code)
        )
        .first()
    )
    if location is not None:
        return ScanResult(
            code=code,
            kind="location",
            id=location.id,
            label=location.complete_name or location.name,
        )

    return None
