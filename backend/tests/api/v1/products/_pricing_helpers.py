"""Shared builders for the PROD-303c/304c pricing test suite (§14 pins).

Single-currency (USD): FX was removed, so these builders no longer seed a
second currency.
"""

import uuid
from decimal import Decimal

from api.v1.products.models import (
    Pricelist,
    PricelistItem,
    ProductTemplate,
    ProductVariant,
    UoM,
    UoMCategory,
)


def make_uom_pair(db, company_id, *, ref_name="Units", big_name="Dozen", factor12=True):
    """(reference, bigger) UoMs in one fresh category. `factor12` gives a
    dozen (1/12); otherwise a tonne-style 1/1000."""
    cat = UoMCategory(company_id=company_id, name=f"UC {uuid.uuid4().hex[:6]}")
    db.add(cat)
    db.flush()
    ref = UoM(company_id=company_id, category_id=cat.id, name=ref_name)
    factor = (Decimal(1) / Decimal(12)) if factor12 else (Decimal(1) / Decimal(1000))
    big = UoM(
        company_id=company_id,
        category_id=cat.id,
        name=big_name,
        uom_type="bigger",
        factor=factor,
    )
    db.add_all([ref, big])
    db.commit()
    return ref, big


def make_template(db, company_id, uom, *, list_price="100", currency="USD", **kw):
    tmpl = ProductTemplate(
        company_id=company_id,
        name=kw.pop("name", f"Tmpl {uuid.uuid4().hex[:6]}"),
        uom_id=uom.id,
        uom_po_id=uom.id,
        list_price=Decimal(list_price),
        currency=currency,
        **kw,
    )
    db.add(tmpl)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=tmpl.id, combination_indices=""
    )
    db.add(variant)
    db.commit()
    db.refresh(tmpl)
    db.refresh(variant)
    return tmpl, variant


def make_pricelist(db, company_id, *, currency="USD", **kw):
    row = Pricelist(
        company_id=company_id,
        name=kw.pop("name", f"PL {uuid.uuid4().hex[:6]}"),
        currency=currency,
        **kw,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def make_item(db, company_id, pricelist, **kw):
    item = PricelistItem(company_id=company_id, pricelist_id=pricelist.id, **kw)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item
