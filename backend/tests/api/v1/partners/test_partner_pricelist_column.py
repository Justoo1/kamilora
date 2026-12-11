"""PROD-107 groundwork, upgraded by PROD-304b (§4.14): partners.pricelist_id
now carries a real FK to pricelists (SET NULL) — round trips against an
actual pricelist row and rejects dangling ids.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.partners.models import Partner, PartnerType
from api.v1.products.models import Pricelist


def test_partner_pricelist_id_defaults_null(db, seeded_company):
    p = Partner(
        company_id=seeded_company.id,
        name="Pricelist Col Test A",
        partner_type=PartnerType.company,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    assert p.pricelist_id is None


def test_partner_pricelist_id_roundtrips(db, seeded_company):
    pricelist = Pricelist(company_id=seeded_company.id, name="Col Test PL")
    db.add(pricelist)
    db.flush()
    p = Partner(
        company_id=seeded_company.id,
        name="Pricelist Col Test B",
        partner_type=PartnerType.company,
        pricelist_id=pricelist.id,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    assert p.pricelist_id == pricelist.id


def test_partner_pricelist_fk_rejects_dangling_id(db, seeded_company):
    # PROD-304b: the FK is live — a random id no longer round-trips.
    p = Partner(
        company_id=seeded_company.id,
        name="Pricelist Col Test C",
        partner_type=PartnerType.company,
        pricelist_id=uuid.uuid4(),
    )
    db.add(p)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
