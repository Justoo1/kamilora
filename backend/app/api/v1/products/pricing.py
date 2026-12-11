"""PROD-303a — the §5.3 price-resolution engine (`_compute_price_rule`,
product_pricelist.py:78-239, 579-608).

The 9 steps, faithfully:

1. Candidate rules in ONE query per batch (template/variant/category-with-
   ancestors OR-NULL filters, inclusive datetime window, active only).
2. Ordering = the model order: ``applied_on ASC`` (variant < product <
   category < global), ``min_quantity DESC``, category complete_name DESC
   (Odoo's depth proxy), newest-first. First passing rule wins.
3. Quantity converted into the product's default UoM; an incompatible UoM
   is silently swallowed (raw qty used).
4. Per-product filters incl. the Q9 template-duality: a variant-scoped rule
   matches a TEMPLATE only when it has exactly one active variant and it is
   that variant.
5. Base price: ``pricelist`` recurses with a visited-set (a cycle → 400,
   D-8); ``list_price`` = catalog price + variant price_extra;
   ``standard_price`` reads cost with ELEVATED privileges (D-13 — the raw
   cost never leaves this module, only the derived sale price does).
6. FX removed — the platform is single-currency (USD default), so the base
   price flows straight into the formula with no conversion.
7. fixed → default-UoM→requested-UoM; percentage; formula in the exact
   order (limit → discount → float_round → surcharge → min/max margin),
   zero values falsy-skipped.
8. No matching rule → plain list price, rule id None.
9. The result is a UNIT price in the requested UoM (quantity only selects
   the rule).
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from core.rounding import float_round

from .models import (
    Pricelist,
    PricelistItem,
    ProductCategory,
    ProductTemplate,
    ProductVariant,
    UoM,
)
from .services import _variant_price_extra, convert_price, convert_quantity

CYCLE_MESSAGE = (
    "The pricelist formula chain contains a cycle; fix the base pricelist references."
)


def _as_decimal(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _template_of(product) -> ProductTemplate:
    return product if isinstance(product, ProductTemplate) else product.template


def _price_compute(
    db: Session, product, price_type: str, price_uom: UoM | None
) -> Decimal:
    """`price_compute` (product.py:641-668): list_price includes the
    variant's price_extra; standard_price is read with elevated privileges
    (sudo-equivalent — D-13). Returned in `price_uom`."""
    template = _template_of(product)
    is_template = isinstance(product, ProductTemplate)

    if price_type == "standard_price":
        if is_template:
            active = [v for v in template.variants if v.active]
            value = active[0].standard_price if len(active) == 1 else Decimal("0")
        else:
            value = product.standard_price or Decimal("0")
    else:  # list_price
        value = template.list_price or Decimal("0")
        if not is_template:
            value = value + _variant_price_extra(product)

    return _as_decimal(convert_price(_as_decimal(value), template.uom, price_uom))


def _transform_price(
    rule: PricelistItem, price: Decimal, template: ProductTemplate, price_uom
) -> Decimal:
    """`_compute_price` (product_pricelist.py:579-608) — §5.3 step 7."""

    def to_price_uom(amount: Decimal) -> Decimal:
        return _as_decimal(convert_price(_as_decimal(amount), template.uom, price_uom))

    compute = rule.compute_price.value
    if compute == "fixed":
        return to_price_uom(rule.fixed_price or Decimal("0"))
    if compute == "percentage":
        pct = _as_decimal(rule.percent_price or 0)
        return (price - price * pct / Decimal("100")) or Decimal("0")

    # complete formula — exact order, zero values falsy-skipped
    price_limit = price
    discount = rule.price_discount or Decimal("0")
    price = (price - price * discount / Decimal("100")) or Decimal("0")
    if rule.price_round:
        price = float_round(price, precision_rounding=rule.price_round)
    if rule.price_surcharge:
        price += to_price_uom(rule.price_surcharge)
    if rule.price_min_margin:
        price = max(price, price_limit + to_price_uom(rule.price_min_margin))
    if rule.price_max_margin:
        price = min(price, price_limit + to_price_uom(rule.price_max_margin))
    return price


def _candidate_rules(
    db: Session,
    company_id: UUID,
    pricelist: Pricelist,
    date: datetime,
    tmpl_ids: list,
    variant_ids: list,
    categ_ids: list,
) -> list[PricelistItem]:
    """§5.3 step 1 — ONE query for the whole batch, ordered per step 2."""
    return (
        db.query(PricelistItem)
        .outerjoin(ProductCategory, PricelistItem.categ_id == ProductCategory.id)
        .filter(
            PricelistItem.company_id == company_id,
            PricelistItem.pricelist_id == pricelist.id,
            PricelistItem.active.is_(True),
            or_(
                PricelistItem.product_tmpl_id.is_(None),
                PricelistItem.product_tmpl_id.in_(tmpl_ids),
            ),
            or_(
                PricelistItem.product_id.is_(None),
                PricelistItem.product_id.in_(variant_ids),
            ),
            or_(
                PricelistItem.categ_id.is_(None),
                PricelistItem.categ_id.in_(categ_ids),
            ),
            or_(PricelistItem.date_start.is_(None), PricelistItem.date_start <= date),
            or_(PricelistItem.date_end.is_(None), PricelistItem.date_end >= date),
        )
        .order_by(
            PricelistItem.applied_on,  # enum declared ascending (§4.13)
            PricelistItem.min_quantity.desc(),
            ProductCategory.complete_name.desc(),  # depth proxy
            PricelistItem.created_at.desc(),  # id DESC — newest wins
        )
        .all()
    )


def _category_matches(template: ProductTemplate, rule_categ_id) -> bool:
    """Category rules match the product's category or ANY ancestor."""
    category = template.category
    while category is not None:
        if category.id == rule_categ_id:
            return True
        category = category.parent
    return False


