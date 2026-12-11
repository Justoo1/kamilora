"""PROD-305a — the pricelist report (D-20): a JSON endpoint with the same
row structure as Odoo's `_get_report_data`, rendered by a React page (PDF
export deferred).

Defaults: pricelist = first found (lowest sequence), products = all
`sale_ok` templates, quantities = [1]. Multi-variant templates emit a
header row + per-variant sub-rows; each cell is a §5.3 resolution at that
quantity with NO partner. Quantity normalization (positive ints, deduped,
sorted, max 5) is a deliberate D-20/D-21 port-hardening — in Odoo it lives
only in the report JS (`MAX_QTY`).
"""

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from .models import Pricelist, ProductTemplate
from .pricing import compute_price_rule
from .schemas import (
    PricelistReportResponse,
    PricelistReportRow,
    PricelistSummary,
)

MAX_QUANTITIES = 5


def _normalize_quantities(quantities: list[int] | None) -> list[int]:
    if not quantities:
        return [1]
    cleaned = sorted({q for q in quantities if isinstance(q, int) and q > 0})
    if not cleaned:
        return [1]
    if len(cleaned) > MAX_QUANTITIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"At most {MAX_QUANTITIES} quantities are supported.",
        )
    return cleaned


def pricelist_report(
    db: Session,
    company_id: UUID,
    *,
    pricelist_id: UUID | None = None,
    product_ids: list[UUID] | None = None,
    quantities: list[int] | None = None,
) -> PricelistReportResponse:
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

    columns = _normalize_quantities(quantities)

    templates_query = db.query(ProductTemplate).filter(
        ProductTemplate.company_id == company_id,
        ProductTemplate.active.is_(True),
    )
    if product_ids:
        templates_query = templates_query.filter(ProductTemplate.id.in_(product_ids))
    else:
        templates_query = templates_query.filter(ProductTemplate.sale_ok.is_(True))
    templates = templates_query.order_by(ProductTemplate.name).all()

    # One engine call per quantity per batch type (templates, then all
    # multi-variant templates' variants).
    multi_variant_templates = [
        t for t in templates if len([v for v in t.variants if v.active]) > 1
    ]
    variants = [v for t in multi_variant_templates for v in t.variants if v.active]

    template_prices: dict[int, dict] = {}
    variant_prices: dict[int, dict] = {}
    for qty in columns:
        template_prices[qty] = compute_price_rule(
            db,
            company_id=company_id,
            pricelist=pricelist,
            products=templates,
            quantity=Decimal(qty),
        )
        if variants:
            variant_prices[qty] = compute_price_rule(
                db,
                company_id=company_id,
                pricelist=pricelist,
                products=variants,
                quantity=Decimal(qty),
            )

    rows: list[PricelistReportRow] = []
    for template in templates:
        active_variants = [v for v in template.variants if v.active]
        rows.append(
            PricelistReportRow(
                kind="template",
                product_tmpl_id=template.id,
                variant_id=None,
                name=template.name,
                prices=[template_prices[qty][template.id][0] for qty in columns],
            )
        )
        if len(active_variants) > 1:
            for variant in active_variants:
                value_names = ", ".join(
                    ptav.product_attribute_value.name
                    for ptav in variant.product_template_attribute_values
                    if ptav.product_attribute_value is not None
                )
                rows.append(
                    PricelistReportRow(
                        kind="variant",
                        product_tmpl_id=template.id,
                        variant_id=variant.id,
                        name=value_names or variant.default_code or "Variant",
                        prices=[variant_prices[qty][variant.id][0] for qty in columns],
                    )
                )

    return PricelistReportResponse(
        pricelist=PricelistSummary(
            id=pricelist.id, name=pricelist.name, currency=pricelist.currency
        ),
        columns=columns,
        rows=rows,
    )
