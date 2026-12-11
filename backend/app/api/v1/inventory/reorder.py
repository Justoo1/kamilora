"""Reordering rules — flag what has run low (NAP-158 / S7).

A minimum stock level per product per location. When on-hand drops below it the
product is flagged.

**The rule itself still creates nothing.** What it can now do is be *acted on*:
``replenish.py`` (NAP-192) turns a flagged rule into a draft receipt from the
product's preferred vendor, on request. Nothing is scheduled and nothing is
validated — the flag is still the rule's whole output, and a person decides what
happens next.

NAP-158 shipped this flag-only because Odoo's ``stock.warehouse.orderpoint``
triggers a procurement that becomes a purchase order, and there is no purchasing
module here for a rule to raise one into. That is still true. A *receipt* turned
out to be a document a rule can honestly raise — see ``replenish.py`` for why —
and when Purchasing lands it will own the PO and replace that, not this table.

**Why nothing is cached.** No column records whether a rule is currently met.
On-hand changes on every movement, so a stored flag would be wrong more often
than right. The comparison is made when the list is asked for — that is what
"checked when the page opens" means.

**Why on-hand rolls up the tree.** A rule on ``WH/Stock`` counts what is sitting
on ``WH/Stock/Shelf 1`` too. Locations are a tree and stock lives on the leaves,
so a rule that read only its own node would sit at zero forever and flag
permanently — technically correct and completely useless. Odoo resolves the same
way.
"""

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import LocationUsage, StockLocation, StockQuant, StockReorderRule
from .schemas import (
    ReorderRuleCreate,
    ReorderRuleResponse,
    ReorderRuleUpdate,
    StockAlert,
)

_ZERO = Decimal("0")


def _not_found(label: str = "Reordering rule"):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


# ── The location subtree ──────────────────────────────────────────────────────


def _descendants(db: Session, company_id: UUID) -> dict[UUID, set[UUID]]:
    """Every location mapped to itself plus everything beneath it.

    Built in one pass over the tenant's locations rather than one query per
    rule: a warehouse has tens of locations, and the alternative is N round
    trips to answer a single page.

    Deliberately not a ``complete_name LIKE 'WH/Stock/%'`` query, tempting as
    that is with the path already stored. ``_`` and ``%`` are LIKE wildcards and
    location names are free text, so a shelf called "Bay_1" would silently match
    "Bay-1" as well. Walking the real parent links has no such trap.
    """
    rows = (
        db.query(StockLocation.id, StockLocation.location_id)
        .filter(StockLocation.company_id == company_id)
        .all()
    )

    children: dict[UUID, list[UUID]] = {}
    for loc_id, parent_id in rows:
        if parent_id is not None:
            children.setdefault(parent_id, []).append(loc_id)

    result: dict[UUID, set[UUID]] = {}
    for loc_id, _parent in rows:
        seen: set[UUID] = set()
        stack = [loc_id]
        while stack:
            node = stack.pop()
            if node in seen:
                # A cycle cannot happen — `_check_recursion` forbids it on every
                # write — but a guard here costs nothing and beats hanging.
                continue
            seen.add(node)
            stack.extend(children.get(node, ()))
        result[loc_id] = seen
    return result


def _on_hand_by_product_location(
    db: Session, company_id: UUID, product_ids: set[UUID]
) -> dict[tuple[UUID, UUID], Decimal]:
    """On-hand per (product, location), before any roll-up.

    **Keyed by product as well as location, and that is load bearing.** Grouping
    by location alone totals every product on the shelf, so a rule for something
    the shelf holds none of would report a neighbour's stock and never flag.

    Scoped on the quant's own ``company_id`` rather than its location's, the
    same reason ``list_quants`` is: virtual locations are company-shared, so
    scoping through them would leak between tenants.
    """
    if not product_ids:
        return {}
    rows = (
        db.query(
            StockQuant.product_id,
            StockQuant.location_id,
            func.coalesce(func.sum(StockQuant.quantity), 0),
        )
        .filter(
            StockQuant.company_id == company_id,
            StockQuant.product_id.in_(product_ids),
        )
        .group_by(StockQuant.product_id, StockQuant.location_id)
        .all()
    )
    return {
        (product_id, loc_id): Decimal(str(total or 0))
        for product_id, loc_id, total in rows
    }