def compute_price_rule(
    db: Session,
    *,
    company_id: UUID,
    pricelist: Pricelist,
    products: list,
    quantity: Decimal = Decimal("1"),
    partner_id: UUID | None = None,
    date: datetime | None = None,
    uom_id: UUID | None = None,
    _visited: frozenset | None = None,
) -> dict[UUID, tuple[Decimal, UUID | None]]:
    """Returns {product_id: (unit_price, matched_rule_id | None)} in the
    PRICELIST currency. `products` is a mono-type batch of templates or
    variants. `partner_id` never changes rule filtering here (customer
    rules carry no partner scope in this module)."""
    del partner_id  # kept for signature fidelity with the Odoo tuple
    if not products:
        return {}
    if date is None:
        date = datetime.now(UTC)
    visited = frozenset(_visited or ()) | {pricelist.id}
    quantity = _as_decimal(quantity)

    requested_uom = db.get(UoM, uom_id) if uom_id is not None else None

    # Batch scoping (§5.3 step 1).
    categ_ids: set = set()
    for product in products:
        category = _template_of(product).category
        while category is not None:
            categ_ids.add(category.id)
            category = category.parent

    is_template = isinstance(products[0], ProductTemplate)
    if is_template:
        tmpl_ids = [p.id for p in products]
        variant_ids = [v.id for p in products for v in p.variants]
    else:
        variant_ids = [p.id for p in products]
        tmpl_ids = list({p.product_tmpl_id for p in products})

    items = _candidate_rules(
        db, company_id, pricelist, date, tmpl_ids, variant_ids, list(categ_ids)
    )

    results: dict[UUID, tuple[Decimal, UUID | None]] = {}
    for product in products:
        template = _template_of(product)
        price_uom = requested_uom or template.uom

        # Step 3 — qty in the product's default UoM; incompatible UoMs are
        # silently swallowed (raw qty used).
        qty_in_product_uom = quantity
        if requested_uom is not None and requested_uom.id != template.uom_id:
            qty_in_product_uom = _as_decimal(
                convert_quantity(
                    quantity, requested_uom, template.uom, raise_if_failure=False
                )
            )

        price = _price_compute(db, product, "list_price", price_uom)
        suitable: PricelistItem | None = None

        for rule in items:
            # Step 4a — quantity break (default UoM).
            if rule.min_quantity and qty_in_product_uom < rule.min_quantity:
                continue
            # Steps 4b/4c — template duality (Q9) / variant matching.
            if is_template:
                if rule.product_tmpl_id and rule.product_tmpl_id != product.id:
                    continue
                if rule.product_id:
                    active_variants = [v for v in template.variants if v.active]
                    if not (
                        len(active_variants) == 1
                        and active_variants[0].id == rule.product_id
                    ):
                        continue
            else:
                if (
                    rule.product_tmpl_id
                    and rule.product_tmpl_id != product.product_tmpl_id
                ):
                    continue
                if rule.product_id and rule.product_id != product.id:
                    continue
            # Step 4d — category or any ancestor.
            if rule.categ_id and not _category_matches(template, rule.categ_id):
                continue

            # Step 5 — base price.
            if rule.base.value == "pricelist" and rule.base_pricelist_id:
                if rule.base_pricelist_id in visited:
                    # D-8: Odoo only guards direct self-reference; deeper
                    # A→B→A cycles surface here.
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=CYCLE_MESSAGE,
                    )
                base_pricelist = db.get(Pricelist, rule.base_pricelist_id)
                sub = compute_price_rule(
                    db,
                    company_id=company_id,
                    pricelist=base_pricelist,
                    products=[product],
                    quantity=quantity,
                    date=date,
                    uom_id=uom_id,
                    _visited=visited,
                )
                price = sub[product.id][0]
            else:
                price = _price_compute(db, product, rule.base.value, price_uom)

            # Step 7 — the rule transformation (single-currency USD, no FX).
            price = _transform_price(rule, _as_decimal(price), template, price_uom)
            suitable = rule
            break

        # Step 8 — no rule: the plain list price computed above (no FX).
        results[product.id] = (
            _as_decimal(price),
            suitable.id if suitable is not None else None,
        )

    return results


