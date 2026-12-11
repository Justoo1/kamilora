import enum
import re
from datetime import date as dt_date
from decimal import Decimal
from itertools import islice
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import exists as sa_exists
from sqlalchemy import false as sa_false
from sqlalchemy import func, or_
from sqlalchemy import select as sa_select
from sqlalchemy import true as sa_true
from sqlalchemy.orm import Session, aliased

from api.v1.accounting.models import Tax
from core.db import safe_commit
from core.delete_guard import assert_not_referenced, referenced_ids, referencing_columns
from core.rounding import float_round
from core.search import LIKE_ESCAPE, contains_pattern
from core.storage import public_url_for
from core.validators import FieldValueError, check_date_order, field_error

from . import combinations, variant_engine
from .images import redirect_write_target, resolve_image_for, store_product_image
from .models import (
    CostMethod,
    PricelistItem,
    ProductAttribute,
    ProductAttributeValue,
    ProductCategory,
    ProductImage,
    ProductPackaging,
    ProductSettings,
    ProductSupplier,
    ProductTemplate,
    ProductTemplateAttributeExclusion,
    ProductTemplateAttributeLine,
    ProductTemplateAttributeValue,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
    UoMType,
    product_template_attr_line_values,
)
from .schemas import (
    AttributeLineCreate,
    AttributeLineResponse,
    AttributeLinesPut,
    AttributeValueSummary,
    ClosestCombinationRequest,
    ClosestCombinationResponse,
    PossibleCombinationsResponse,
    ProductAttributeCreate,
    ProductAttributeResponse,
    ProductAttributeUpdate,
    ProductAttributeValueCreate,
    ProductAttributeValueResponse,
    ProductAttributeValueUpdate,
    ProductCategoryCreate,
    ProductCategoryResponse,
    ProductCategoryUpdate,
    ProductImageResponse,
    ProductPackagingCreate,
    ProductPackagingResponse,
    ProductPackagingUpdate,
    ProductSearchResult,
    ProductSettingsResponse,
    ProductSettingsUpdate,
    ProductSupplierCreate,
    ProductSupplierResponse,
    ProductSupplierUpdate,
    ProductTemplateCreate,
    ProductTemplateResponse,
    ProductTemplateUpdate,
    ProductTemplateWithVariantsResponse,
    ProductVariantResponse,
    ProductVariantUpdate,
    PTAVExclusionCreate,
    PTAVExclusionResponse,
    PTAVResponse,
    PTAVUpdate,
    TaxSummary,
    UoMCategoryCreate,
    UoMCategoryResponse,
    UoMCategoryUpdate,
    UoMCreate,
    UoMResponse,
    UoMUpdate,
    VariantOnDemandCreate,
)


def _not_found(label: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _tax_summary(tax: Tax) -> TaxSummary:
    return TaxSummary(id=tax.id, name=tax.name, amount=tax.amount)


def _ordered_variant_ptavs(variant: ProductVariant):
    """The variant's PTAVs in attribute-sequence then value-sequence order
    (display order — Odoo PTAV name_get)."""
    return sorted(
        variant.product_template_attribute_values,
        key=lambda p: (
            p.attribute.sequence if p.attribute else 0,
            p.product_attribute_value.sequence if p.product_attribute_value else 0,
        ),
    )


def _variant_display_name(template: ProductTemplate, variant: ProductVariant) -> str:
    ptavs = _ordered_variant_ptavs(variant)
    if not ptavs:
        return template.name
    values = ", ".join(p.product_attribute_value.name for p in ptavs)
    return f"{template.name} ({values})"


def _variant_price_extra(variant: ProductVariant) -> Decimal:
    """§4.3 (product.py:280-282): sum of the variant's PTAVs' price_extra."""
    return sum(
        (
            p.price_extra or Decimal("0")
            for p in variant.product_template_attribute_values
        ),
        Decimal("0"),
    )


def _build_variant_response(
    template: ProductTemplate,
    variant: ProductVariant,
    *,
    can_read_cost: bool = True,
    template_block: ProductTemplateResponse | None = None,
) -> ProductVariantResponse:
    av_summaries = []
    for ptav in _ordered_variant_ptavs(variant):
        av_summaries.append(
            AttributeValueSummary(
                id=ptav.product_attribute_value_id,
                attribute_name=ptav.attribute.name if ptav.attribute else "",
                value_name=ptav.product_attribute_value.name,
            )
        )
    price_extra = _variant_price_extra(variant)
    stamps = [s for s in (variant.updated_at, template.updated_at) if s is not None]
    return ProductVariantResponse(
        id=variant.id,
        product_tmpl_id=variant.product_tmpl_id,
        default_code=variant.default_code,
        barcode=variant.barcode,
        active=variant.active,
        # D-13: cost masked without read_cost.
        standard_price=variant.standard_price if can_read_cost else None,
        volume=variant.volume,
        weight=variant.weight,
        attribute_values=av_summaries,
        display_name=_variant_display_name(template, variant),
        price_extra=price_extra,
        # §4.3 lst_price compute — uom-conversion is identity without an
        # explicit uom param (the pricelist engine passes one in Phase 2).
        lst_price=(template.list_price or Decimal("0")) + price_extra,
        # D-19 concurrency stamp.
        updated_at=max(stamps) if stamps else None,
        template=template_block,
    )


def _pricelist_item_count_for_template(
    db: Session, company_id: UUID, template: ProductTemplate
) -> int:
    """§4.2 — rules targeting the template OR any of its variants
    (product_template.py:146-150); drives the §8.5 Extra Prices button."""
    variant_ids = [v.id for v in template.variants]
    return (
        db.query(PricelistItem)
        .filter(
            PricelistItem.company_id == company_id,
            or_(
                PricelistItem.product_tmpl_id == template.id,
                PricelistItem.product_id.in_(variant_ids),
            ),
        )
        .count()
    )


def _pricelist_item_count_for_variant(
    db: Session, company_id: UUID, variant: ProductVariant
) -> int:
    """§4.3 — the variant's own rules + template-wide rules."""
    return (
        db.query(PricelistItem)
        .filter(
            PricelistItem.company_id == company_id,
            or_(
                PricelistItem.product_id == variant.id,
                (PricelistItem.product_tmpl_id == variant.product_tmpl_id)
                & PricelistItem.product_id.is_(None),
            ),
        )
        .count()
    )


def _proxy_variant(template: ProductTemplate) -> ProductVariant | None:
    """The ONE variant the D-1 proxy reads/writes through — exactly one
    ACTIVE variant (product_variant_count == 1), else None."""
    active = [v for v in template.variants if v.active]
    return active[0] if len(active) == 1 else None


def _barcode_variant(template: ProductTemplate) -> ProductVariant | None:
    """Barcode proxies the single ACTIVE variant, falling back to the single
    ARCHIVED variant when 0 active (product_template.py:266-290 — the barcode
    search includes archived)."""
    proxy = _proxy_variant(template)
    if proxy is not None:
        return proxy
    active = [v for v in template.variants if v.active]
    if not active and len(template.variants) == 1:
        return template.variants[0]
    return None


def _unit_labels(db: Session, company_id: UUID) -> tuple[str, str]:
    """(volume_uom_name, weight_uom_name) from the §7 tenant settings flags —
    display-only labels, never stored."""
    settings = db.query(ProductSettings).filter_by(company_id=company_id).first()
    volume_name = "ft³" if settings and settings.volume_in_cubic_feet else "m³"
    weight_name = "lb" if settings and settings.weight_in_lbs else "kg"
    return volume_name, weight_name


def _validate_inventory_config(
    product_type: ProductType, is_storable: bool, tracking: ProductTracking
) -> None:
    """Only physical goods can hold stock (NAP-131).

    A service has nothing to put on a shelf, so it can be neither storable nor
    tracked at a finer grain. Checked against the resulting state so the rule
    can't be dodged by changing one field at a time.
    """
    if product_type != ProductType.service:
        return
    if is_storable:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A service product cannot track inventory.",
        )
    if tracking != ProductTracking.none:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A service product cannot have inventory tracking.",
        )


def is_inventory_tracked(template: ProductTemplate) -> bool:
    """Does this product get stock quants? (NAP-131)

    ``is_storable`` is the whole gate — Odoo 18's "Track Inventory" checkbox.
    ``tracking`` only says how finely a tracked product is counted, so a
    by-quantity product (``tracking = none``) is very much tracked.

    A service can never be storable, but that's enforced on write rather than
    re-derived here, so a bad row can't quietly become invisible.

    NAP-132/134/135 call this before touching quants — untracked products
    complete their moves but never produce a quant or an adjustment line.
    """
    return bool(template.is_storable)


def _zero_quantities() -> dict:
    zero = Decimal("0")
    return {
        "qty_available": zero,
        "incoming_qty": zero,
        "outgoing_qty": zero,
        "virtual_available": zero,
    }


def stock_quantities(db: Session, template: ProductTemplate) -> dict:
    """On-hand / incoming / outgoing / forecast for ONE template (NAP-132).

    Convenience wrapper over the batched form — use ``batch_stock_quantities``
    when building more than one response or you'll fire a query per row.
    """
    return batch_stock_quantities(db, [template])[template.id]


def batch_stock_quantities(
    db: Session, templates: list[ProductTemplate]
) -> dict[UUID, dict]:
    """Stock figures for many templates in a single grouped query (NAP-132).

    Batched deliberately: the product list builds a response per row, so a
    per-template SUM would mean ~100 extra queries on every page load.

    ``qty_available`` sums quants across INTERNAL locations only — stock parked
    at a supplier or customer endpoint is a move counterpart, not something on
    our shelves.

    ``incoming_qty``/``outgoing_qty`` come from open (draft/confirmed) moves —
    stock that is promised but hasn't landed. ``virtual_available`` is what you
    can count on: on hand, plus what's coming, minus what's already spoken for.
    """
    from api.v1.inventory.models import LocationUsage, StockLocation, StockQuant

    result = {t.id: _zero_quantities() for t in templates}

    # Untracked products never produce quants, so keep them out of the query.
    tracked_ids = [t.id for t in templates if is_inventory_tracked(t)]
    if not tracked_ids:
        return result

    rows = (
        db.query(
            ProductVariant.product_tmpl_id,
            func.coalesce(func.sum(StockQuant.quantity), 0),
        )
        .join(StockQuant, StockQuant.product_id == ProductVariant.id)
        .join(StockLocation, StockQuant.location_id == StockLocation.id)
        .filter(
            ProductVariant.product_tmpl_id.in_(tracked_ids),
            StockLocation.usage == LocationUsage.internal,
        )
        .group_by(ProductVariant.product_tmpl_id)
        .all()
    )

    on_hand_by_template = {tmpl_id: Decimal(str(total or 0)) for tmpl_id, total in rows}
    incoming, outgoing = _open_move_quantities(db, tracked_ids)

    for tmpl_id in tracked_ids:
        # Templates with no quants don't come back from the GROUP BY; they can
        # still have incoming stock, so build every tracked row here.
        on_hand = on_hand_by_template.get(tmpl_id, Decimal("0"))
        in_qty = incoming.get(tmpl_id, Decimal("0"))
        out_qty = outgoing.get(tmpl_id, Decimal("0"))
        result[tmpl_id] = {
            "qty_available": on_hand,
            "incoming_qty": in_qty,
            "outgoing_qty": out_qty,
            "virtual_available": on_hand + in_qty - out_qty,
        }
    return result


def _open_move_quantities(
    db: Session, template_ids: list[UUID]
) -> tuple[dict[UUID, Decimal], dict[UUID, Decimal]]:
    """Quantities in flight toward and away from internal locations (NAP-133).

    An OPEN move is one still in draft or confirmed — promised but not landed.
    Direction is read off the move's endpoints rather than the picking type, so
    it stays correct for internal transfers where both ends are ours:

      * destination internal, source not  -> incoming
      * source internal, destination not  -> outgoing
      * both internal (a relocation)      -> neither; on-hand already counts it

    Returns two {template_id: qty} maps, batched into one query like the
    on-hand sum above.
    """
    from api.v1.inventory.models import (
        LocationUsage,
        PickingState,
        StockLocation,
        StockMove,
    )

    incoming: dict[UUID, Decimal] = {}
    outgoing: dict[UUID, Decimal] = {}
    if not template_ids:
        return incoming, outgoing

    src = aliased(StockLocation)
    dest = aliased(StockLocation)

    rows = (
        db.query(
            ProductVariant.product_tmpl_id,
            src.usage,
            dest.usage,
            func.coalesce(func.sum(StockMove.product_uom_qty), 0),
        )
        .join(StockMove, StockMove.product_id == ProductVariant.id)
        .join(src, StockMove.location_id == src.id)
        .join(dest, StockMove.location_dest_id == dest.id)
        .filter(
            ProductVariant.product_tmpl_id.in_(template_ids),
            StockMove.state.in_([PickingState.draft, PickingState.confirmed]),
        )
        .group_by(ProductVariant.product_tmpl_id, src.usage, dest.usage)
        .all()
    )

    for tmpl_id, src_usage, dest_usage, total in rows:
        qty = Decimal(str(total or 0))
        src_internal = src_usage == LocationUsage.internal
        dest_internal = dest_usage == LocationUsage.internal
        if dest_internal and not src_internal:
            incoming[tmpl_id] = incoming.get(tmpl_id, Decimal("0")) + qty
        elif src_internal and not dest_internal:
            outgoing[tmpl_id] = outgoing.get(tmpl_id, Decimal("0")) + qty

    return incoming, outgoing


def preferred_vendor_codes(
    db: Session, company_id: UUID, template_ids: list[UUID]
) -> dict[UUID, str]:
    """``{template id: "Fisher: TIP-200"}`` for products whose vendors have a
    code for them: the vendor line chosen first when ordering (sequence,
    min_qty desc, price, created_at, id) among those with a code. Shown only
    where a product has no internal reference of its own, labelled with the
    vendor so it is never taken for ours. One query for a whole page."""
    if not template_ids:
        return {}
    rows = (
        db.query(ProductSupplier)
        .filter(
            ProductSupplier.company_id == company_id,
            ProductSupplier.product_tmpl_id.in_(template_ids),
            ProductSupplier.product_code.isnot(None),
            ProductSupplier.product_code != "",
        )
        .all()
    )
    best: dict[UUID, ProductSupplier] = {}
    for s in sorted(rows, key=_supplier_sort_key):
        best.setdefault(s.product_tmpl_id, s)
    return {
        tmpl_id: f"{s.partner.name}: {s.product_code}"
        for tmpl_id, s in best.items()
        if s.partner is not None
    }


