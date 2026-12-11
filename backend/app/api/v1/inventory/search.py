"""One box that finds anything in the warehouse (NAP-215).

Six list screens each grew their own search input, and none of them could find
a thing that was not already on that screen. This is the one that can: type a
product name, a batch number, a shelf, a transfer reference or a barcode, and
get back what it is and where to go.

**A typed code resolves exactly like a scanned one.** The first pass is
``scan.match_code`` verbatim — the same exact, case-insensitive, company-scoped
rule a barcode gun gets. A typed code that resolved differently from the same
characters from a gun would be its own kind of bug, so the rule lives in one
place and this calls it.

**But this is not a scanner, and the difference matters.** ``/inventory/scan``
answers exactly or 404s, because its answer gets written onto a document and a
fuzzy hit would put the wrong product on a receipt at the moment nobody
re-reads the screen. Everything this returns beyond the first exact hit is a
*candidate a human clicks*. It is never handed to a write path, which is why
this is a separate endpoint rather than a ``?fuzzy=`` flag on that one — one
URL that is sometimes safe to write from and sometimes not is precisely the
bug that docstring exists to prevent.

**Not quants, and not moves.** A quant is the answer to a product hit (this
product × that shelf), not a row of its own. Movement history has its own
screen with a real filter set, and it is the only list in the module that pages
in SQL — pulling it in here would make a type-ahead scan the whole ledger.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

# How many of each kind to offer before the list stops being scannable. Small
# on purpose: a search box that returns forty things has not answered anything.
_PER_KIND = 5


def _like(column, term: str):
    return column.ilike(f"%{term}%")


def search_inventory(
    db: Session, company_id: UUID, *, q: str, limit: int = 8
) -> list[dict]:
    """Best guesses at what ``q`` means, exact match first.

    Returns plain dicts rather than a schema object because the shapes differ
    per kind and a union type here would be four models to keep in step with
    one screen.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant
    from api.v1.products.services import _variant_display_name

    from .models import StockLocation, StockLot, StockPicking
    from .scan import match_code

    term = (q or "").strip()
    if not term:
        return []

    hits: list[dict] = []
    seen: set[tuple[str, UUID]] = set()

    def add(kind: str, row_id: UUID, label: str, **extra) -> None:
        key = (kind, row_id)
        if key in seen or len(hits) >= limit:
            return
        seen.add(key)
        hits.append({"kind": kind, "id": row_id, "label": label, **extra})

    # ── 1. Exact, by the scanner's own rules ─────────────────────────────────
    # Whatever a gun would resolve this to comes first and says so, because a
    # code that IS a barcode should not be buried under three products whose
    # names happen to contain the digits.
    exact = match_code(db, company_id, term)
    if exact is not None:
        add(
            exact.kind,
            exact.id,
            exact.label,
            exact=True,
            product_id=exact.product_id,
            product_tmpl_id=exact.product_tmpl_id,
        )

    # ── 2. Products, by name, reference or barcode ───────────────────────────
    variants = (
        db.query(ProductVariant)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            ProductVariant.company_id == company_id,
            or_(
                _like(ProductTemplate.name, term),
                _like(ProductVariant.default_code, term),
                _like(ProductVariant.barcode, term),
            ),
        )
        .limit(_PER_KIND)
        .all()
    )
    for variant in variants:
        add(
            "product",
            variant.id,
            _variant_display_name(variant.template, variant),
            product_id=variant.id,
            product_tmpl_id=variant.product_tmpl_id,
            default_code=variant.default_code,
            archived=not variant.active,
        )

    # ── 3. Batches and serials ───────────────────────────────────────────────
    lots = (
        db.query(StockLot)
        .filter(
            StockLot.company_id == company_id,
            or_(_like(StockLot.name, term), _like(StockLot.ref, term)),
        )
        .limit(_PER_KIND)
        .all()
    )
    for lot in lots:
        variant = lot.product
        add(
            "lot",
            lot.id,
            lot.name,
            product_id=lot.product_id,
            product_name=(
                _variant_display_name(variant.template, variant)
                if variant is not None
                else None
            ),
            expiration_date=lot.expiration_date,
        )

    # ── 4. Shelves ───────────────────────────────────────────────────────────
    locations = (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id == company_id,
            or_(
                _like(StockLocation.name, term),
                _like(StockLocation.complete_name, term),
            ),
        )
        .limit(_PER_KIND)
        .all()
    )
    for location in locations:
        add("location", location.id, location.complete_name or location.name)

    # ── 5. Transfers ─────────────────────────────────────────────────────────
    # Last because a reference is the thing people are most likely to know
    # exactly, and an exact one was already caught above by a different route
    # — this catches the half-remembered "the one ending 47".
    pickings = (
        db.query(StockPicking)
        .filter(
            StockPicking.company_id == company_id,
            or_(_like(StockPicking.name, term), _like(StockPicking.origin, term)),
        )
        .order_by(StockPicking.created_at.desc())
        .limit(_PER_KIND)
        .all()
    )
    for picking in pickings:
        add(
            "picking",
            picking.id,
            picking.name,
            picking_type_code=(
                picking.picking_type_code.value
                if picking.picking_type_code is not None
                else None
            ),
            state=picking.state.value if picking.state is not None else None,
            origin=picking.origin,
        )

    return hits