# NOTE: the pricelist_item_count helpers live in services.py (the response
# builders own them; services must not import this module — pricing already
# imports services, and a back-import would be circular).


def price_products(
    db: Session,
    company_id: UUID,
    *,
    product_ids: list[UUID],
    pricelist_id: UUID | None = None,
    quantity: Decimal = Decimal("1"),
    partner_id: UUID | None = None,
    date: datetime | None = None,
    uom_id: UUID | None = None,
) -> list:
    """PROD-303b — the D-7 endpoint body. Read guard rationale: pricing is
    allowed for ANY product reader (matching Odoo §6.1, where restricted
    users can still see sale prices); `base='standard_price'` rules return
    only the DERIVED sale price — the raw cost never leaves the engine
    (D-13). `pricelist_id` omitted → resolve via `partner_id` (§5.5); both
    omitted → the first active pricelist by sequence."""
    from .partner_pricelist import resolve_partner_pricelist
    from .schemas import PricingEntry

    if pricelist_id is not None:
        pricelist = (
            db.query(Pricelist)
            .filter_by(id=pricelist_id, company_id=company_id)
            .first()
        )
        if pricelist is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Pricelist not found"
            )
    elif partner_id is not None:
        from api.v1.partners.models import Partner

        partner = (
            db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
        )
        if partner is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found"
            )
        pricelist = resolve_partner_pricelist(db, partner)
    else:
        pricelist = (
            db.query(Pricelist)
            .filter_by(company_id=company_id, active=True)
            .order_by(Pricelist.sequence, Pricelist.created_at)
            .first()
        )
    if pricelist is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No pricelist available"
        )

    # Mixed template/variant ids are supported — the engine runs mono-type
    # batches, so split.
    variants = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.id.in_(product_ids),
            ProductVariant.company_id == company_id,
        )
        .all()
    )
    found = {v.id for v in variants}
    templates = (
        db.query(ProductTemplate)
        .filter(
            ProductTemplate.id.in_([i for i in product_ids if i not in found]),
            ProductTemplate.company_id == company_id,
        )
        .all()
    )
    found |= {t.id for t in templates}
    missing = [i for i in product_ids if i not in found]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product(s) not found: {', '.join(str(m) for m in missing)}",
        )

    results: dict = {}
    for batch in (variants, templates):
        if batch:
            results.update(
                compute_price_rule(
                    db,
                    company_id=company_id,
                    pricelist=pricelist,
                    products=batch,
                    quantity=quantity,
                    partner_id=partner_id,
                    date=date,
                    uom_id=uom_id,
                )
            )

    return [
        PricingEntry(
            product_id=pid,
            price=results[pid][0],
            currency=pricelist.currency,
            rule_id=results[pid][1],
        )
        for pid in product_ids
    ]