def _build_template_response(
    db: Session,
    template: ProductTemplate,
    *,
    can_read_cost: bool = True,
    quantities: dict | None = None,
    vendor_refs: dict[UUID, str] | None = None,
) -> ProductTemplateResponse:
    """``quantities`` lets a list caller pass precomputed stock figures from
    ``batch_stock_quantities`` instead of paying a query per row.
    ``vendor_refs`` does the same for `preferred_vendor_codes`."""
    proxy = _proxy_variant(template)
    barcode_v = _barcode_variant(template)
    volume_uom_name, weight_uom_name = _unit_labels(db, template.company_id)

    # standard_price reads 0.0 unless exactly one active variant
    # (product_template.py:222-240); masked to None without read_cost (D-13).
    standard_price = proxy.standard_price if proxy else Decimal("0")
    if not can_read_cost:
        standard_price = None

    default_code = proxy.default_code if proxy else None
    display_name = (
        f"[{default_code}] {template.name}" if default_code else template.name
    )

    return ProductTemplateResponse(
        id=template.id,
        name=template.name,
        display_name=display_name,
        type=template.type,
        list_price=template.list_price,
        lst_price=template.list_price,
        sequence=template.sequence,
        description=template.description,
        description_purchase=template.description_purchase,
        description_sale=template.description_sale,
        uom_id=template.uom_id,
        uom_po_id=template.uom_po_id,
        categ_id=template.categ_id,
        sale_ok=template.sale_ok,
        purchase_ok=template.purchase_ok,
        active=template.active,
        currency=template.currency,
        color=template.color,
        has_configurable_attributes=template.has_configurable_attributes,
        is_test_system=template.is_test_system,
        species_id=template.species_id,
        sex=template.sex,
        use_in_quotation=template.use_in_quotation,
        taxes=[_tax_summary(t) for t in template.taxes],
        product_variant_count=len([v for v in template.variants if v.active]),
        default_code=default_code,
        vendor_reference=None
        if default_code
        else (
            vendor_refs
            if vendor_refs is not None
            else preferred_vendor_codes(db, template.company_id, [template.id])
        ).get(template.id),
        barcode=barcode_v.barcode if barcode_v else None,
        standard_price=standard_price,
        volume=proxy.volume if proxy else None,
        weight=proxy.weight if proxy else None,
        volume_uom_name=volume_uom_name,
        weight_uom_name=weight_uom_name,
        pricelist_item_count=_pricelist_item_count_for_template(
            db, template.company_id, template
        ),
        is_storable=template.is_storable,
        tracking=template.tracking,
        units_per_batch=template.units_per_batch,
        cost_method=template.cost_method,
        **(quantities if quantities is not None else stock_quantities(db, template)),
    )


# ── UoM conversion services (§4.15; source uom_uom.py:143-182) ─────────────────


def _same_uom(a, b) -> bool:
    if a is b:
        return True
    a_id = getattr(a, "id", None)
    b_id = getattr(b, "id", None)
    return a_id is not None and a_id == b_id


def convert_quantity(
    qty,
    from_uom,
    to_uom,
    *,
    round=True,
    rounding_method="UP",
    raise_if_failure=True,
):
    """Convert ``qty`` from ``from_uom`` into ``to_uom`` (source
    ``modules/uom/models/uom_uom.py:143-171``).

    Rounds **UP to the TARGET UoM's rounding** by default (via the D-9
    ``float_round``, never naive ``round()``). No-op on a falsy qty/uom. On a
    cross-category conversion, raises 422 when ``raise_if_failure`` (default),
    else returns ``qty`` unchanged — the path the pricelist engine relies on
    (§5.3 step 3).
    """
    if from_uom is None or not qty:
        return qty
    if not _same_uom(from_uom, to_uom) and from_uom.category_id != to_uom.category_id:
        if raise_if_failure:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Unit of measure '{from_uom.name}' does not belong to the same "
                    f"category as '{to_uom.name}'; conversion is not possible."
                ),
            )
        return qty

    if _same_uom(from_uom, to_uom):
        amount = qty
    else:
        amount = qty / from_uom.factor
        if to_uom is not None:
            amount = amount * to_uom.factor

    if to_uom is not None and round:
        amount = float_round(
            amount,
            precision_rounding=to_uom.rounding,
            rounding_method=rounding_method,
        )
    return amount


def convert_price(price, from_uom, to_uom):
    """Convert a unit ``price`` between UoMs (source ``uom_uom.py:173-182``).

    **Never rounds**; silently returns ``price`` unchanged on a cross-category
    mismatch (no error path — Odoo returns the input).
    """
    if from_uom is None or not price or to_uom is None or _same_uom(from_uom, to_uom):
        return price
    if from_uom.category_id != to_uom.category_id:
        return price
    amount = price * from_uom.factor
    amount = amount / to_uom.factor
    return amount


# ── UoM Category ─────────────────────────────────────────────────────────────


def list_uom_categories(
    db: Session, company_id: UUID, include_archived: bool = False
) -> list[UoMCategoryResponse]:
    q = db.query(UoMCategory).filter_by(company_id=company_id)
    if not include_archived:
        q = q.filter(UoMCategory.active.is_(True))
    rows = q.order_by(UoMCategory.name).all()
    return [UoMCategoryResponse.model_validate(r) for r in rows]


def create_uom_category(
    db: Session, company_id: UUID, data: UoMCategoryCreate
) -> UoMCategoryResponse:
    # Checked up front because the unit below needs the category's id, which
    # means flushing before the one commit that would otherwise report it.
    taken = (
        db.query(UoMCategory.id)
        .filter_by(company_id=company_id, name=data.name)
        .first()
    )
    if taken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A unit category named {data.name} already exists.",
        )
    cat = UoMCategory(company_id=company_id, name=data.name)
    db.add(cat)
    db.flush()
    # One commit for both, so a refused category leaves no stray unit behind.
    db.add(
        UoM(
            company_id=company_id,
            category_id=cat.id,
            name=data.reference_uom.name,
            factor=Decimal(1),
            rounding=data.reference_uom.rounding,
            uom_type="reference",
            active=True,
        )
    )
    safe_commit(db)
    db.refresh(cat)
    return UoMCategoryResponse.model_validate(cat)


def update_uom_category(
    db: Session, company_id: UUID, cat_id: UUID, data: UoMCategoryUpdate
) -> UoMCategoryResponse:
    cat = db.query(UoMCategory).filter_by(id=cat_id, company_id=company_id).first()
    if not cat:
        _not_found("UoM Category")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(cat, k, v)
    safe_commit(db)
    db.refresh(cat)
    return UoMCategoryResponse.model_validate(cat)


def delete_uom_category(db: Session, company_id: UUID, cat_id: UUID) -> None:
    cat = db.query(UoMCategory).filter_by(id=cat_id, company_id=company_id).first()
    if not cat:
        _not_found("UoM Category")
    if cat.is_seed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seeded UoM categories cannot be deleted; archive instead.",
        )
    # Its units go with it, which cannot happen to a unit a product is counted
    # or bought in. Say that, rather than let it surface as a bare conflict.
    # Queried rather than read off `cat.uoms`: loading that collection makes
    # the delete null the units' category instead of removing them.
    unit_ids = [row.id for row in db.query(UoM.id).filter(UoM.category_id == cat.id)]
    in_use = (
        db.query(ProductTemplate.id)
        .filter(
            ProductTemplate.company_id == company_id,
            (ProductTemplate.uom_id.in_(unit_ids))
            | (ProductTemplate.uom_po_id.in_(unit_ids)),
        )
        .count()
        if unit_ids
        else 0
    )
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{in_use} product{'s' if in_use != 1 else ''} use units in "
                f"{cat.name}, so it cannot be deleted. Archive it instead."
            ),
        )
    # Backstop for the FKs this function's own check above doesn't know about
    # (sales/purchase order lines, substance_tracker, chem_inventory — all
    # ON DELETE SET NULL, so the database would silently blank them with no
    # error at all). Checked across the whole set of units at once, since the
    # category delete would otherwise remove every one of them in a batch.
    if unit_ids and referenced_ids(db, "uoms", unit_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Units in {cat.name} are used by other records, so it cannot "
                "be deleted. Archive it instead."
            ),
        )
    # Deleted here as well as by the ON DELETE CASCADE: a database not yet
    # migrated to j0l2n4i6k8g9 lacks that foreign key, and without it the units
    # outlived their category, pointing at nothing.
    if unit_ids:
        db.query(UoM).filter(UoM.id.in_(unit_ids)).delete(synchronize_session=False)
    db.delete(cat)
    safe_commit(db)


# ── UoM ───────────────────────────────────────────────────────────────────────


def list_uoms(
    db: Session,
    company_id: UUID,
    category_id: UUID | None = None,
    include_archived: bool = False,
) -> list[UoMResponse]:
    q = db.query(UoM).filter_by(company_id=company_id)
    if category_id:
        q = q.filter(UoM.category_id == category_id)
    if not include_archived:
        q = q.filter(UoM.active.is_(True))
    rows = q.order_by(UoM.name).all()
    return [UoMResponse.model_validate(r) for r in rows]


def _uom_type_str(value) -> str:
    return value.value if isinstance(value, UoMType) else value


def _resolve_factor(uom_type: str, factor, factor_inv) -> Decimal:
    """Reference UoMs force factor = 1 (Odoo `_onchange_uom_type`). Otherwise a
    supplied `factor_inv` stores its inverse (uom_uom.py:96-108); else `factor`;
    else default 1."""
    if uom_type == "reference":
        return Decimal(1)
    if factor_inv:
        return Decimal(1) / factor_inv
    if factor:
        return factor
    return Decimal(1)


def _validate_reference_uniqueness(
    db: Session,
    company_id: UUID,
    category_id: UUID,
    uom_type: str,
    active: bool,
    exclude_id: UUID | None = None,
) -> None:
    """Exactly one ACTIVE reference UoM per category (uom_uom.py:66-94):
    reject a second reference, and reject a non-reference in a category that has
    no reference yet (record the reference first)."""
    q = db.query(UoM).filter_by(
        company_id=company_id,
        category_id=category_id,
        uom_type="reference",
        active=True,
    )
    if exclude_id is not None:
        q = q.filter(UoM.id != exclude_id)
    has_reference = q.first() is not None

    if uom_type == "reference" and active:
        if has_reference:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This UoM category already has a reference unit of measure.",
            )
    elif not has_reference:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This UoM category has no reference unit of measure. "
                "Please record the reference unit first."
            ),
        )


def create_uom(db: Session, company_id: UUID, data: UoMCreate) -> UoMResponse:
    uom_type = _uom_type_str(data.uom_type)
    factor = _resolve_factor(uom_type, data.factor, data.factor_inv)
    _validate_reference_uniqueness(db, company_id, data.category_id, uom_type, True)

    uom = UoM(
        company_id=company_id,
        category_id=data.category_id,
        name=data.name,
        factor=factor,
        rounding=data.rounding,
        uom_type=uom_type,
        active=True,
    )
    db.add(uom)
    safe_commit(db)
    db.refresh(uom)
    return UoMResponse.model_validate(uom)


def update_uom(
    db: Session, company_id: UUID, uom_id: UUID, data: UoMUpdate
) -> UoMResponse:
    uom = db.query(UoM).filter_by(id=uom_id, company_id=company_id).first()
    if not uom:
        _not_found("UoM")

    payload = data.model_dump(exclude_unset=True)
    factor = payload.pop("factor", None)
    factor_inv = payload.pop("factor_inv", None)
    new_type = _uom_type_str(payload.get("uom_type", uom.uom_type))
    new_active = payload.get("active", uom.active)

    if "uom_type" in payload:
        payload["uom_type"] = new_type

    # Recompute factor when type/factor/factor_inv change (reference forces 1).
    if new_type == "reference" or factor is not None or factor_inv is not None:
        payload["factor"] = _resolve_factor(
            new_type,
            factor if factor is not None else uom.factor,
            factor_inv,
        )

    _validate_reference_uniqueness(
        db, company_id, uom.category_id, new_type, new_active, exclude_id=uom.id
    )

    for k, v in payload.items():
        setattr(uom, k, v)
    safe_commit(db)
    db.refresh(uom)
    return UoMResponse.model_validate(uom)


def delete_uom(db: Session, company_id: UUID, uom_id: UUID) -> None:
    uom = db.query(UoM).filter_by(id=uom_id, company_id=company_id).first()
    if not uom:
        _not_found("UoM")
    if uom.is_seed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seeded units of measure cannot be deleted; archive instead.",
        )
    if _uom_type_str(uom.uom_type) == "reference":
        # Every other unit in the category is measured against this one, and a
        # category without it cannot take any more. It goes with its category.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{uom.name} is the base unit of {uom.category.name}. Rename it, "
                "or delete the category to remove both."
            ),
        )
    # The database refuses both (RESTRICT), but only as a bare conflict, and
    # until the keys were restored it did not refuse the purchase unit at all.
    products = db.query(ProductTemplate).filter(
        ProductTemplate.company_id == company_id
    )
    counted = products.filter(ProductTemplate.uom_id == uom.id).count()
    bought = products.filter(
        ProductTemplate.uom_po_id == uom.id, ProductTemplate.uom_id != uom.id
    ).count()
    if counted or bought:
        uses = []
        if counted:
            uses.append(
                f"{counted} product{'s are' if counted != 1 else ' is'} counted in it"
            )
        if bought:
            uses.append(
                f"{bought} product{'s are' if bought != 1 else ' is'} bought in it"
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{uom.name} cannot be deleted: {' and '.join(uses)}. "
                "Move those products to another unit first."
            ),
        )
    # Backstop for the FKs the check above doesn't know about (sales/purchase
    # order lines, substance_tracker, chem_inventory — all ON DELETE SET NULL,
    # so the database would silently blank them with no error at all).
    assert_not_referenced(db, "uoms", uom.id, label="This unit of measure")
    db.delete(uom)
    safe_commit(db)


# ── Product Category ──────────────────────────────────────────────────────────


def _build_category_response(
    db: Session,
    cat: ProductCategory,
    horizons: dict[UUID, int] | None = None,
) -> ProductCategoryResponse:
    """One category, with its counts and its resolved expiry horizon.

    ``horizons`` is passed in by the list endpoint, which resolves the whole
    tree once. Resolving it per row would be an N+1 over a table people open
    with every category they have.
    """
    from api.v1.inventory.expiry import DEFAULT_HORIZON_DAYS, resolve_horizons

    if horizons is None:
        horizons = resolve_horizons(db, cat.company_id)

    # Resolved once and reused three times below, rather than walked again for
    # each figure that needs it.
    subtree = _descendant_category_ids(db, cat)

    return ProductCategoryResponse(
        id=cat.id,
        name=cat.name,
        parent_id=cat.parent_id,
        complete_name=cat.complete_name,
        is_seed=cat.is_seed,
        product_count=(
            db.query(ProductTemplate)
            .filter(ProductTemplate.categ_id.in_(subtree))
            .count()
        ),
        # Direct counts, not the subtree total above: these are what Delete
        # refuses on, so the screen can grey the button for the same reason the
        # server would give.
        direct_product_count=(
            db.query(ProductTemplate)
            .filter_by(company_id=cat.company_id, categ_id=cat.id)
            .count()
        ),
        child_count=(
            db.query(ProductCategory)
            .filter_by(company_id=cat.company_id, parent_id=cat.id)
            .count()
        ),
        cost_method=cat.cost_method or CostMethod.standard,
        stock_valuation=bool(cat.stock_valuation),
        stock_valuation_account_id=cat.stock_valuation_account_id,
        stock_input_account_id=cat.stock_input_account_id,
        stock_output_account_id=cat.stock_output_account_id,
        stock_expense_account_id=cat.stock_expense_account_id,
        stock_price_difference_account_id=cat.stock_price_difference_account_id,
        expiry_horizon_days=cat.expiry_horizon_days,
        effective_expiry_horizon_days=horizons.get(cat.id, DEFAULT_HORIZON_DAYS),
        # Whether an expiry window would do anything here (NAP-208). Only
        # products tracked by batch or serial can carry a date, so for a
        # category holding none, the setting is a field that answers a question
        # nobody in it can ask. The form uses this to decide whether to show it
        # at all rather than making every category explain itself.
        has_tracked_products=(
            db.query(ProductTemplate)
            .filter(
                ProductTemplate.categ_id.in_(subtree),
                ProductTemplate.tracking.in_(
                    [ProductTracking.lot, ProductTracking.serial]
                ),
            )
            .first()
            is not None
        ),
    )


