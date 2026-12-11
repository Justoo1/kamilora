"""PROD-204a: template + variant core models (§4.2, §4.3, D-1).

Model-level pins for the fidelity reshape: the six proxy source columns
(standard_price, volume, weight, default_code, barcode + packaging later) live
on the VARIANT (D-1 — Odoo's `_inherits` becomes an explicit proxy layer);
the template carries the catalog fields. Barcode is unique per tenant; at most
one ACTIVE variant per (product_tmpl_id, combination_indices) (D-4 partial
unique index; archived duplicates allowed). Chatter registers on the template.
CRUD/proxy accessors land in PROD-204b.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.products.models import (
    ProductTemplate,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)


def _uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _tmpl(db, company_id, **kw):
    uom = _uom(db, company_id)
    tmpl = ProductTemplate(
        company_id=company_id,
        name=f"Tmpl {uuid.uuid4().hex[:6]}",
        uom_id=kw.pop("uom_id", uom.id),
        uom_po_id=kw.pop("uom_po_id", uom.id),
        **kw,
    )
    db.add(tmpl)
    db.commit()
    db.refresh(tmpl)
    return tmpl


def test_type_enum_is_consu_service(db, fresh_company):
    # §4.2: extensible enum consu|service — `storable` is a stock-module
    # concept, not base product.
    assert {m.value for m in ProductType} == {"consu", "service"}

    tmpl = _tmpl(db, fresh_company.id)
    assert tmpl.type == ProductType.consu


def test_template_field_defaults(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)

    assert tmpl.sequence == 1
    assert tmpl.list_price == Decimal("1.0")
    assert tmpl.sale_ok is True
    assert tmpl.purchase_ok is True
    assert tmpl.active is True
    assert tmpl.currency == "USD"
    assert tmpl.has_configurable_attributes is False


def test_template_has_no_proxy_columns(db, fresh_company):
    # D-1: standard_price/barcode/volume/weight are NOT template columns.
    for gone in ("standard_price", "barcode", "volume", "weight"):
        assert not hasattr(ProductTemplate, gone), gone


def test_variant_true_fields_round_trip(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    variant = ProductVariant(
        company_id=fresh_company.id,
        product_tmpl_id=tmpl.id,
        default_code="FURN-0001",
        barcode=f"BC{uuid.uuid4().hex[:10]}",
        standard_price=Decimal("12.5"),
        volume=1.5,
        weight=0.25,
        combination_indices="",
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)

    assert variant.default_code == "FURN-0001"
    assert variant.standard_price == Decimal("12.5")
    assert variant.volume == 1.5
    assert variant.weight == 0.25
    assert variant.active is True


def test_variant_barcode_unique_per_tenant(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    barcode = f"BC{uuid.uuid4().hex[:10]}"
    db.add(
        ProductVariant(
            company_id=fresh_company.id,
            product_tmpl_id=tmpl.id,
            barcode=barcode,
            combination_indices="",
        )
    )
    db.commit()

    db.add(
        ProductVariant(
            company_id=fresh_company.id,
            product_tmpl_id=tmpl.id,
            barcode=barcode,
            combination_indices="x",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_active_combination_unique_archived_duplicates_allowed(db, fresh_company):
    tmpl = _tmpl(db, fresh_company.id)
    db.add(
        ProductVariant(
            company_id=fresh_company.id,
            product_tmpl_id=tmpl.id,
            combination_indices="1,2",
            active=True,
        )
    )
    db.commit()

    # An ARCHIVED duplicate of the same combination is allowed (D-4).
    db.add(
        ProductVariant(
            company_id=fresh_company.id,
            product_tmpl_id=tmpl.id,
            combination_indices="1,2",
            active=False,
        )
    )
    db.commit()

    # A second ACTIVE duplicate violates the partial unique index.
    db.add(
        ProductVariant(
            company_id=fresh_company.id,
            product_tmpl_id=tmpl.id,
            combination_indices="1,2",
            active=True,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_chatter_registered_on_template():
    from api.v1.chatter.registry import get_chatter_meta

    meta = get_chatter_meta("product.template")
    assert meta is not None
    assert meta.app_name == "products"
    assert meta.model is ProductTemplate
    assert meta.title_field == "name"
