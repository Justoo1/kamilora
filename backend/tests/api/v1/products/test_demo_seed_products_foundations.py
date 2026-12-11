"""PROD-108: product-foundations demo seed is idempotent.

Exercises the same product seeder the demo seed runs plus the raw
product_settings upsert, twice, on a fresh tenant — counts must not change.
"""

from api.v1.products.models import ProductSettings, UoM, UoMCategory
from api.v1.products.seed import seed_products_defaults


def _upsert_settings(db, company_id):
    if db.query(ProductSettings).filter_by(company_id=company_id).first() is None:
        db.add(ProductSettings(company_id=company_id))
        db.commit()


def test_demo_seed_is_idempotent(db, fresh_company):
    cid = fresh_company.id
    for _ in range(2):
        seed_products_defaults(db)
        _upsert_settings(db, cid)

    assert db.query(UoMCategory).filter_by(company_id=cid).count() == 5
    assert db.query(UoM).filter_by(company_id=cid).count() == 22
    assert db.query(ProductSettings).filter_by(company_id=cid).count() == 1