def _default_category(db: Session, company_id: UUID) -> ProductCategory | None:
    """The tenant's seeded undeletable "All" root (default parent, §4.1)."""
    return (
        db.query(ProductCategory)
        .filter_by(company_id=company_id, is_seed=True)
        .filter(ProductCategory.parent_id.is_(None))
        .first()
    )


def list_product_categories(
    db: Session,
    company_id: UUID,
    *,
    q: str | None = None,
    include_archived: bool = False,
) -> list[ProductCategoryResponse]:
    # include_archived is the D-6c list-endpoint convention; product categories
    # have no archive lifecycle in Odoo (§4.1 declares no `active` field), so
    # the parameter is accepted but has no effect here.
    query = db.query(ProductCategory).filter_by(company_id=company_id)
    if q:
        query = query.filter(
            or_(
                ProductCategory.name.ilike(f"%{q}%"),
                ProductCategory.complete_name.ilike(f"%{q}%"),
            )
        )
    # Odoo _order = 'complete_name' (product.py:24).
    rows = query.order_by(ProductCategory.complete_name).all()
    # Once for the whole tree, not once per row.
    from api.v1.inventory.expiry import resolve_horizons

    horizons = resolve_horizons(db, company_id)
    return [_build_category_response(db, r, horizons) for r in rows]


def get_product_category(
    db: Session, company_id: UUID, cat_id: UUID
) -> ProductCategoryResponse:
    cat = db.query(ProductCategory).filter_by(id=cat_id, company_id=company_id).first()
    if not cat:
        _not_found("Product Category")
    return _build_category_response(db, cat)


def create_product_category(
    db: Session, company_id: UUID, data: ProductCategoryCreate
) -> ProductCategoryResponse:
    """Open a category, optionally at the top level.

    **Omitting the parent and sending an explicit null are different requests**,
    and they have to stay different. Omitting it means "wherever you normally
    put these", which is under the seeded All root (PROD-202b) and is what every
    existing caller relies on. Sending `null` means "this is a root of its own",
    which had no expression at all before — the default quietly reparented every
    attempt, so a second top-level category could not be created.
    """
    fields = data.model_fields_set
    if "parent_id" in fields:
        # Honour it exactly, null included.
        parent_id = data.parent_id
    else:
        default = _default_category(db, company_id)
        parent_id = default.id if default else None

    if parent_id is not None:
        parent = (
            db.query(ProductCategory)
            .filter_by(id=parent_id, company_id=company_id)
            .first()
        )
        if parent is None:
            _not_found("Parent category")

    cat = ProductCategory(
        company_id=company_id,
        name=data.name,
        parent_id=parent_id,
        cost_method=data.cost_method or CostMethod.standard,
        # None is a real answer here, not a missing one: it means "inherit",
        # which is what every category starts on.
        expiry_horizon_days=data.expiry_horizon_days,
    )
    _apply_category_valuation(db, company_id, cat, data)
    db.add(cat)
    recompute_complete_name(db, cat)
    safe_commit(db)
    db.refresh(cat)
    return _build_category_response(db, cat)


#: The seeded chart's stock accounts, by code. Odoo resolves these from
#: company-level `ir.property` defaults installed with the chart of accounts;
#: ours are seeded at fixed codes, which is the same idea with fewer moving
#: parts — see `accounting/seed.py`.
VALUATION_ACCOUNT_CODES: dict[str, str] = {
    "stock_valuation_account_id": "1210",  # Stock Valuation
    "stock_input_account_id": "1220",  # Stock Interim (Received)
    "stock_output_account_id": "1230",  # Stock Interim (Delivered)
    "stock_expense_account_id": "5000",  # Cost of Goods Sold
    "stock_price_difference_account_id": "5050",  # Purchase Price Difference
}


def resolve_default_valuation_accounts(
    db: Session, company_id: UUID
) -> dict[str, UUID | None]:
    """The five stock accounts this company would use, by seeded code.

    Returns a field-name → account-id map with `None` for anything the chart is
    missing, rather than raising: a tenant on a hand-built chart should still be
    able to turn valuation on and pick the accounts itself.
    """
    from api.v1.accounting.models import Account

    rows = (
        db.query(Account.code, Account.id)
        .filter(
            Account.company_id == company_id,
            Account.code.in_(VALUATION_ACCOUNT_CODES.values()),
        )
        .all()
    )
    by_code = {code: account_id for code, account_id in rows}
    return {field: by_code.get(code) for field, code in VALUATION_ACCOUNT_CODES.items()}


def _apply_category_valuation(db, company_id, cat, data) -> None:
    """Set the valuation mode and its five accounts on a category.

    Turning valuation **on** fills any account the caller did not name from the
    seeded chart, and leaves the ones it did name alone. This is what Odoo's
    Automated mode does — the accounts arrive already filled because they are
    company defaults, not because the parent category was copied — and it is why
    switching a category to Automatic does not immediately need an accountant.

    Nothing is *required* here. A blank account is refused later, at the moment
    something tries to post against it, with a message naming the category. That
    is Odoo's behaviour too, and it is the right one: the person configuring a
    category and the person validating a receipt are usually not the same person.
    """
    fields = data.model_fields_set
    if "stock_valuation" not in fields and not any(
        f in fields for f in VALUATION_ACCOUNT_CODES
    ):
        return

    if "stock_valuation" in fields:
        cat.stock_valuation = bool(data.stock_valuation)

    for field in VALUATION_ACCOUNT_CODES:
        if field in fields:
            setattr(cat, field, getattr(data, field))

    if cat.stock_valuation:
        defaults = resolve_default_valuation_accounts(db, company_id)
        for field, account_id in defaults.items():
            if getattr(cat, field, None) is None and account_id is not None:
                setattr(cat, field, account_id)


def update_product_category(
    db: Session, company_id: UUID, cat_id: UUID, data: ProductCategoryUpdate
) -> ProductCategoryResponse:
    cat = db.query(ProductCategory).filter_by(id=cat_id, company_id=company_id).first()
    if not cat:
        _not_found("Product Category")
    changes = data.model_dump(exclude_unset=True)
    if "parent_id" in changes:
        _check_category_recursion(db, cat, changes["parent_id"], company_id)

    # Valuation is applied by its own rules — turning it on backfills the
    # accounts from the seeded chart — so it must not be written by the plain
    # setattr loop below.
    valuation_fields = {"stock_valuation", *VALUATION_ACCOUNT_CODES}
    for k, v in changes.items():
        if k not in valuation_fields:
            setattr(cat, k, v)
    _apply_category_valuation(db, company_id, cat, data)

    recompute_complete_name(db, cat)
    safe_commit(db)
    db.refresh(cat)
    return _build_category_response(db, cat)


def delete_product_category(db: Session, company_id: UUID, cat_id: UUID) -> None:
    """Remove a category that nothing depends on.

    Two guards, and both are about damage the database would otherwise do
    quietly rather than refuse:

    * ``parent_id`` is ``ON DELETE CASCADE``, so removing a parent takes its
      whole subtree with it. Nobody clicking Delete on one row expects four to
      disappear.
    * ``product_templates.categ_id`` is ``ON DELETE SET NULL``, so any product
      in the category survives with no category at all — and a product with no
      category has no valuation accounts, which means its next movement silently
      stops posting to the ledger.

    Both are refused with the fix in the message. Neither is recoverable by the
    person who caused it.
    """
    cat = db.query(ProductCategory).filter_by(id=cat_id, company_id=company_id).first()
    if not cat:
        _not_found("Product Category")
    if cat.is_seed and cat.parent_id is None:
        # Odoo blocks unlinking product_category_all (product.py:64-68).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "You cannot delete this product category, "
                "it is the default generic category."
            ),
        )

    children = (
        db.query(ProductCategory)
        .filter_by(company_id=company_id, parent_id=cat.id)
        .count()
    )
    if children:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"'{cat.complete_name or cat.name}' has {children} "
                f"{'category' if children == 1 else 'categories'} beneath it. "
                "Delete or move those first — removing this one would take the "
                "whole branch with it."
            ),
        )

    products = (
        db.query(ProductTemplate)
        .filter_by(company_id=company_id, categ_id=cat.id)
        .count()
    )
    if products:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"'{cat.complete_name or cat.name}' still has {products} "
                f"{'product' if products == 1 else 'products'} in it. Move them "
                "to another category first — a product with no category has no "
                "valuation accounts, so its next movement would stop posting."
            ),
        )

    db.delete(cat)
    safe_commit(db)


def _check_category_recursion(
    db: Session, cat: ProductCategory, new_parent_id: UUID | None, company_id: UUID
) -> None:
    """Forbid parent cycles (Odoo _check_category_recursion, product.py:54-57).

    Setting the parent to the category itself, or to any of its descendants,
    would create a cycle. Detected by climbing the ancestor chain from the new
    parent — reaching ``cat`` means the new parent lives inside its subtree.
    """
    if new_parent_id is None:
        return
    if new_parent_id == cat.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="You cannot create recursive categories.",
        )
    node = (
        db.query(ProductCategory)
        .filter_by(id=new_parent_id, company_id=company_id)
        .first()
    )
    if node is None:
        _not_found("Parent category")
    while node is not None:
        if node.id == cat.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="You cannot create recursive categories.",
            )
        node = node.parent


def recompute_complete_name(db: Session, cat: ProductCategory) -> None:
    """Recompute ``complete_name`` for ``cat`` and cascade to its descendants.

    Mirrors Odoo's stored ``_compute_complete_name`` (product.py:37-43):
    ``"<parent.complete_name> / <name>"`` when parented, else the bare name.
    A ``name``/``parent_id`` change must reflow the whole subtree, so children
    are recomputed after the node (they read the node's fresh value).
    """
    if cat.parent_id:
        parent = db.query(ProductCategory).filter_by(id=cat.parent_id).first()
        parent_name = (parent.complete_name or parent.name) if parent else None
        cat.complete_name = f"{parent_name} / {cat.name}" if parent_name else cat.name
    else:
        cat.complete_name = cat.name
    db.flush()
    for child in cat.children:
        recompute_complete_name(db, child)


def compute_product_count(db: Session, cat: ProductCategory) -> int:
    """Count templates in this category's subtree (§4.1 — not a stored column).

    Odoo's ``_compute_product_count`` (product.py:45-52) sums templates over the
    category and all descendants (``categ_id child_of``), despite the field's
    help text; the code — and §4.1 — is the spec, so we count the subtree.
    """
    ids = _descendant_category_ids(db, cat)
    return db.query(ProductTemplate).filter(ProductTemplate.categ_id.in_(ids)).count()


def _descendant_category_ids(db: Session, cat: ProductCategory) -> list[UUID]:
    """Return ``cat.id`` plus every descendant id (the child_of subtree)."""
    ids = [cat.id]
    for child in cat.children:
        ids.extend(_descendant_category_ids(db, child))
    return ids


# ── Product Attribute ─────────────────────────────────────────────────────────


def _attribute_template_ids(db: Session, attr_id: UUID) -> list[UUID]:
    """Templates using this attribute via PTAL — INCLUDING archived lines
    (product_attribute.py:38-46 computes with active_test=False). PTAL has no
    `active` column until PROD-205a; once it does, this query must keep
    counting archived lines.
    """
    rows = (
        db.query(ProductTemplateAttributeLine.product_tmpl_id)
        .filter_by(attribute_id=attr_id)
        .distinct()
        .all()
    )
    return [r[0] for r in rows]


def _value_is_used(db: Session, value_id: UUID) -> bool:
    """A value is "used" when on any attribute line or materialized on any
    variant (product_attribute.py:129-136, 147-159).
    """
    on_line = db.execute(
        product_template_attr_line_values.select()
        .where(product_template_attr_line_values.c.value_id == value_id)
        .limit(1)
    ).first()
    if on_line:
        return True
    # Materialized as a PTAV (incl. archived) — PROD-206a: the raw-value m2m
    # is retired; materialization now lives in the PTAV layer.
    on_template = (
        db.query(ProductTemplateAttributeValue.id)
        .filter_by(product_attribute_value_id=value_id)
        .first()
    )
    return on_template is not None


def list_product_attributes(
    db: Session, company_id: UUID, include_archived: bool = False
) -> list[ProductAttributeResponse]:
    # include_archived per D-6c list convention; product.attribute has no
    # archive lifecycle in Odoo (§4.4), so the parameter is a no-op.
    rows = (
        db.query(ProductAttribute)
        .filter_by(company_id=company_id)
        # Odoo _order = 'sequence, id' (product_attribute.py:14).
        .order_by(ProductAttribute.sequence, ProductAttribute.id)
        .all()
    )
    return [_build_attribute_response(db, a) for a in rows]


def _build_attribute_response(
    db: Session, attr: ProductAttribute
) -> ProductAttributeResponse:
    tmpl_ids = _attribute_template_ids(db, attr.id)
    return ProductAttributeResponse(
        id=attr.id,
        name=attr.name,
        display_type=attr.display_type,
        create_variant=attr.create_variant,
        sequence=attr.sequence,
        values=[ProductAttributeValueResponse.model_validate(v) for v in attr.values],
        is_used_on_products=bool(tmpl_ids),
        product_tmpl_ids=tmpl_ids,
    )


def get_product_attribute(
    db: Session, company_id: UUID, attr_id: UUID
) -> ProductAttributeResponse:
    attr = (
        db.query(ProductAttribute).filter_by(id=attr_id, company_id=company_id).first()
    )
    if not attr:
        _not_found("Attribute")
    return _build_attribute_response(db, attr)


def create_product_attribute(
    db: Session, company_id: UUID, data: ProductAttributeCreate
) -> ProductAttributeResponse:
    attr = ProductAttribute(
        company_id=company_id,
        name=data.name,
        display_type=data.display_type,
        create_variant=data.create_variant,
        sequence=data.sequence,
    )
    db.add(attr)
    safe_commit(db)
    db.refresh(attr)
    return _build_attribute_response(db, attr)