# ── Validation ────────────────────────────────────────────────────────────────


def _resolve_product(db: Session, company_id: UUID, product_id: UUID):
    """A product this tenant owns that actually keeps a quantity.

    An untracked product is refused: it has no on-hand to compare a minimum
    against, so a rule on one could only ever read zero and flag forever.
    """
    from api.v1.products.models import ProductVariant
    from api.v1.products.services import is_inventory_tracked

    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        _not_found("Product")
    if not is_inventory_tracked(variant.template):
        _invalid(
            "This product does not track inventory, so there is no quantity to "
            "compare a minimum against. Turn on Track Inventory on the product "
            "first."
        )
    return variant


def _resolve_location(db: Session, company_id: UUID, location_id: UUID):
    location = (
        db.query(StockLocation).filter_by(id=location_id, company_id=company_id).first()
    )
    if location is None:
        _not_found("Shelf")
    if location.usage != LocationUsage.internal:
        _invalid(
            f"'{location.complete_name}' is not a shelf, "
            "so nothing is stored there to run low."
        )
    return location


def _check_bounds(min_qty: Decimal, max_qty: Decimal | None) -> None:
    if min_qty < 0:
        _invalid("A minimum quantity cannot be negative.")
    if max_qty is not None:
        if max_qty < 0:
            _invalid("A maximum quantity cannot be negative.")
        if max_qty < min_qty:
            _invalid(
                "The maximum cannot be below the minimum — topping up would "
                "leave the product short again straight away."
            )


# ── Responses ─────────────────────────────────────────────────────────────────


def _build(
    rule: StockReorderRule,
    on_hand: Decimal,
    inbound: Decimal = _ZERO,
) -> ReorderRuleResponse:
    from api.v1.products.services import _variant_display_name

    variant = rule.product
    min_qty = rule.min_qty or _ZERO
    below = on_hand < min_qty

    # What to put in front of someone so the flag is actionable. Top back up to
    # max when one is set, otherwise just clear the shortfall. Zero when the
    # rule is met — never a negative "order minus four".
    if not below:
        suggested = _ZERO
    elif rule.max_qty is not None:
        suggested = rule.max_qty - on_hand
    else:
        suggested = min_qty - on_hand

    return ReorderRuleResponse(
        id=rule.id,
        product_id=rule.product_id,
        product_name=_variant_display_name(variant.template, variant),
        product_default_code=variant.default_code,
        location_id=rule.location_id,
        location_name=rule.location.complete_name if rule.location else None,
        min_qty=min_qty,
        max_qty=rule.max_qty,
        on_hand=on_hand,
        below_minimum=below,
        suggested_order_qty=max(suggested, _ZERO),
        inbound_qty=inbound,
    )


def _responses(
    db: Session, company_id: UUID, rules: list[StockReorderRule]
) -> list[ReorderRuleResponse]:
    """Resolve on-hand for a set of rules in three queries, whatever the count."""
    if not rules:
        return []
    from .replenish import inbound_by_product_location

    subtree = _descendants(db, company_id)
    product_ids = {rule.product_id for rule in rules}
    on_hand_map = _on_hand_by_product_location(db, company_id, product_ids)
    # What is already on its way (NAP-192). One grouped query for the whole
    # page, same as on-hand — the alternative is a round trip per row. And keyed
    # the same way, so it rolls up the tree the same way: a receipt heading for
    # a bay counts for the bay and for WH/Stock above it, and for nothing else.
    inbound_map = inbound_by_product_location(db, company_id, product_ids)

    out = []
    for rule in rules:
        covered = subtree.get(rule.location_id, {rule.location_id})
        on_hand = sum(
            (on_hand_map.get((rule.product_id, loc_id), _ZERO) for loc_id in covered),
            _ZERO,
        )
        inbound = sum(
            (inbound_map.get((rule.product_id, loc_id), _ZERO) for loc_id in covered),
            _ZERO,
        )
        out.append(_build(rule, on_hand, inbound))
    return out


# ── Running low (2026-10-20) ──────────────────────────────────────────────────


