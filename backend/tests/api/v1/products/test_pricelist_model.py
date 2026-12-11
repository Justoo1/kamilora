"""PROD-301: `pricelists` / `pricelist_items` model invariants (§4.12, §4.13).

The item `_order` (applied_on ASC = most specific first, min_quantity DESC,
categ DESC, id DESC) IS the §5.3 algorithm; the not-self-base and
min≤max-margin constraints are Odoo's SQL constraints
(product_pricelist.py:454-464 — margin check is UNCONDITIONAL: min=10 with
max at its 0 default is rejected). Also pins the per-tenant "Public
Pricelist" seed owned by PROD-301a.
"""

import datetime
import uuid
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.products.models import (
    Pricelist,
    PricelistItem,
    pricelist_countries,
)


def _pricelist(db, company_id, **kw):
    row = Pricelist(
        company_id=company_id, name=kw.pop("name", f"PL {uuid.uuid4().hex[:6]}"), **kw
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_company_id_not_null(db, fresh_company):
    row = Pricelist(name="No tenant")
    db.add(row)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_pricelist_defaults(db, fresh_company):
    row = _pricelist(db, fresh_company.id)
    assert row.active is True
    assert row.currency == "USD"
    assert row.sequence == 16
    assert row.discount_policy.value == "with_discount"


def test_item_order_is_applied_on_minqty_categ_id(db, fresh_company):
    # applied_on sorts ASC with variant(0) < product(1) < category(2) <
    # global(3); within a level min_quantity DESC (§5.3 step 2).
    pl = _pricelist(db, fresh_company.id)
    rows = [
        PricelistItem(
            company_id=fresh_company.id, pricelist_id=pl.id, applied_on="3_global"
        ),
        PricelistItem(
            company_id=fresh_company.id,
            pricelist_id=pl.id,
            applied_on="3_global",
            min_quantity=Decimal("10"),
        ),
        PricelistItem(
            company_id=fresh_company.id,
            pricelist_id=pl.id,
            applied_on="0_product_variant",
        ),
        PricelistItem(
            company_id=fresh_company.id, pricelist_id=pl.id, applied_on="1_product"
        ),
        PricelistItem(
            company_id=fresh_company.id,
            pricelist_id=pl.id,
            applied_on="2_product_category",
        ),
    ]
    db.add_all(rows)
    db.commit()

    ordered = (
        db.query(PricelistItem)
        .filter_by(pricelist_id=pl.id)
        .order_by(
            PricelistItem.applied_on,
            PricelistItem.min_quantity.desc(),
            PricelistItem.created_at.desc(),
        )
        .all()
    )
    assert [i.applied_on.value for i in ordered] == [
        "0_product_variant",
        "1_product",
        "2_product_category",
        "3_global",
        "3_global",
    ]
    # Within 3_global the higher quantity break comes first.
    assert ordered[3].min_quantity == Decimal("10")


def test_not_self_base_pricelist_constraint(db, fresh_company):
    pl = _pricelist(db, fresh_company.id)
    db.add(
        PricelistItem(
            company_id=fresh_company.id,
            pricelist_id=pl.id,
            base="pricelist",
            base_pricelist_id=pl.id,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_min_le_max_margin_constraint(db, fresh_company):
    # UNCONDITIONAL (product_pricelist.py:460-464): min=10 with max at its 0
    # default is rejected.
    pl = _pricelist(db, fresh_company.id)
    db.add(
        PricelistItem(
            company_id=fresh_company.id,
            pricelist_id=pl.id,
            price_min_margin=Decimal("10"),
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_datetime_windows_are_timezone_aware(db, fresh_company):
    pl = _pricelist(db, fresh_company.id)
    start = datetime.datetime(2026, 7, 1, 9, 30, tzinfo=datetime.UTC)
    end = datetime.datetime(2026, 7, 31, 18, 0, tzinfo=datetime.UTC)
    item = PricelistItem(
        company_id=fresh_company.id,
        pricelist_id=pl.id,
        date_start=start,
        date_end=end,
    )
    db.add(item)
    db.commit()
    db.expire_all()

    got = db.get(PricelistItem, item.id)
    assert got.date_start.tzinfo is not None  # timezone-aware round trip
    assert got.date_start == start
    assert got.date_end == end


def test_pricelist_countries_join_table(db, fresh_company):
    pl = _pricelist(db, fresh_company.id)
    db.execute(
        pricelist_countries.insert(),
        [
            {
                "pricelist_id": pl.id,
                "country_code": "US",
                "company_id": fresh_company.id,
            },
            {
                "pricelist_id": pl.id,
                "country_code": "GH",
                "company_id": fresh_company.id,
            },
        ],
    )
    db.commit()
    rows = db.execute(
        pricelist_countries.select().where(pricelist_countries.c.pricelist_id == pl.id)
    ).fetchall()
    assert {r.country_code for r in rows} == {"US", "GH"}


def test_public_pricelist_seeded_per_tenant(db, fresh_company):
    # PROD-301a owns the per-tenant "Public Pricelist" seed (§4.12) — one
    # active row in the tenant currency, idempotent on re-run.
    from api.v1.products.seed import seed_products_defaults

    seed_products_defaults(db)
    seed_products_defaults(db)  # idempotent

    rows = (
        db.query(Pricelist)
        .filter_by(company_id=fresh_company.id, name="Public Pricelist")
        .all()
    )
    assert len(rows) == 1
    assert rows[0].active is True
    assert rows[0].currency == "USD"