def update_product_attribute(
    db: Session, company_id: UUID, attr_id: UUID, data: ProductAttributeUpdate
) -> ProductAttributeResponse:
    attr = (
        db.query(ProductAttribute).filter_by(id=attr_id, company_id=company_id).first()
    )
    if not attr:
        _not_found("Attribute")
    changes = data.model_dump(exclude_unset=True)
    # create_variant is immutable once the attribute is used on any product —
    # changing it would invalidate existing combinations without recomputing
    # them (product_attribute.py:51-65). Writing the same value back is a no-op.
    if (
        "create_variant" in changes
        and changes["create_variant"] != attr.create_variant
        and _attribute_template_ids(db, attr.id)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"You cannot change the Variants Creation Mode of the attribute "
                f"{attr.name} because it is used on at least one product."
            ),
        )
    for k, v in changes.items():
        setattr(attr, k, v)
    safe_commit(db)
    db.refresh(attr)
    return _build_attribute_response(db, attr)


def delete_product_attribute(db: Session, company_id: UUID, attr_id: UUID) -> None:
    attr = (
        db.query(ProductAttribute).filter_by(id=attr_id, company_id=company_id).first()
    )
    if not attr:
        _not_found("Attribute")
    if _attribute_template_ids(db, attr.id):
        # product_attribute.py:75-82.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"You cannot delete the attribute {attr.name} because it is "
                f"used on at least one product."
            ),
        )
    db.delete(attr)  # CASCADE removes its values.
    safe_commit(db)


def add_attribute_value(
    db: Session, company_id: UUID, attr_id: UUID, data: ProductAttributeValueCreate
) -> ProductAttributeValueResponse:
    attr = (
        db.query(ProductAttribute).filter_by(id=attr_id, company_id=company_id).first()
    )
    if not attr:
        _not_found("Attribute")
    _check_value_name_free(db, attr_id, data.name)
    val = ProductAttributeValue(
        company_id=company_id,
        attribute_id=attr_id,
        name=data.name,
        html_color=data.html_color,
        is_custom=data.is_custom,
        sequence=data.sequence,
    )
    db.add(val)
    safe_commit(db)
    db.refresh(val)
    return ProductAttributeValueResponse.model_validate(val)


def update_attribute_value(
    db: Session,
    company_id: UUID,
    attr_id: UUID,
    value_id: UUID,
    data: ProductAttributeValueUpdate,
) -> ProductAttributeValueResponse:
    val = (
        db.query(ProductAttributeValue)
        .filter_by(id=value_id, attribute_id=attr_id, company_id=company_id)
        .first()
    )
    if not val:
        _not_found("Attribute value")
    changes = data.model_dump(exclude_unset=True)
    if (
        "attribute_id" in changes
        and changes["attribute_id"] != val.attribute_id
        and _value_is_used(db, val.id)
    ):
        # product_attribute.py:129-136.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"You cannot change the attribute of the value {val.name} "
                f"because it is used on at least one product."
            ),
        )
    if "name" in changes and changes["name"] != val.name:
        _check_value_name_free(db, val.attribute_id, changes["name"])
    for k, v in changes.items():
        setattr(val, k, v)
    safe_commit(db)
    db.refresh(val)
    return ProductAttributeValueResponse.model_validate(val)


def delete_attribute_value(
    db: Session, company_id: UUID, attr_id: UUID, value_id: UUID
) -> None:
    val = (
        db.query(ProductAttributeValue)
        .filter_by(id=value_id, attribute_id=attr_id, company_id=company_id)
        .first()
    )
    if not val:
        _not_found("Attribute value")
    if _value_is_used(db, val.id):
        # product_attribute.py:147-159 — used on products or ever materialized
        # on variants that cannot be deleted.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"You cannot delete the value {val.name} because it is used "
                f"on at least one product."
            ),
        )
    db.delete(val)
    safe_commit(db)


def _check_value_name_free(db: Session, attr_id: UUID, name: str) -> None:
    dup = (
        db.query(ProductAttributeValue)
        .filter_by(attribute_id=attr_id, name=name)
        .first()
    )
    if dup:
        # SQL constraint uq_attr_value_name_per_attribute, surfaced as a 422
        # with Odoo's message (product_attribute.py:107-109).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "You cannot create two values with the same name for the "
                "same attribute."
            ),
        )


# ── Product Template ──────────────────────────────────────────────────────────


# The D-1 single-variant proxy fields accepted on template payloads.
def _checked_species_id(db: Session, company_id: UUID, species_id):
    """Species belongs to HR and to this tenant.

    The FK alone is not tenancy — Postgres will accept another company's
    species id, and the product then reads back carrying that company's species
    name. Owned by `test_management`, checked here because this is where the
    column is written.
    """
    if species_id is None:
        return None
    from api.v1.hr.models import Species

    exists = (
        db.query(Species.id)
        .filter(Species.id == species_id, Species.company_id == company_id)
        .first()
    )
    if exists is None:
        _not_found("Species")
    return species_id


_PROXY_FIELDS = ("default_code", "barcode", "standard_price", "volume", "weight")


def _default_uom(db: Session, company_id: UUID) -> UoM | None:
    """The seeded "Units" UoM — the §4.2 create default."""
    units = (
        db.query(UoM)
        .filter_by(company_id=company_id, name="Units", is_seed=True)
        .first()
    )
    return units or db.query(UoM).filter_by(company_id=company_id).first()


def _check_uom_po_category(db: Session, uom_id: UUID, uom_po_id: UUID) -> bool:
    """True when both UoMs share a category (product_template.py:386-390)."""
    a = db.query(UoM).filter_by(id=uom_id).first()
    b = db.query(UoM).filter_by(id=uom_po_id).first()
    return bool(a and b and a.category_id == b.category_id)


def product_templates_query(
    db: Session,
    company_id: UUID,
    *,
    q: str | None = None,
    type: ProductType | None = None,
    categ_id: UUID | None = None,
    sale_ok: bool | None = None,
    purchase_ok: bool | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    sort: str | None = None,
    group_by: "ProductGrouping | None" = None,
    group_key: str | None = None,
    can_read_cost: bool = True,
):
    """The catalogue, filtered.

    Two separate questions about archiving, because they are genuinely
    different ones and one flag could not answer both:

    * ``include_archived`` widens the list to active AND archived. That is the
      export case — everything, whatever its state.
    * ``archived_only`` narrows it to the archived ones. That is what a filter
      labelled "Archived" in a filter menu means, and what the products list
      sends. It used to send ``include_archived``, which showed every product
      and merely stopped hiding the archived ones — a filter that added rows
      instead of removing them.

    ``archived_only`` wins when both are set: a caller asking for exactly one
    state has been more specific than one asking for both.

    ``group_by`` with ``group_key`` narrows to one group of the grouped list —
    the rows under one heading of ``product_template_groups``, by the same rule
    that counted them.

    Returns the Select and the transformer that builds responses, so the
    endpoint pages in SQL and builds — and fetches stock for — one page only.
    """
    from sqlalchemy import case
    from sqlalchemy.orm import selectinload

    query = _filtered_templates(
        db,
        company_id,
        sa_select(ProductTemplate).options(selectinload(ProductTemplate.variants)),
        q=q,
        type=type,
        categ_id=categ_id,
        sale_ok=sale_ok,
        purchase_ok=purchase_ok,
        include_archived=include_archived,
        archived_only=archived_only,
        group_by=group_by,
        group_key=group_key,
    )

    key = (sort or "name").lstrip("-")
    desc = (sort or "").startswith("-")

    def _dir(col):
        return col.desc() if desc else col.asc()

    if key == "category":
        # Sort by the category's display name; a secondary name sort keeps rows
        # within a category deterministic. Uncategorized rows sort last (asc).
        query = query.outerjoin(
            ProductCategory, ProductTemplate.categ_id == ProductCategory.id
        ).order_by(_dir(ProductCategory.complete_name), ProductTemplate.name.asc())
    elif key == "type":
        query = query.order_by(_dir(ProductTemplate.type), ProductTemplate.name.asc())
    elif key == "cost" and can_read_cost:
        # standard_price is the single-variant proxy (D-1): the one active
        # variant's cost, and 0.0 otherwise — the figure the list displays.
        # Expressed in SQL so the order holds across pages. Without read_cost
        # every cost is masked, so the order falls through to the name below
        # rather than leaking which products cost more.
        active = (ProductVariant.product_tmpl_id == ProductTemplate.id) & (
            ProductVariant.active.is_(True)
        )
        active_count = (
            sa_select(func.count(ProductVariant.id))
            .where(active)
            .correlate(ProductTemplate)
            .scalar_subquery()
        )
        single_cost = (
            sa_select(func.max(ProductVariant.standard_price))
            .where(active)
            .correlate(ProductTemplate)
            .scalar_subquery()
        )
        cost = case((active_count == 1, func.coalesce(single_cost, 0)), else_=0)
        query = query.order_by(_dir(cost), ProductTemplate.name.asc())
    else:
        sort_map = {
            "name": ProductTemplate.name,
            "list_price": ProductTemplate.list_price,
            "sequence": ProductTemplate.sequence,
        }
        query = query.order_by(_dir(sort_map.get(key, ProductTemplate.name)))
    # A page boundary between two equal values must fall the same way on every
    # request, or a row shows on two pages and another on none.
    query = query.order_by(ProductTemplate.id)

    def build(rows) -> list[ProductTemplateResponse]:
        rows = list(rows)
        # One grouped stock query for the page, not one per row (NAP-132).
        quantities = batch_stock_quantities(db, rows)
        vendor_refs = preferred_vendor_codes(db, company_id, [t.id for t in rows])
        return [
            _build_template_response(
                db,
                t,
                can_read_cost=can_read_cost,
                quantities=quantities[t.id],
                vendor_refs=vendor_refs,
            )
            for t in rows
        ]

    return query, build


class ProductGrouping(str, enum.Enum):
    category = "category"
    type = "type"


#: The group key of products with no category — a real heading in the grouped
#: list, and a key the list can be narrowed to like any other.
NO_CATEGORY_KEY = "none"


def _filtered_templates(
    db: Session,
    company_id: UUID,
    query,
    *,
    q: str | None = None,
    type: ProductType | None = None,
    categ_id: UUID | None = None,
    sale_ok: bool | None = None,
    purchase_ok: bool | None = None,
    include_archived: bool = False,
    archived_only: bool = False,
    group_by: "ProductGrouping | None" = None,
    group_key: str | None = None,
):
    """The catalogue's filters, applied to any select over templates.

    One place for them, so the grouped list's headings and the rows under each
    heading are always counted by the same rule — a heading reading "Reagents
    (40)" must open onto forty products.
    """
    query = query.where(ProductTemplate.company_id == company_id)
    if archived_only:
        query = query.filter(ProductTemplate.active.is_(False))
    elif not include_archived:
        query = query.filter(ProductTemplate.active.is_(True))
    if type:
        query = query.filter(ProductTemplate.type == type)
    if categ_id:
        # The SUBTREE, not an exact match (NAP-220).
        #
        # `product_count` on the category screen already counts the subtree,
        # and that is the number people click. An exact filter behind it made
        # a row reading "Products: 12" open a list of 3 — a visible arithmetic
        # lie on arrival. The count is the contract; the filter has to meet it.
        #
        # It also matches what "under a category" means to the person asking:
        # a parent usually holds nothing directly, so exact-matching one
        # returned empty and read as broken rather than as "look one level
        # down".
        cat = (
            db.query(ProductCategory)
            .filter_by(id=categ_id, company_id=company_id)
            .first()
        )
        # Another tenant's category resolves to nothing rather than to their
        # products.
        subtree = _descendant_category_ids(db, cat) if cat is not None else []
        query = query.filter(ProductTemplate.categ_id.in_(subtree))
    if sale_ok is not None:
        query = query.filter(ProductTemplate.sale_ok == sale_ok)
    if purchase_ok is not None:
        query = query.filter(ProductTemplate.purchase_ok == purchase_ok)
    if q and q.strip():
        # What someone would type to find a product: its name, our internal
        # reference or barcode (on its variants), or the code any vendor uses
        # for it (product_suppliers). It used to be the name only, so
        # searching the list by a code found nothing.
        pattern = contains_pattern(q)
        query = query.filter(
            or_(
                ProductTemplate.name.ilike(pattern, escape=LIKE_ESCAPE),
                sa_exists().where(
                    ProductVariant.product_tmpl_id == ProductTemplate.id,
                    or_(
                        ProductVariant.default_code.ilike(pattern, escape=LIKE_ESCAPE),
                        ProductVariant.barcode.ilike(pattern, escape=LIKE_ESCAPE),
                    ),
                ),
                sa_exists().where(
                    ProductSupplier.company_id == company_id,
                    ProductSupplier.product_tmpl_id == ProductTemplate.id,
                    ProductSupplier.product_code.ilike(pattern, escape=LIKE_ESCAPE),
                ),
            )
        )

    if group_by == ProductGrouping.category:
        if group_key == NO_CATEGORY_KEY:
            query = query.filter(ProductTemplate.categ_id.is_(None))
        else:
            # A key that is not a category of ours narrows to nothing, rather
            # than failing the whole list.
            try:
                query = query.filter(ProductTemplate.categ_id == UUID(str(group_key)))
            except ValueError:
                query = query.filter(sa_false())
    elif group_by == ProductGrouping.type:
        try:
            query = query.filter(ProductTemplate.type == ProductType(group_key))
        except ValueError:
            query = query.filter(sa_false())
    return query


def product_template_groups(
    db: Session,
    company_id: UUID,
    by: ProductGrouping,
    **filters,
) -> list[dict]:
    """The grouped list's headings: each category or type, and how many match.

    One grouped COUNT, not the catalogue: grouping used to fetch every product
    to sort them into buckets in the browser. The rows under a heading are then
    paged on their own, through the list endpoint with the same ``group_by``.
    Not paged itself — there are as many headings as categories, or as types.
    """
    if by == ProductGrouping.category:
        stmt = (
            sa_select(
                ProductTemplate.categ_id,
                ProductCategory.complete_name,
                ProductCategory.name,
                func.count(ProductTemplate.id),
            )
            .select_from(ProductTemplate)
            .outerjoin(ProductCategory, ProductCategory.id == ProductTemplate.categ_id)
        )
        stmt = _filtered_templates(db, company_id, stmt, **filters).group_by(
            ProductTemplate.categ_id,
            ProductCategory.complete_name,
            ProductCategory.name,
        )
        groups = [
            {
                "key": str(categ_id) if categ_id else NO_CATEGORY_KEY,
                "label": (complete or name or "—") if categ_id else "Uncategorized",
                "count": count,
            }
            for categ_id, complete, name, count in db.execute(stmt).all()
        ]
    else:
        stmt = sa_select(
            ProductTemplate.type, func.count(ProductTemplate.id)
        ).select_from(ProductTemplate)
        stmt = _filtered_templates(db, company_id, stmt, **filters).group_by(
            ProductTemplate.type
        )
        groups = [
            {"key": kind.value, "label": kind.value, "count": count}
            for kind, count in db.execute(stmt).all()
        ]
    return sorted(groups, key=lambda g: g["label"].lower())