def stock_alerts(
    db: Session, company_id: UUID, product_ids: set[UUID]
) -> list[StockAlert]:
    """What these products are short of, now.

    Asked by a screen straight after it moved stock out — a delivery or an
    issue validated, a count adjusted, stock relocated — so the person who did
    it is told on the spot (Nii: "a toast for the inventory when a particular
    stock has reached a minimum or a stock is running out"). Two answers:

    - **out of stock**: nothing left on any of the company's shelves;
    - **below minimum**: a reordering rule's shelf (and what is beneath it) has
      dropped below its minimum — the same figure the rules screen shows.

    Only products Inventory counts; a product out of stock everywhere is said
    once, not once per rule.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant
    from api.v1.products.services import _variant_display_name

    if not product_ids:
        return []
    variants = (
        db.query(ProductVariant)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            ProductVariant.company_id == company_id,
            ProductVariant.id.in_(product_ids),
            ProductTemplate.is_storable.is_(True),
        )
        .all()
    )
    if not variants:
        return []
    ids = {v.id for v in variants}
    on_shelves = dict(
        db.query(StockQuant.product_id, func.coalesce(func.sum(StockQuant.quantity), 0))
        .join(StockLocation, StockLocation.id == StockQuant.location_id)
        .filter(
            StockQuant.company_id == company_id,
            StockQuant.product_id.in_(ids),
            StockLocation.usage == LocationUsage.internal,
        )
        .group_by(StockQuant.product_id)
        .all()
    )
    rules = (
        db.query(StockReorderRule)
        .filter(
            StockReorderRule.company_id == company_id,
            StockReorderRule.product_id.in_(ids),
        )
        .all()
    )
    rows = _responses(db, company_id, rules)

    alerts: list[StockAlert] = []
    for variant in sorted(variants, key=lambda v: str(v.id)):
        total = Decimal(str(on_shelves.get(variant.id, 0) or 0))
        if total <= 0:
            alerts.append(
                StockAlert(
                    kind="out_of_stock",
                    product_id=variant.id,
                    product_name=_variant_display_name(variant.template, variant),
                    on_hand=total,
                )
            )
            continue
        for row in rows:
            if row.product_id == variant.id and row.below_minimum:
                alerts.append(
                    StockAlert(
                        kind="below_minimum",
                        product_id=variant.id,
                        product_name=row.product_name,
                        location_name=row.location_name,
                        on_hand=row.on_hand,
                        min_qty=row.min_qty,
                    )
                )
    return alerts


# ── CRUD ──────────────────────────────────────────────────────────────────────


def _get_rule(db: Session, company_id: UUID, rule_id: UUID) -> StockReorderRule:
    rule = (
        db.query(StockReorderRule).filter_by(id=rule_id, company_id=company_id).first()
    )
    if rule is None:
        _not_found()
    return rule


def _ranked_rules(
    db: Session,
    company_id: UUID,
    *,
    below_only: bool = False,
    location_id: UUID | None = None,
    product_id: UUID | None = None,
    q: str | None = None,
) -> list[tuple[UUID, bool]]:
    """Every matching rule as ``(id, below)``, shortest of stock first.

    "Below" is not a stored column — it is the answer to a question asked now,
    over the rule's whole location subtree — so it cannot be a WHERE clause.
    What this avoids is building a full row for every rule to show fifty: the
    comparison needs only ids, minimums and the grouped on-hand, which is a
    handful of queries whatever the count. Rows are built for the page alone.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant

    query = (
        db.query(
            StockReorderRule.id,
            StockReorderRule.product_id,
            StockReorderRule.location_id,
            StockReorderRule.min_qty,
            ProductTemplate.name,
        )
        .join(ProductVariant, ProductVariant.id == StockReorderRule.product_id)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(StockReorderRule.company_id == company_id)
    )
    if location_id is not None:
        query = query.filter(StockReorderRule.location_id == location_id)
    if product_id is not None:
        query = query.filter(StockReorderRule.product_id == product_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ProductTemplate.name.ilike(like),
                ProductVariant.default_code.ilike(like),
            )
        )
    rules = query.all()
    if not rules:
        return []

    subtree = _descendants(db, company_id)
    on_hand_map = _on_hand_by_product_location(
        db, company_id, {r.product_id for r in rules}
    )
    ranked = []
    for rule_id, prod_id, loc_id, min_qty, name in rules:
        covered = subtree.get(loc_id, {loc_id})
        on_hand = sum(
            (on_hand_map.get((prod_id, loc), _ZERO) for loc in covered), _ZERO
        )
        # The same comparison `_build` makes, so the order and the flag agree.
        below = on_hand < (min_qty or _ZERO)
        if below_only and not below:
            continue
        ranked.append((not below, name or "", str(rule_id), rule_id, below))
    # Shortest of stock first — the reason anyone opens this screen.
    ranked.sort()
    return [(rule_id, below) for *_, rule_id, below in ranked]