def get_product_template(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    *,
    can_read_cost: bool = True,
    partner_id: UUID | None = None,
) -> ProductTemplateResponse:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    response = _build_template_response(db, t, can_read_cost=can_read_cost)
    if partner_id is not None:
        # D-7 partner context: template-level supplier aliases override the
        # displayed code/name (product.py:457-523).
        alias = _seller_alias(db, company_id, t.id, None, partner_id)
        if alias is not None:
            code = alias.product_code or response.default_code
            name = alias.product_name or t.name
            if alias.product_code:
                response.default_code = alias.product_code
            response.display_name = f"[{code}] {name}" if code else name
    return response


def create_product_template(
    db: Session,
    company_id: UUID,
    data: ProductTemplateCreate,
    *,
    can_read_cost: bool = True,
    actor_id: UUID | None = None,
) -> ProductTemplateResponse:
    """Create a product with the vendor prices typed on its form, in one
    transaction (Nii, 2026-10-20): both are saved, or — if any price is
    refused — neither, with the reason filed under that price's row
    (`suppliers.<n>.<field>`) so the form keeps everything typed."""
    template = insert_product_template(db, company_id, data)
    for n, line in enumerate(data.suppliers):
        try:
            add_supplier(
                db,
                company_id,
                line.model_copy(
                    update={"product_tmpl_id": template.id, "product_id": None}
                ),
                actor_id=actor_id,
            )
        except HTTPException as exc:
            db.rollback()
            raise _for_supplier_row(exc, n) from exc
    safe_commit(db)
    db.refresh(template)
    return _build_template_response(db, template, can_read_cost=can_read_cost)


def _for_supplier_row(exc: HTTPException, n: int) -> HTTPException:
    """A vendor price refusal, filed under the n-th price on the form."""
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("fields"):
        message = detail.get("message") or next(iter(detail["fields"].values()))
        fields = {f"suppliers.{n}.{k}": v for k, v in detail["fields"].items()}
    else:
        message = str(detail)
        fields = {f"suppliers.{n}.partner_id": message}
    return HTTPException(
        status_code=exc.status_code, detail={"message": message, "fields": fields}
    )


def insert_product_template(
    db: Session, company_id: UUID, data: ProductTemplateCreate
) -> ProductTemplate:
    """Everything creating a product does, short of committing.

    The one-at-a-time create commits straight after; the bulk import calls
    this for each row inside one transaction, so a file of five hundred
    products is one commit rather than five hundred — and every product it
    makes goes through exactly the rules a hand-made one does.
    """
    taxes = db.query(Tax).filter(Tax.id.in_(data.tax_ids)).all() if data.tax_ids else []

    categ_id = data.categ_id
    if categ_id is None:
        # Default category is the seeded "All" root (§4.2).
        default = _default_category(db, company_id)
        categ_id = default.id if default else None

    # The costing method follows the category unless the caller names one, the
    # way Odoo has the product inherit `property_cost_method`. Only on create:
    # changing a category's default later must not re-cost the products already
    # in it, because that is a stock revaluation rather than a settings edit.
    cost_method = data.cost_method
    if cost_method is None and categ_id is not None:
        category = (
            db.query(ProductCategory)
            .filter_by(id=categ_id, company_id=company_id)
            .first()
        )
        if category is not None:
            cost_method = category.cost_method
    if cost_method is None:
        cost_method = CostMethod.standard

    uom_id = data.uom_id
    if uom_id is None:
        default_uom = _default_uom(db, company_id)
        if default_uom is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No unit of measure available; seed UoMs first.",
            )
        uom_id = default_uom.id
    uom_po_id = data.uom_po_id or uom_id
    if not _check_uom_po_category(db, uom_id, uom_po_id):
        # ValidationError on create (product_template.py:386-390).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The default Unit of Measure and the purchase Unit of Measure "
                "must be in the same category."
            ),
        )

    # lst_price is a writable alias of list_price (§4.2).
    list_price = data.list_price
    if list_price is None:
        list_price = data.lst_price if data.lst_price is not None else Decimal("1.0")

    _validate_inventory_config(data.type, data.is_storable, data.tracking)

    template = ProductTemplate(
        company_id=company_id,
        name=data.name,
        type=data.type,
        is_storable=data.is_storable,
        tracking=data.tracking,
        # Accepted by the schema all along and silently dropped here, so a
        # batch size given at create never landed (NAP-211).
        units_per_batch=data.units_per_batch,
        cost_method=cost_method,
        list_price=list_price,
        sequence=data.sequence,
        description=data.description,
        description_purchase=data.description_purchase,
        description_sale=data.description_sale,
        uom_id=uom_id,
        uom_po_id=uom_po_id,
        categ_id=categ_id,
        sale_ok=data.sale_ok,
        purchase_ok=data.purchase_ok,
        color=data.color,
        is_test_system=data.is_test_system,
        species_id=_checked_species_id(db, company_id, data.species_id),
        sex=data.sex,
        use_in_quotation=data.use_in_quotation,
    )
    template.taxes = taxes
    db.add(template)
    db.flush()

    # Template create converges on the §5.1 pipeline (PROD-206a) — with no
    # attribute lines it yields exactly one empty-combination variant.
    variant_engine.regenerate_variants(db, template)

    # Proxy values passed at template-create are re-applied to the first
    # variant after variant creation (product_template.py:414-431).
    variant = _proxy_variant(template)
    if variant is not None:
        for field in _PROXY_FIELDS:
            value = getattr(data, field)
            if value is not None:
                setattr(variant, field, value)
    db.flush()
    return template


def update_product_template(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    data: ProductTemplateUpdate,
    *,
    can_update_cost: bool = True,
    can_read_cost: bool = True,
) -> ProductTemplateResponse:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    payload = data.model_dump(exclude_unset=True)
    tax_ids = payload.pop("tax_ids", None)
    proxy_changes = {f: payload.pop(f) for f in _PROXY_FIELDS if f in payload}

    if "standard_price" in proxy_changes and not can_update_cost:
        # D-13: cost writes require update_cost.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You'll need 'update_cost' access rights to change the cost.",
        )

    # lst_price alias.
    lst_price = payload.pop("lst_price", None)
    if lst_price is not None and "list_price" not in payload:
        payload["list_price"] = lst_price

    # Validate against the RESULTING row, not just the payload — flipping a
    # storable product to service must fail even when is_storable isn't sent.
    _validate_inventory_config(
        payload.get("type", t.type),
        payload.get("is_storable", t.is_storable),
        payload.get("tracking", t.tracking),
    )

    if "species_id" in payload:
        payload["species_id"] = _checked_species_id(
            db, company_id, payload["species_id"]
        )

    for k, v in payload.items():
        setattr(t, k, v)

    # write() silently forces uom_po_id = uom_id on category mismatch
    # (product_template.py:435-440) — contrast the 422 on create.
    if ("uom_id" in payload or "uom_po_id" in payload) and not _check_uom_po_category(
        db, t.uom_id, t.uom_po_id
    ):
        t.uom_po_id = t.uom_id

    # §5.6 template write rules (product_template.py:442-446): re-activation
    # with 0 active variants regenerates (reactivating possible archived
    # rows); archiving archives ALL variants incl. already archived.
    if "active" in payload:
        if payload["active"] and not [v for v in t.variants if v.active]:
            variant_engine.regenerate_variants(db, t)
        elif not payload["active"]:
            for variant in t.variants:
                variant.active = False

    if tax_ids is not None:
        t.taxes = db.query(Tax).filter(Tax.id.in_(tax_ids)).all()

    # D-1: proxy writes propagate to the single variant ONLY when
    # product_variant_count == 1 (product_template.py:222-240); barcode also
    # reaches the single archived variant when 0 active (266-290).
    if proxy_changes:
        barcode_value = proxy_changes.pop("barcode", None)
        proxy = _proxy_variant(t)
        if proxy is not None:
            for field, value in proxy_changes.items():
                setattr(proxy, field, value)
        if barcode_value is not None:
            barcode_v = _barcode_variant(t)
            if barcode_v is not None:
                barcode_v.barcode = barcode_value

    safe_commit(db)
    db.refresh(t)
    return _build_template_response(db, t, can_read_cost=can_read_cost)


def copy_product_template(
    db: Session, company_id: UUID, template_id: UUID, *, can_read_cost: bool = True
) -> ProductTemplateResponse:
    """Deep copy (product_template.py:457-465): name gets " (copy)";
    attribute lines are copied (copy=True); barcode/default_code are
    copy=False and never duplicated; the copy's variants regenerate fresh.
    """
    src = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not src:
        _not_found("Product")

    copy = ProductTemplate(
        company_id=company_id,
        name=f"{src.name} (copy)",
        type=src.type,
        # Inventory config is part of what the product IS, so it copies with it
        # (NAP-131). The copy still starts with no stock of its own.
        is_storable=src.is_storable,
        tracking=src.tracking,
        cost_method=src.cost_method,
        list_price=src.list_price,
        sequence=src.sequence,
        description=src.description,
        description_purchase=src.description_purchase,
        description_sale=src.description_sale,
        uom_id=src.uom_id,
        uom_po_id=src.uom_po_id,
        categ_id=src.categ_id,
        sale_ok=src.sale_ok,
        purchase_ok=src.purchase_ok,
        color=src.color,
        currency=src.currency,
    )
    copy.taxes = list(src.taxes)
    db.add(copy)
    db.flush()

    # Only active lines are copied (Odoo o2m copy respects active_test).
    for line in [ln for ln in src.attribute_lines if ln.active]:
        new_line = ProductTemplateAttributeLine(
            company_id=company_id,
            product_tmpl_id=copy.id,
            attribute_id=line.attribute_id,
            sequence=line.sequence,
        )
        new_line.values = list(line.values)
        db.add(new_line)
    db.flush()

    variant_engine.regenerate_variants(db, copy)

    # volume/weight follow the copy (copied fields); cost/codes do not.
    src_proxy = _proxy_variant(src)
    copy_proxy = _proxy_variant(copy)
    if src_proxy is not None and copy_proxy is not None:
        copy_proxy.volume = src_proxy.volume
        copy_proxy.weight = src_proxy.weight

    safe_commit(db)
    db.refresh(copy)
    return _build_template_response(db, copy, can_read_cost=can_read_cost)


def archive_product_template(db: Session, company_id: UUID, template_id: UUID) -> None:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    t.active = False
    # §5.6: template.archive archives ALL variants, incl. already archived
    # (product_template.py:444-445).
    for variant in t.variants:
        variant.active = False
    safe_commit(db)


def delete_product_template(db: Session, company_id: UUID, template_id: UUID) -> None:
    """Hard delete. Blocked (409) when the template OR any of its variants is
    referenced by a non-CASCADE FK (the D-5 registry — e.g. a sale line);
    otherwise removed, DB CASCADE clearing owned children (variants, attribute
    lines, PTAVs, images, packaging, supplierinfo). Archive instead when blocked.
    """
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")

    variant_ids = {v.id for v in t.variants}
    blocked = referenced_ids(db, "product_variants", variant_ids) or referenced_ids(
        db, "product_templates", {t.id}
    )
    if blocked:
        references = _product_references(db, t.id, variant_ids)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "product_referenced",
                "message": _referenced_message(t.name, references),
                "references": references,
            },
        )

    db.delete(t)
    safe_commit(db)


# How each blocking reference reads to a person, and which column names the
# document it belongs to — "2 sales orders", not "5 sale_order_lines". None
# means the row is the thing (a stock movement). Move lines are left out: they
# are the detail of a stock movement, and counting both says the same twice.
_REFERENCE_LABELS: dict[str, tuple[str, str, str | None]] = {
    "stock_moves": ("stock movement", "stock movements", None),
    "stock_count_lines": ("stock count", "stock counts", "count_id"),
    "sale_order_lines": ("sales order", "sales orders", "order_id"),
    "purchase_order_lines": ("purchase order", "purchase orders", "order_id"),
    "invoice_lines": ("invoice or bill", "invoices or bills", "invoice_id"),
}
_REFERENCE_SKIP = {"stock_move_lines"}


def _product_references(db: Session, template_id: UUID, variant_ids: set) -> list[dict]:
    """What is holding a product, in words and counts, for the delete refusal.

    Walks the same registry the block itself uses, so a table added later
    still blocks deletion — it is only described generically until it gets a
    label above.
    """
    found: list[dict] = []
    for target, ids in (
        ("product_variants", variant_ids),
        ("product_templates", {template_id}),
    ):
        if not ids:
            continue
        for column in referencing_columns(target):
            table = column.table
            if table.name in _REFERENCE_SKIP:
                continue
            singular, plural, parent = _REFERENCE_LABELS.get(
                table.name, ("other record", "other records", None)
            )
            counted = table.c[parent] if parent else table.c.id
            n = db.execute(
                sa_select(func.count(func.distinct(counted))).where(
                    column.in_(list(ids))
                )
            ).scalar()
            if n:
                found.append({"what": singular if n == 1 else plural, "count": n})
    return found


def _referenced_message(name: str, references: list[dict]) -> str:
    parts = [f"{r['count']} {r['what']}" for r in references] or ["records that use it"]
    listed = (
        parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    )
    return (
        f"{name} can't be deleted: it appears on {listed}, and deleting it would "
        "break that history. Archive it instead — it disappears from lists and "
        "pickers, and its history stays."
    )


# ── Attribute lines + variant regeneration ────────────────────────────────────


def add_attribute_line(
    db: Session, company_id: UUID, template_id: UUID, data: AttributeLineCreate
) -> None:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    existing = (
        db.query(ProductTemplateAttributeLine)
        .filter_by(product_tmpl_id=template_id, attribute_id=data.attribute_id)
        .first()
    )
    if existing is not None and existing.active:
        raise HTTPException(
            status_code=409, detail="Attribute line already exists on this product"
        )

    values = (
        db.query(ProductAttributeValue)
        .filter(
            ProductAttributeValue.id.in_(data.value_ids),
            ProductAttributeValue.attribute_id == data.attribute_id,
        )
        .all()
    )
    if not values:
        raise HTTPException(
            status_code=422, detail="No valid attribute values provided"
        )

    if existing is not None:
        # §4.6 (product_attribute.py:201-235): creating a line for a
        # (template, attribute) with an ARCHIVED line reactivates that exact
        # row — identity preserved for its PTAVs and variants.
        existing.active = True
        existing.values = values
    else:
        line = ProductTemplateAttributeLine(
            company_id=company_id,
            product_tmpl_id=template_id,
            attribute_id=data.attribute_id,
            sequence=len(t.attribute_lines),
        )
        line.values = values
        db.add(line)
    db.flush()

    variant_engine.regenerate_variants(db, t)
    safe_commit(db)


def remove_attribute_line(
    db: Session, company_id: UUID, template_id: UUID, line_id: UUID
) -> None:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    line = (
        db.query(ProductTemplateAttributeLine)
        .filter_by(id=line_id, product_tmpl_id=template_id)
        .first()
    )
    if not line:
        _not_found("Attribute line")
    # §4.6 PTAL unlink — deletes the line's active PTAVs, delete-or-archives
    # the line, then regenerates (product_attribute.py:273-305).
    variant_engine.unlink_attribute_lines(db, [line])
    safe_commit(db)


def _build_template_with_variants(
    db: Session, template: ProductTemplate, *, can_read_cost: bool = True
) -> ProductTemplateWithVariantsResponse:
    base = _build_template_response(db, template, can_read_cost=can_read_cost)
    return ProductTemplateWithVariantsResponse(
        **base.model_dump(),
        variants=[
            _build_variant_response(template, v) for v in template.variants if v.active
        ],
    )


def set_attribute_lines(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    data: AttributeLinesPut,
    *,
    can_read_cost: bool = True,
) -> ProductTemplateWithVariantsResponse:
    """D-6b declarative line set: diff against current lines, create new ones,
    REACTIVATE archived lines with the same (template, attribute) key
    (product_attribute.py:201-235 — identity preserved), update values, and
    unlink-or-archive lines absent from the payload; then ONE §5.1
    regeneration in the same transaction."""
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")

    desired_attr_ids = [item.attribute_id for item in data.lines]
    if len(desired_attr_ids) != len(set(desired_attr_ids)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Duplicate attribute in the requested lines.",
        )

    # Validate every desired line up-front (§4.6, product_attribute.py:
    # 185-199): an active line needs ≥1 value, all belonging to its attribute.
    values_by_attr: dict[UUID, list[ProductAttributeValue]] = {}
    for item in data.lines:
        if not item.value_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="An active attribute line must have at least one value.",
            )
        values = (
            db.query(ProductAttributeValue)
            .filter(
                ProductAttributeValue.id.in_(item.value_ids),
                ProductAttributeValue.company_id == company_id,
            )
            .all()
        )
        if len(values) != len(set(item.value_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unknown attribute value in the requested lines.",
            )
        if any(v.attribute_id != item.attribute_id for v in values):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "You cannot associate a value with an attribute it does "
                    "not belong to."
                ),
            )
        values_by_attr[item.attribute_id] = values

    current_by_attr = {line.attribute_id: line for line in t.attribute_lines}
    to_unlink = [
        line
        for line in t.attribute_lines
        if line.active and line.attribute_id not in set(desired_attr_ids)
    ]

    for idx, item in enumerate(data.lines):
        line = current_by_attr.get(item.attribute_id)
        if line is None:
            line = ProductTemplateAttributeLine(
                company_id=company_id,
                product_tmpl_id=t.id,
                attribute_id=item.attribute_id,
                sequence=idx,
            )
            line.values = values_by_attr[item.attribute_id]
            db.add(line)
            t.attribute_lines.append(line)
        else:
            # Same (template, attribute) row — reactivate if archived.
            line.active = True
            line.sequence = idx
            line.values = values_by_attr[item.attribute_id]

    variant_engine.unlink_attribute_lines(db, to_unlink, regenerate=False)
    db.flush()
    variant_engine.regenerate_variants(db, t)
    safe_commit(db)
    db.refresh(t)
    return _build_template_with_variants(db, t, can_read_cost=can_read_cost)


def add_ptav_exclusion(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    ptav_id: UUID,
    data: PTAVExclusionCreate,
) -> PTAVExclusionResponse:
    """§4.8 — create an exclusion owned by the PTAV. Writing `exclude_for`
    triggers regeneration of the OWNER's template
    (product_attribute.py:470-473)."""
    ptav = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(id=ptav_id, company_id=company_id, product_tmpl_id=template_id)
        .first()
    )
    if not ptav:
        _not_found("Attribute value")
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")

    target_tmpl_id = data.product_tmpl_id or template_id
    if target_tmpl_id != template_id:
        target = (
            db.query(ProductTemplate)
            .filter_by(id=target_tmpl_id, company_id=company_id)
            .first()
        )
        if not target:
            _not_found("Target product")

    values: list[ProductTemplateAttributeValue] = []
    if data.value_ids:
        values = (
            db.query(ProductTemplateAttributeValue)
            .filter(
                ProductTemplateAttributeValue.id.in_(data.value_ids),
                ProductTemplateAttributeValue.company_id == company_id,
            )
            .all()
        )
        if len(values) != len(set(data.value_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unknown attribute value in the exclusion.",
            )
        if any(v.product_tmpl_id != target_tmpl_id for v in values):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Exclusion values must belong to the target template.",
            )

    exclusion = ProductTemplateAttributeExclusion(
        company_id=company_id, product_tmpl_id=target_tmpl_id
    )
    exclusion.value_ids = values
    # Append through the relationship so the owner's loaded exclude_for
    # collection is coherent for the regeneration that follows.
    ptav.exclude_for.append(exclusion)
    db.flush()
    variant_engine.regenerate_variants(db, t)
    safe_commit(db)
    db.refresh(exclusion)
    return PTAVExclusionResponse(
        id=exclusion.id,
        product_template_attribute_value_id=ptav.id,
        product_tmpl_id=exclusion.product_tmpl_id,
        value_ids=[v.id for v in exclusion.value_ids],
    )


def remove_ptav_exclusion(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    ptav_id: UUID,
    exclusion_id: UUID,
) -> None:
    ptav = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(id=ptav_id, company_id=company_id, product_tmpl_id=template_id)
        .first()
    )
    if not ptav:
        _not_found("Attribute value")
    exclusion = (
        db.query(ProductTemplateAttributeExclusion)
        .filter_by(
            id=exclusion_id,
            company_id=company_id,
            product_template_attribute_value_id=ptav_id,
        )
        .first()
    )
    if not exclusion:
        _not_found("Exclusion")
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")

    # Remove through the relationship (delete-orphan cascade) so the loaded
    # exclude_for collection is coherent for the regeneration.
    ptav.exclude_for.remove(exclusion)
    db.flush()
    variant_engine.regenerate_variants(db, t)
    safe_commit(db)


# ── Attribute-line / PTAV read + PTAV update (§8.3, PROD-223) ─────────────────


def _build_ptav_response(ptav: ProductTemplateAttributeValue) -> PTAVResponse:
    pav = ptav.product_attribute_value
    return PTAVResponse(
        id=ptav.id,
        product_attribute_value_id=ptav.product_attribute_value_id,
        name=pav.name if pav else "",
        html_color=pav.html_color if pav else None,
        is_custom=pav.is_custom if pav else False,
        price_extra=ptav.price_extra,
        ptav_active=ptav.ptav_active,
        exclusions=[
            PTAVExclusionResponse(
                id=excl.id,
                product_template_attribute_value_id=ptav.id,
                product_tmpl_id=excl.product_tmpl_id,
                value_ids=[v.id for v in excl.value_ids],
            )
            for excl in ptav.exclude_for
        ],
    )


def list_attribute_lines(
    db: Session, company_id: UUID, template_id: UUID
) -> list[AttributeLineResponse]:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    lines = sorted(t.attribute_lines, key=lambda line: (line.sequence, str(line.id)))
    return [
        AttributeLineResponse(
            id=line.id,
            attribute_id=line.attribute_id,
            attribute_name=line.attribute.name if line.attribute else "",
            display_type=line.attribute.display_type,
            create_variant=line.attribute.create_variant,
            sequence=line.sequence,
            active=line.active,
            value_ids=[v.id for v in line.values],
            ptavs=[
                _build_ptav_response(p)
                for p in sorted(
                    line.product_template_value_ids,
                    key=lambda p: (
                        p.product_attribute_value.sequence
                        if p.product_attribute_value
                        else 0,
                        str(p.id),
                    ),
                )
            ],
        )
        for line in lines
    ]


def update_ptav(
    db: Session, company_id: UUID, template_id: UUID, ptav_id: UUID, data: PTAVUpdate
) -> PTAVResponse:
    """§8.3 — price_extra is a direct write. ``ptav_active`` is ENGINE-OWNED
    (§4.7 sync re-activates any PTAV whose value sits on the line), so a
    toggle is implemented faithfully as removing/re-adding the raw value on
    the line and regenerating — the engine then archives/unlinks or
    reactivates the PTAV and its variants."""
    ptav = (
        db.query(ProductTemplateAttributeValue)
        .filter_by(id=ptav_id, company_id=company_id, product_tmpl_id=template_id)
        .first()
    )
    if not ptav:
        _not_found("Attribute value")
    payload = data.model_dump(exclude_unset=True)

    if "price_extra" in payload and payload["price_extra"] is not None:
        ptav.price_extra = payload["price_extra"]

    wanted_active = payload.get("ptav_active")
    if wanted_active is not None and wanted_active != ptav.ptav_active:
        line = ptav.attribute_line
        if line is None:
            _not_found("Attribute line")
        pav_id = ptav.product_attribute_value_id
        if not wanted_active:
            remaining = [v for v in line.values if v.id != pav_id]
            if line.active and not remaining:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="An active attribute line must keep at least one value.",
                )
            line.values = remaining
        else:
            pav = db.get(ProductAttributeValue, pav_id)
            line.values = list(line.values) + [pav]
        db.flush()
        t = db.get(ProductTemplate, template_id)
        variant_engine.regenerate_variants(db, t)

    safe_commit(db)
    # The engine may have UNLINKED the PTAV (unreferenced value removal).
    survivor = db.get(ProductTemplateAttributeValue, ptav_id)
    if survivor is None:
        return PTAVResponse(
            id=ptav_id,
            product_attribute_value_id=ptav.product_attribute_value_id,
            name="",
            price_extra=Decimal("0"),
            ptav_active=False,
            exclusions=[],
        )
    db.refresh(survivor)
    return _build_ptav_response(survivor)


# ── Configurator support (D-6, PROD-207a) ─────────────────────────────────────


def list_possible_combinations(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    *,
    offset: int = 0,
    limit: int = 100,
) -> PossibleCombinationsResponse:
    """A page of the §5.2 pruning iterator — the generator is consumed only
    as far as the requested page needs (early pruning keeps this cheap even
    on huge attribute matrices)."""
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    generator = combinations.iter_possible_combinations(db, t)
    page = list(islice(generator, offset, offset + limit + 1))
    has_more = len(page) > limit
    return PossibleCombinationsResponse(
        combinations=[[p.id for p in combo] for combo in page[:limit]],
        offset=offset,
        limit=limit,
        has_more=has_more,
    )


def closest_combination(
    db: Session, company_id: UUID, template_id: UUID, data: ClosestCombinationRequest
) -> ClosestCombinationResponse:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    ptavs = (
        db.query(ProductTemplateAttributeValue)
        .filter(
            ProductTemplateAttributeValue.id.in_(data.ptav_ids),
            ProductTemplateAttributeValue.product_tmpl_id == template_id,
        )
        .all()
    )
    # Preserve the caller's order — closest drops the LAST value first.
    by_id = {p.id: p for p in ptavs}
    wanted = [by_id[i] for i in data.ptav_ids if i in by_id]
    result = combinations.get_closest_combination(db, t, wanted)
    return ClosestCombinationResponse(combination=[p.id for p in result])


# ── Product Variant ───────────────────────────────────────────────────────────


def list_variants_for_template(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    *,
    include_archived: bool = False,
    can_read_cost: bool = True,
) -> list[ProductVariantResponse]:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    template_block = _build_template_response(db, t, can_read_cost=can_read_cost)
    variants = [v for v in t.variants if include_archived or v.active]
    # §4.3 ordering: default_code, name, id (name is template-side here).
    variants.sort(key=lambda v: (v.default_code or "", str(v.id)))
    return [
        _build_variant_response(
            t, v, can_read_cost=can_read_cost, template_block=template_block
        )
        for v in variants
    ]


def get_product_variant(
    db: Session,
    company_id: UUID,
    variant_id: UUID,
    *,
    can_read_cost: bool = True,
    partner_id: UUID | None = None,
) -> ProductVariantResponse:
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    template_block = _build_template_response(
        db, v.template, can_read_cost=can_read_cost
    )
    response = _build_variant_response(
        v.template, v, can_read_cost=can_read_cost, template_block=template_block
    )
    response.pricelist_item_count = _pricelist_item_count_for_variant(db, company_id, v)
    return _apply_seller_alias_to_variant(
        db, company_id, v.template, v, response, partner_id
    )


def _sync_template_active_from_variants(db: Session, template: ProductTemplate) -> None:
    """§5.6 variant.toggle_active sync (product.py:713-724): archive the
    template when no active variant remains (which cascades — archiving a
    template archives ALL its variants); unarchive it when a variant becomes
    active again. Siblings are never unarchived."""
    active_variants = [v for v in template.variants if v.active]
    if template.active and not active_variants:
        template.active = False
        for variant in template.variants:
            variant.active = False
    elif not template.active and active_variants:
        template.active = True


def update_product_variant(
    db: Session,
    company_id: UUID,
    variant_id: UUID,
    data: ProductVariantUpdate,
    *,
    can_update_cost: bool = True,
    can_read_cost: bool = True,
) -> ProductVariantResponse:
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    payload = data.model_dump(exclude_unset=True)
    if "standard_price" in payload and not can_update_cost:
        # D-13: cost writes require update_cost.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You'll need 'update_cost' access rights to change the cost.",
        )
    # §4.3 lst_price inverse (product.py:271-296): subtract price_extra and
    # write list_price back through the TEMPLATE.
    lst_price = payload.pop("lst_price", None)
    if lst_price is not None:
        v.template.list_price = Decimal(lst_price) - _variant_price_extra(v)
    for k, val in payload.items():
        setattr(v, k, val)
    if "active" in payload:
        _sync_template_active_from_variants(db, v.template)
    safe_commit(db)
    db.refresh(v)
    template_block = _build_template_response(
        db, v.template, can_read_cost=can_read_cost
    )
    return _build_variant_response(
        v.template, v, can_read_cost=can_read_cost, template_block=template_block
    )


def delete_product_variant(db: Session, company_id: UUID, variant_id: UUID) -> None:
    """D-5 delete-or-archive; §4.3 (product.py:353-374): deleting the LAST
    variant of a NON-dynamic template deletes the template itself; dynamic
    templates survive with 0 variants."""
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    template = v.template
    # product.py:355-360 — the deleted variant's images move to the template
    # when the template has none (D-11 owner re-point; no-op without images).
    variant_images = (
        db.query(ProductImage)
        .filter_by(company_id=company_id, owner_type="variant", owner_id=v.id)
        .all()
    )
    if variant_images:
        template_has_images = (
            db.query(ProductImage.id)
            .filter_by(
                company_id=company_id, owner_type="template", owner_id=template.id
            )
            .first()
            is not None
        )
        if not template_has_images:
            for image in variant_images:
                image.owner_type = "template"
                image.owner_id = template.id
    deleted, _archived = variant_engine.delete_or_archive_variants(db, [v])
    if deleted:
        remaining = (
            db.query(ProductVariant).filter_by(product_tmpl_id=template.id).count()
        )
        if remaining == 0 and not combinations.has_dynamic_attributes(template):
            db.delete(template)
    safe_commit(db)


def copy_product_variant(
    db: Session, company_id: UUID, variant_id: UUID, *, can_read_cost: bool = True
) -> ProductVariantResponse:
    """Copying a variant is disabled — it copies the whole TEMPLATE and
    returns the copy's first variant (product.py:419-432)."""
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    copy_response = copy_product_template(
        db, company_id, v.product_tmpl_id, can_read_cost=can_read_cost
    )
    copy = db.get(ProductTemplate, copy_response.id)
    variants = sorted(
        (x for x in copy.variants if x.active),
        key=lambda x: (x.default_code or "", str(x.id)),
    )
    if not variants:
        _not_found("Variant")
    template_block = _build_template_response(db, copy, can_read_cost=can_read_cost)
    return _build_variant_response(
        copy, variants[0], can_read_cost=can_read_cost, template_block=template_block
    )