def reorder_rules_page(db: Session, company_id: UUID, **filters):
    """The ordered rule ids and the transformer that builds rows for a page."""
    from sqlalchemy.orm import selectinload

    from api.v1.products.models import ProductVariant

    ranked = [rule_id for rule_id, _ in _ranked_rules(db, company_id, **filters)]

    def build(page_ids) -> list[ReorderRuleResponse]:
        page_ids = list(page_ids)
        if not page_ids:
            return []
        rules = (
            db.query(StockReorderRule)
            .options(
                selectinload(StockReorderRule.product).selectinload(
                    ProductVariant.template
                ),
                selectinload(StockReorderRule.location),
            )
            .filter(StockReorderRule.id.in_(page_ids))
            .all()
        )
        by_id = {rule.id: rule for rule in rules}
        return _responses(db, company_id, [by_id[i] for i in page_ids if i in by_id])

    return ranked, build


def reorder_rules_summary(db: Session, company_id: UUID, **filters) -> dict:
    """How many rules the filter matches, and how many are below their minimum."""
    ranked = _ranked_rules(db, company_id, **filters)
    return {"rows": len(ranked), "below": sum(1 for _, below in ranked if below)}


def get_reorder_rule(
    db: Session, company_id: UUID, rule_id: UUID
) -> ReorderRuleResponse:
    rule = _get_rule(db, company_id, rule_id)
    return _responses(db, company_id, [rule])[0]


def create_reorder_rule(
    db: Session, company_id: UUID, data: ReorderRuleCreate
) -> ReorderRuleResponse:
    variant = _resolve_product(db, company_id, data.product_id)
    location = _resolve_location(db, company_id, data.location_id)
    _check_bounds(data.min_qty, data.max_qty)

    existing = (
        db.query(StockReorderRule)
        .filter_by(
            company_id=company_id, product_id=variant.id, location_id=location.id
        )
        .first()
    )
    if existing is not None:
        _conflict(
            f"'{location.complete_name}' already has a reordering rule for this "
            "product. Edit that one instead."
        )

    rule = StockReorderRule(
        company_id=company_id,
        product_id=variant.id,
        location_id=location.id,
        min_qty=data.min_qty,
        max_qty=data.max_qty,
    )
    db.add(rule)
    safe_commit(db)
    db.refresh(rule)
    return _responses(db, company_id, [rule])[0]


def update_reorder_rule(
    db: Session, company_id: UUID, rule_id: UUID, data: ReorderRuleUpdate
) -> ReorderRuleResponse:
    """Only the thresholds are editable.

    Moving a rule to another product or location would silently make it a
    different rule while keeping its id — delete it and set the right one.
    """
    rule = _get_rule(db, company_id, rule_id)
    changes = data.model_dump(exclude_unset=True)

    resulting_min = changes.get("min_qty", rule.min_qty) or _ZERO
    # `.get` with the current value as default is right even though max_qty is
    # nullable: exclude_unset leaves the key absent unless it was sent, and an
    # explicit null is present-with-None, which `.get` returns as None.
    resulting_max = changes.get("max_qty", rule.max_qty)
    _check_bounds(resulting_min, resulting_max)

    for key, value in changes.items():
        setattr(rule, key, value)

    safe_commit(db)
    db.refresh(rule)
    return _responses(db, company_id, [rule])[0]


def delete_reorder_rule(db: Session, company_id: UUID, rule_id: UUID) -> None:
    rule = _get_rule(db, company_id, rule_id)
    db.delete(rule)
    safe_commit(db)