def create_variant_for_template(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    data: VariantOnDemandCreate,
    *,
    can_read_cost: bool = True,
) -> ProductVariantResponse:
    """§5.1 on-demand creation endpoint — returns the existing variant for
    the combination, or creates one only when the template is dynamic AND
    the combination is possible."""
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    variant = variant_engine.create_variant_on_demand(db, t, data.ptav_ids)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This combination does not exist and can only be created on "
                "demand for templates with dynamic attributes when the "
                "combination is possible."
            ),
        )
    safe_commit(db)
    db.refresh(variant)
    template_block = _build_template_response(db, t, can_read_cost=can_read_cost)
    return _build_variant_response(
        t, variant, can_read_cost=can_read_cost, template_block=template_block
    )


# ── Product Packaging (§4.10, PROD-210a) ──────────────────────────────────────


def _build_packaging_response(pkg: ProductPackaging) -> ProductPackagingResponse:
    product_uom_id = None
    if pkg.product is not None and pkg.product.template is not None:
        product_uom_id = pkg.product.template.uom_id
    return ProductPackagingResponse(
        id=pkg.id,
        name=pkg.name,
        sequence=pkg.sequence,
        product_id=pkg.product_id,
        qty=pkg.qty,
        barcode=pkg.barcode,
        product_uom_id=product_uom_id,
    )


def _packaging_or_404(db: Session, company_id: UUID, packaging_id: UUID):
    pkg = (
        db.query(ProductPackaging)
        .filter_by(id=packaging_id, company_id=company_id)
        .first()
    )
    if not pkg:
        _not_found("Packaging")
    return pkg


def _validate_packaging_product(
    db: Session, company_id: UUID, product_id: UUID | None
) -> None:
    if product_id is None:
        return
    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        _not_found("Variant")


def list_packagings(
    db: Session,
    company_id: UUID,
    *,
    product_id: UUID | None = None,
    include_archived: bool = False,
) -> list[ProductPackagingResponse]:
    # include_archived accepted per D-6c list convention — documented no-op
    # (§4.10 has no active column, like attributes).
    del include_archived
    query = db.query(ProductPackaging).filter_by(company_id=company_id)
    if product_id is not None:
        query = query.filter_by(product_id=product_id)
    rows = query.order_by(ProductPackaging.sequence, ProductPackaging.created_at).all()
    return [_build_packaging_response(p) for p in rows]


def get_packaging(
    db: Session, company_id: UUID, packaging_id: UUID
) -> ProductPackagingResponse:
    return _build_packaging_response(_packaging_or_404(db, company_id, packaging_id))


def create_packaging(
    db: Session, company_id: UUID, data: ProductPackagingCreate
) -> ProductPackagingResponse:
    _validate_packaging_product(db, company_id, data.product_id)
    pkg = ProductPackaging(
        company_id=company_id,
        name=data.name,
        product_id=data.product_id,
        qty=data.qty,
        barcode=data.barcode,
        sequence=data.sequence,
    )
    db.add(pkg)
    safe_commit(db)
    db.refresh(pkg)
    return _build_packaging_response(pkg)


def update_packaging(
    db: Session, company_id: UUID, packaging_id: UUID, data: ProductPackagingUpdate
) -> ProductPackagingResponse:
    pkg = _packaging_or_404(db, company_id, packaging_id)
    payload = data.model_dump(exclude_unset=True)
    if "product_id" in payload:
        _validate_packaging_product(db, company_id, payload["product_id"])
    for k, v in payload.items():
        setattr(pkg, k, v)
    safe_commit(db)
    db.refresh(pkg)
    return _build_packaging_response(pkg)


def delete_packaging(db: Session, company_id: UUID, packaging_id: UUID) -> None:
    pkg = _packaging_or_404(db, company_id, packaging_id)
    db.delete(pkg)
    safe_commit(db)


# ── Product Supplierinfo (§4.11) + _select_seller (§5.4, PROD-211) ────────────


def _supplier_sort_key(s: ProductSupplier):
    """Odoo model order: `sequence, min_qty DESC, price, id`."""
    return (
        s.sequence,
        -(s.min_qty or Decimal("0")),
        s.price or Decimal("0"),
        s.created_at.isoformat() if s.created_at else "",
        str(s.id),
    )


def _build_supplier_response(s: ProductSupplier) -> ProductSupplierResponse:
    return ProductSupplierResponse(
        id=s.id,
        partner_id=s.partner_id,
        product_tmpl_id=s.product_tmpl_id,
        product_id=s.product_id,
        product_name=s.product_name,
        product_code=s.product_code,
        sequence=s.sequence,
        min_qty=s.min_qty,
        price=s.price,
        currency=s.currency,
        date_start=s.date_start,
        date_end=s.date_end,
        delay=s.delay,
        # Related readonly: the template's uom_po_id (§4.11).
        product_uom=s.template.uom_po_id if s.template is not None else None,
        updated_at=s.updated_at,
    )


def _supplier_or_404(db: Session, company_id: UUID, supplier_id: UUID):
    s = (
        db.query(ProductSupplier)
        .filter_by(id=supplier_id, company_id=company_id)
        .first()
    )
    if not s:
        _not_found("Supplier")
    return s


def _validate_supplier_links(
    db: Session, company_id: UUID, product_tmpl_id, product_id
) -> None:
    """product.py:796-800 — if both set, the variant must belong to the
    template (422)."""
    if product_id is None:
        return
    variant = (
        db.query(ProductVariant).filter_by(id=product_id, company_id=company_id).first()
    )
    if variant is None:
        _not_found("Variant")
    if product_tmpl_id is not None and variant.product_tmpl_id != product_tmpl_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The product variant must be a variant of the product template.",
        )


def list_suppliers(
    db: Session,
    company_id: UUID,
    *,
    product_tmpl_id: UUID | None = None,
    product_id: UUID | None = None,
    partner_id: UUID | None = None,
    include_archived: bool = False,
) -> list[ProductSupplierResponse]:
    query = db.query(ProductSupplier).filter_by(company_id=company_id)
    if product_tmpl_id is not None:
        query = query.filter_by(product_tmpl_id=product_tmpl_id)
    if product_id is not None:
        query = query.filter_by(product_id=product_id)
    if partner_id is not None:
        query = query.filter_by(partner_id=partner_id)
    rows = query.all()
    if not include_archived:
        # §8.9 archived-by-date: expired windows are hidden by default.
        today = dt_date.today()
        rows = [r for r in rows if r.date_end is None or r.date_end >= today]
    rows.sort(key=_supplier_sort_key)
    return [_build_supplier_response(r) for r in rows]


def get_supplier(
    db: Session, company_id: UUID, supplier_id: UUID
) -> ProductSupplierResponse:
    return _build_supplier_response(_supplier_or_404(db, company_id, supplier_id))


def _validate_supplier_partner(db: Session, company_id: UUID, partner_id) -> None:
    """The vendor must be one of this company's partners, marked as a vendor:
    Purchase refuses an RFQ to anyone else, so a price for them is a price
    nobody could ever order at."""
    from api.v1.partners.models import Partner

    partner = db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
    if partner is None:
        _not_found("Vendor")
    if not partner.is_vendor:
        raise field_error(
            "partner_id", f"{partner.name} is not marked as a vendor in Contacts."
        )


def _validate_supplier_template(db: Session, company_id: UUID, tmpl_id) -> None:
    """A price may only be attached to this company's own product."""
    if tmpl_id is None:
        return
    found = (
        db.query(ProductTemplate.id)
        .filter_by(id=tmpl_id, company_id=company_id)
        .first()
    )
    if found is None:
        _not_found("Product")


# How a vendor price's fields read on the product's Audit Trail.
_SUPPLIER_LABELS = {
    "partner_id": "Vendor",
    "price": "Price",
    "min_qty": "Minimum quantity",
    "product_code": "Their code",
    "product_name": "Their name",
    "date_start": "Start date",
    "date_end": "End date",
    "delay": "Lead time (days)",
    "currency": "Currency",
    "sequence": "Sequence",
}


def _supplier_value(db: Session, field: str, value) -> str | None:
    """A field's value as people read it: the vendor's name, 14.5 not
    14.500000, dates as ISO (the screens format them)."""
    if value is None or value == "":
        return None
    if field == "partner_id":
        from api.v1.partners.models import Partner

        partner = db.get(Partner, value)
        return partner.name if partner is not None else str(value)
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    return str(value)


def _supplier_summary(db: Session, s: ProductSupplier) -> str:
    """ "DRY Medline Industries · 14.5 USD · from 10 · their code MED-486802"."""
    parts = [
        _supplier_value(db, "partner_id", s.partner_id),
        f"{_supplier_value(db, 'price', Decimal(str(s.price or 0)))} {s.currency}",
    ]
    if s.min_qty and Decimal(str(s.min_qty)) > 0:
        parts.append(f"from {_supplier_value(db, 'min_qty', Decimal(str(s.min_qty)))}")
    if s.product_code:
        parts.append(f"their code {s.product_code}")
    return " · ".join(p for p in parts if p)


def _log_supplier(
    db: Session,
    company_id: UUID,
    s: ProductSupplier,
    actor_id: UUID | None,
    changes: list[dict],
) -> None:
    """Record a vendor price change on its product's Audit Trail (CB-24), in
    the caller's transaction, so the change and its record land together."""
    from api.v1.chatter import services as chatter_services

    tmpl_id = s.product_tmpl_id
    if tmpl_id is None and s.product_id is not None:
        variant = db.get(ProductVariant, s.product_id)
        tmpl_id = variant.product_tmpl_id if variant is not None else None
    if tmpl_id is None or not changes:
        return
    chatter_services.record_field_tracking(
        db,
        res_model=ProductTemplate.__chatter_model__,
        res_id=tmpl_id,
        company_id=company_id,
        changes=changes,
        actor_id=actor_id,
    )


def add_supplier(
    db: Session,
    company_id: UUID,
    data: ProductSupplierCreate,
    *,
    actor_id: UUID | None = None,
) -> ProductSupplier:
    """Everything adding a vendor price does, short of committing — so a new
    product and its prices can be one transaction (create_product_template)."""
    _validate_supplier_template(db, company_id, data.product_tmpl_id)
    _validate_supplier_links(db, company_id, data.product_tmpl_id, data.product_id)
    _validate_supplier_partner(db, company_id, data.partner_id)
    s = ProductSupplier(
        company_id=company_id,
        partner_id=data.partner_id,
        product_tmpl_id=data.product_tmpl_id,
        product_id=data.product_id,
        product_name=data.product_name,
        product_code=data.product_code,
        sequence=data.sequence,
        min_qty=data.min_qty,
        price=data.price,
        currency=data.currency or "USD",  # tenant currency (D-3, USD-only seed)
        date_start=data.date_start,
        date_end=data.date_end,
        delay=data.delay,
    )
    db.add(s)
    db.flush()
    _log_supplier(
        db,
        company_id,
        s,
        actor_id,
        [
            {
                "field_name": "vendor_price",
                "field_label": "Vendor price added",
                "old_value": None,
                "new_value": _supplier_summary(db, s),
            }
        ],
    )
    return s


def create_supplier(
    db: Session,
    company_id: UUID,
    data: ProductSupplierCreate,
    *,
    actor_id: UUID | None = None,
) -> ProductSupplierResponse:
    s = add_supplier(db, company_id, data, actor_id=actor_id)
    safe_commit(db)
    db.refresh(s)
    return _build_supplier_response(s)


def update_supplier(
    db: Session,
    company_id: UUID,
    supplier_id: UUID,
    data: ProductSupplierUpdate,
    *,
    actor_id: UUID | None = None,
) -> ProductSupplierResponse:
    """Change a vendor price.

    The row is locked for the length of the save, and `expected_updated_at`
    (when the editor loaded it) must still be its last save: two people
    editing the same price cannot overwrite each other — the second is told
    to reload, whichever request reaches the database first."""
    s = (
        db.query(ProductSupplier)
        .filter_by(id=supplier_id, company_id=company_id)
        .with_for_update(of=ProductSupplier)
        .first()
    )
    if s is None:
        _not_found("Supplier")
    payload = data.model_dump(exclude_unset=True)
    expected = payload.pop("expected_updated_at", None)
    if expected is not None and s.updated_at is not None and s.updated_at != expected:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This vendor price was changed by someone else after you opened "
                "it. Reload to see their change, then make yours."
            ),
        )
    tmpl_id = payload.get("product_tmpl_id", s.product_tmpl_id)
    product_id = payload.get("product_id", s.product_id)
    _validate_supplier_template(db, company_id, tmpl_id)
    _validate_supplier_links(db, company_id, tmpl_id, product_id)
    if "partner_id" in payload and payload["partner_id"] != s.partner_id:
        _validate_supplier_partner(db, company_id, payload["partner_id"])
    try:
        check_date_order(
            payload.get("date_start", s.date_start),
            payload.get("date_end", s.date_end),
            start_label="Start date",
            end_label="End date",
            end_field="date_end",
        )
    except FieldValueError as exc:
        db.rollback()
        raise field_error(exc.field, str(exc)) from exc

    vendor = _supplier_value(db, "partner_id", s.partner_id)
    changes = []
    for key, value in payload.items():
        old = getattr(s, key)
        if old == value:
            continue
        if key in _SUPPLIER_LABELS:
            changes.append(
                {
                    "field_name": f"vendor_price.{key}",
                    "field_label": (
                        f"Vendor price · {vendor} · {_SUPPLIER_LABELS[key]}"
                    )[:255],
                    "old_value": _supplier_value(db, key, old),
                    "new_value": _supplier_value(db, key, value),
                }
            )
        setattr(s, key, value)
    db.flush()
    _log_supplier(db, company_id, s, actor_id, changes)
    safe_commit(db)
    db.refresh(s)
    return _build_supplier_response(s)


def delete_supplier(
    db: Session,
    company_id: UUID,
    supplier_id: UUID,
    *,
    actor_id: UUID | None = None,
) -> None:
    s = _supplier_or_404(db, company_id, supplier_id)
    _log_supplier(
        db,
        company_id,
        s,
        actor_id,
        [
            {
                "field_name": "vendor_price",
                "field_label": "Vendor price removed",
                "old_value": _supplier_summary(db, s),
                "new_value": None,
            }
        ],
    )
    db.delete(s)
    safe_commit(db)


def select_seller(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    *,
    variant_id: UUID | None = None,
    partner_id: UUID | None = None,
    quantity: Decimal | None = None,
    date=None,
    uom_id: UUID | None = None,
) -> ProductSupplier | None:
    """§5.4 `_select_seller` (product.py:609-639), company filter collapsed
    (D-2): order `(sequence, -min_qty, price, id)`; vendor must be active;
    date-window/partner-or-parent filters; min_qty compared AFTER converting
    the quantity into the seller's UoM (the template's uom_po); accumulate
    only sellers of the SAME vendor as the first match; single cheapest."""
    template = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if template is None:
        _not_found("Product")
    if date is None:
        date = dt_date.today()

    sellers = [
        s
        for s in db.query(ProductSupplier)
        .filter_by(company_id=company_id, product_tmpl_id=template_id)
        .all()
        if s.partner is not None and s.partner.is_active
    ]
    sellers.sort(key=_supplier_sort_key)

    allowed_partner_ids: set | None = None
    if partner_id is not None:
        from api.v1.partners.models import Partner

        partner = (
            db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
        )
        if partner is None:
            _not_found("Partner")
        allowed_partner_ids = {partner.id}
        if partner.parent_id:
            allowed_partner_ids.add(partner.parent_id)

    seller_uom = template.uom_po
    requested_uom = db.get(UoM, uom_id) if uom_id is not None else None

    first_vendor_id = None
    matched: list[ProductSupplier] = []
    for seller in sellers:
        quantity_uom_seller = quantity
        if (
            quantity
            and requested_uom is not None
            and requested_uom.id != template.uom_po_id
        ):
            quantity_uom_seller = convert_quantity(quantity, requested_uom, seller_uom)
        if seller.date_start and seller.date_start > date:
            continue
        if seller.date_end and seller.date_end < date:
            continue
        if (
            allowed_partner_ids is not None
            and seller.partner_id not in allowed_partner_ids
        ):
            continue
        if quantity is not None and Decimal(quantity_uom_seller or 0) < (
            seller.min_qty or Decimal("0")
        ):
            continue
        if seller.product_id and (
            variant_id is None or seller.product_id != variant_id
        ):
            continue
        if first_vendor_id is None or seller.partner_id == first_vendor_id:
            first_vendor_id = seller.partner_id
            matched.append(seller)

    if not matched:
        return None
    return min(matched, key=lambda s: s.price or Decimal("0"))


def _seller_alias(
    db: Session,
    company_id: UUID,
    template_id: UUID,
    variant_id: UUID | None,
    partner_id: UUID,
) -> ProductSupplier | None:
    """Display-name integration (product.py:457-523, D-7): the matching
    supplierinfo for a partner context — variant-specific entries preferred
    over template-level ones; the partner's parent (commercial partner)
    matches too."""
    from api.v1.partners.models import Partner

    partner = db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
    if partner is None:
        return None
    partner_ids = [partner.id]
    if partner.parent_id:
        partner_ids.append(partner.parent_id)
    rows = (
        db.query(ProductSupplier)
        .filter(
            ProductSupplier.company_id == company_id,
            ProductSupplier.product_tmpl_id == template_id,
            ProductSupplier.partner_id.in_(partner_ids),
        )
        .all()
    )
    chosen = [
        r for r in rows if variant_id is not None and r.product_id == variant_id
    ] or [r for r in rows if r.product_id is None]
    if not chosen:
        return None
    chosen.sort(key=_supplier_sort_key)
    return chosen[0]


def _apply_seller_alias_to_variant(
    db: Session,
    company_id: UUID,
    template: ProductTemplate,
    variant: ProductVariant,
    response: ProductVariantResponse,
    partner_id: UUID | None,
) -> ProductVariantResponse:
    if partner_id is None:
        return response
    alias = _seller_alias(db, company_id, template.id, variant.id, partner_id)
    if alias is None:
        return response
    if alias.product_code:
        response.default_code = alias.product_code
    if alias.product_name:
        ptavs = _ordered_variant_ptavs(variant)
        values = ", ".join(p.product_attribute_value.name for p in ptavs)
        response.display_name = (
            f"{alias.product_name} ({values})" if values else alias.product_name
        )
    return response


# ── Typeahead search cascade (D-6a, PROD-212) ─────────────────────────────────


def _search_row(
    template: ProductTemplate, variant: ProductVariant | None
) -> ProductSearchResult:
    if variant is None:
        return ProductSearchResult(
            variant_id=None,
            product_tmpl_id=template.id,
            display_name=template.name,
            default_code=None,
            barcode=None,
            description=template.description,
            description_sale=template.description_sale,
            description_purchase=template.description_purchase,
        )
    display = _variant_display_name(template, variant)
    if variant.default_code:
        display = f"[{variant.default_code}] {display}"
    return ProductSearchResult(
        variant_id=variant.id,
        product_tmpl_id=variant.product_tmpl_id,
        display_name=display,
        default_code=variant.default_code,
        barcode=variant.barcode,
        description=template.description,
        description_sale=template.description_sale,
        description_purchase=template.description_purchase,
    )


def search_products(
    db: Session,
    company_id: UUID,
    *,
    q: str,
    partner_id: UUID | None = None,
    include_archived: bool = False,
    limit: int = 20,
    operator: str = "ilike",
) -> list[ProductSearchResult]:
    """Odoo `product.product._name_search` cascade (product.py:526-570,
    D-6a): exact default_code → exact barcode → code-ilike → name-ilike →
    `[CODE]`-pattern extraction → supplier-code fallback with a partner
    context. Negative operators include no-code records; templates with no
    active variants are UNIONed via a plain-name search so dynamic templates
    stay findable (product_template.py:474-516)."""
    q = (q or "").strip()
    base = (
        db.query(ProductVariant)
        .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
        .filter(ProductVariant.company_id == company_id)
    )
    if not include_archived:
        base = base.filter(
            ProductVariant.active.is_(True), ProductTemplate.active.is_(True)
        )

    positive = operator in ("=", "ilike", "=ilike", "like", "=like")
    pattern = f"%{q}%"
    variants: list[ProductVariant] = []

    if q:
        if positive:
            variants = base.filter(ProductVariant.default_code == q).limit(limit).all()
            if not variants:
                variants = base.filter(ProductVariant.barcode == q).limit(limit).all()
        if not variants and positive:
            # Two separate searches merged in memory (Odoo keeps them split
            # for performance — product.py:539-546).
            variants = (
                base.filter(ProductVariant.default_code.ilike(pattern))
                .limit(limit)
                .all()
            )
            if len(variants) < limit:
                found_ids = [v.id for v in variants]
                more = (
                    base.filter(
                        ProductTemplate.name.ilike(pattern),
                        ~ProductVariant.id.in_(found_ids) if found_ids else sa_true(),
                    )
                    .limit(limit - len(variants))
                    .all()
                )
                variants.extend(more)
            if len(variants) < limit:
                # Any vendor's code for the product finds it too, not only under
                # that vendor and not only when nothing else matched: a receipt
                # or a vendor's catalogue carries their number, not ours.
                found_ids = [v.id for v in variants]
                by_vendor_code = (
                    base.filter(
                        sa_exists().where(
                            ProductSupplier.company_id == company_id,
                            ProductSupplier.product_tmpl_id
                            == ProductVariant.product_tmpl_id,
                            or_(
                                ProductSupplier.product_id.is_(None),
                                ProductSupplier.product_id == ProductVariant.id,
                            ),
                            ProductSupplier.product_code.ilike(
                                contains_pattern(q), escape=LIKE_ESCAPE
                            ),
                        ),
                        ~ProductVariant.id.in_(found_ids) if found_ids else sa_true(),
                    )
                    .limit(limit - len(variants))
                    .all()
                )
                variants.extend(by_vendor_code)
        elif not variants and not positive:
            # Negative operators must include no-code records
            # (product.py:548-554).
            variants = (
                base.filter(
                    or_(
                        (ProductVariant.default_code.isnot(None))
                        & ~ProductVariant.default_code.ilike(pattern)
                        & ~ProductTemplate.name.ilike(pattern),
                        (ProductVariant.default_code.is_(None))
                        & ~ProductTemplate.name.ilike(pattern),
                    )
                )
                .limit(limit)
                .all()
            )
        if not variants and positive:
            match = re.search(r"(\[(.*?)\])", q)
            if match:
                variants = (
                    base.filter(ProductVariant.default_code == match.group(2))
                    .limit(limit)
                    .all()
                )
        if not variants and partner_id is not None:
            # Last hope: supplier codes/names under the partner context
            # (product.py:556-563).
            supplier_tmpl_ids = [
                row[0]
                for row in db.query(ProductSupplier.product_tmpl_id)
                .filter(
                    ProductSupplier.company_id == company_id,
                    ProductSupplier.partner_id == partner_id,
                    or_(
                        ProductSupplier.product_code.ilike(pattern),
                        ProductSupplier.product_name.ilike(pattern),
                    ),
                )
                .distinct()
                .all()
                if row[0] is not None
            ]
            if supplier_tmpl_ids:
                variants = (
                    base.filter(ProductVariant.product_tmpl_id.in_(supplier_tmpl_ids))
                    .limit(limit)
                    .all()
                )
    else:
        variants = base.limit(limit).all()

    results = [_search_row(v.template, v) for v in variants]

    # UNION: templates with no ACTIVE variants, matched by plain name — so
    # dynamic templates stay findable (product_template.py:500-516).
    if q and len(results) < limit:
        active_tmpl_ids = (
            db.query(ProductVariant.product_tmpl_id)
            .filter(
                ProductVariant.company_id == company_id,
                ProductVariant.active.is_(True),
            )
            .distinct()
        )
        tquery = db.query(ProductTemplate).filter(
            ProductTemplate.company_id == company_id,
            ~ProductTemplate.id.in_(active_tmpl_ids),
        )
        if not include_archived:
            tquery = tquery.filter(ProductTemplate.active.is_(True))
        if not positive:
            tquery = tquery.filter(~ProductTemplate.name.ilike(pattern))
        elif operator == "=":
            tquery = tquery.filter(ProductTemplate.name == q)
        else:
            tquery = tquery.filter(ProductTemplate.name.ilike(pattern))
        seen_tmpl_ids = {r.product_tmpl_id for r in results}
        for template in tquery.limit(limit - len(results)).all():
            if template.id not in seen_tmpl_ids:
                results.append(_search_row(template, None))

    # Products with no internal reference show their preferred vendor's code,
    # labelled with the vendor (one query for the whole result list).
    refs = preferred_vendor_codes(
        db, company_id, [r.product_tmpl_id for r in results if not r.default_code]
    )
    for r in results:
        if not r.default_code:
            r.vendor_reference = refs.get(r.product_tmpl_id)
    return results[:limit]


# ── Images ────────────────────────────────────────────────────────────────────# ── Images ────────────────────────────────────────────────────────────────────


def _build_image_response(img: ProductImage) -> ProductImageResponse:
    backend = img.storage_backend

    def url(key):
        return public_url_for(backend, key) if key else None

    return ProductImageResponse(
        id=img.id,
        owner_type=img.owner_type,
        owner_id=img.owner_id,
        url=public_url_for(backend, img.storage_key),
        url_1024=url(img.key_1024),
        url_512=url(img.key_512),
        url_256=url(img.key_256),
        url_128=url(img.key_128),
        mime_type=img.mime_type,
        sequence=img.sequence,
        is_main=img.is_main,
    )


def list_template_images(
    db: Session, company_id: UUID, template_id: UUID
) -> list[ProductImageResponse]:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    rows = (
        db.query(ProductImage)
        .filter_by(company_id=company_id, owner_type="template", owner_id=template_id)
        .order_by(ProductImage.is_main.desc(), ProductImage.sequence)
        .all()
    )
    return [_build_image_response(r) for r in rows]


def upload_template_image(
    db: Session, company_id: UUID, template_id: UUID, upload
) -> ProductImageResponse:
    t = (
        db.query(ProductTemplate)
        .filter_by(id=template_id, company_id=company_id)
        .first()
    )
    if not t:
        _not_found("Product")
    row = store_product_image(
        db,
        company_id=company_id,
        owner_type="template",
        owner_id=template_id,
        upload=upload,
    )
    return _build_image_response(row)


def upload_variant_image(
    db: Session, company_id: UUID, variant_id: UUID, upload
) -> ProductImageResponse:
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    active_count = len([x for x in v.template.variants if x.active])
    # D-11 inverse rule: ≤1 active variant redirects the write to the template.
    owner_type, owner_id = redirect_write_target(
        "variant",
        v.id,
        active_variant_count=active_count,
        template_owner_id=v.product_tmpl_id,
    )
    row = store_product_image(
        db,
        company_id=company_id,
        owner_type=owner_type,
        owner_id=owner_id,
        upload=upload,
    )
    return _build_image_response(row)


def resolve_variant_image(
    db: Session, company_id: UUID, variant_id: UUID
) -> ProductImageResponse | None:
    v = db.query(ProductVariant).filter_by(id=variant_id, company_id=company_id).first()
    if not v:
        _not_found("Variant")
    row = resolve_image_for(
        db,
        company_id=company_id,
        owner_type="variant",
        owner_id=variant_id,
        template_owner_id=v.product_tmpl_id,
    )
    return _build_image_response(row) if row is not None else None


def delete_product_image(db: Session, company_id: UUID, image_id: UUID) -> None:
    img = db.query(ProductImage).filter_by(id=image_id, company_id=company_id).first()
    if not img:
        _not_found("Image")
    db.delete(img)
    safe_commit(db)


# ── Product Settings (§7 singleton + implication graph) ────────────────────────


def get_or_create_settings(db: Session, company_id: UUID) -> ProductSettings:
    row = db.query(ProductSettings).filter_by(company_id=company_id).first()
    if row is None:
        row = ProductSettings(company_id=company_id)
        db.add(row)
        safe_commit(db)
        db.refresh(row)
    return row


def get_settings(db: Session, company_id: UUID) -> ProductSettingsResponse:
    return ProductSettingsResponse.model_validate(
        get_or_create_settings(db, company_id)
    )


def update_settings(
    db: Session, company_id: UUID, data: ProductSettingsUpdate
) -> ProductSettingsResponse:
    """Apply the §7 implication graph on every write.

    Reachable-now rules:
      - explicit `pricelist_mode='advanced'` with pricelists disabled → 422;
      - `¬pricelists_enabled ⇒ mode='basic'` (auto-corrected).
    Deferred (documented TODOs, no live check this sprint):
      - `multi_currency ⇒ pricelists_enabled` (PROD-3xx; needs a 2nd currency);
      - `matrix ⇒ configurator ⇒ variants_enabled` (future flags).
    """
    settings = get_or_create_settings(db, company_id)
    payload = data.model_dump(exclude_unset=True)

    resulting_pricelists = payload.get(
        "pricelists_enabled", settings.pricelists_enabled
    )
    if payload.get("pricelist_mode") == "advanced" and not resulting_pricelists:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Advanced pricelist mode requires pricelists to be enabled.",
        )

    for k, v in payload.items():
        setattr(settings, k, v)

    # ¬pricelists_enabled ⇒ mode=basic
    if not settings.pricelists_enabled:
        settings.pricelist_mode = "basic"

    # Side-effect (§7): disabling discount_per_line rewrites all pricelists with
    # discount_policy='without_discount' → 'with_discount'. Pricelists don't
    # exist until Phase 2 — documented no-op stub.
    # TODO(PROD-3xx): rewrite pricelist discount_policy when pricelists land.

    safe_commit(db)
    db.refresh(settings)
    return ProductSettingsResponse.model_validate(settings)
