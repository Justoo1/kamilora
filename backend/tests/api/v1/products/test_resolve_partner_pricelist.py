"""PROD-304: §5.5 partner→pricelist resolution pins — the 3-tier priority
(stored-active → per-country → no-country/tenant-default/any), inactive
partners still resolve, tenants never leak.
"""

import uuid

from api.v1.products.partner_pricelist import resolve_partner_pricelist

from ._pricing_helpers import make_pricelist


def _partner(db, company_id, **kw):
    from api.v1.partners.models import Partner

    partner = Partner(company_id=company_id, name=f"P {uuid.uuid4().hex[:6]}", **kw)
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _with_countries(db, company_id, pricelist, codes):
    from api.v1.products.models import pricelist_countries

    db.execute(
        pricelist_countries.insert(),
        [
            {
                "pricelist_id": pricelist.id,
                "country_code": code,
                "company_id": company_id,
            }
            for code in codes
        ],
    )
    db.commit()
    return pricelist


def test_stored_active_pricelist_wins(db, fresh_company):
    stored = make_pricelist(db, fresh_company.id, name="Chosen", sequence=99)
    make_pricelist(db, fresh_company.id, name="Cheaper Sequence", sequence=1)
    partner = _partner(db, fresh_company.id, pricelist_id=stored.id)

    assert resolve_partner_pricelist(db, partner).id == stored.id


def test_stored_inactive_falls_through(db, fresh_company):
    stored = make_pricelist(db, fresh_company.id, name="Archived", active=False)
    fallback = make_pricelist(db, fresh_company.id, name="Fallback", sequence=1)
    partner = _partner(db, fresh_company.id, pricelist_id=stored.id)

    assert resolve_partner_pricelist(db, partner).id == fallback.id


def test_country_group_match(db, fresh_company):
    gh = _with_countries(
        db,
        fresh_company.id,
        make_pricelist(db, fresh_company.id, name="Ghana PL", sequence=5),
        ["GH"],
    )
    _with_countries(
        db,
        fresh_company.id,
        make_pricelist(db, fresh_company.id, name="US PL", sequence=1),
        ["US"],
    )
    partner = _partner(db, fresh_company.id, country="GH")

    assert resolve_partner_pricelist(db, partner).id == gh.id


def test_fallback_to_no_country_then_default_then_any(db, fresh_company):
    partner = _partner(db, fresh_company.id, country="GH")

    # Tier 3c: only a countried pricelist for ANOTHER country exists.
    us_only = _with_countries(
        db,
        fresh_company.id,
        make_pricelist(db, fresh_company.id, name="US PL"),
        ["US"],
    )
    assert resolve_partner_pricelist(db, partner).id == us_only.id

    # Tier 3b: the tenant default beats "any" (it is itself countryless, so
    # tier 3a picks it here — lowest sequence wins).
    public = make_pricelist(
        db, fresh_company.id, name="Public Pricelist", sequence=50, is_seed=True
    )
    assert resolve_partner_pricelist(db, partner).id == public.id

    # Tier 3a: a LOWER-sequence no-country pricelist beats the tenant
    # default (both are countryless; sequence decides).
    countryless = make_pricelist(db, fresh_company.id, name="Anyone", sequence=10)
    assert resolve_partner_pricelist(db, partner).id == countryless.id


def test_resolves_for_inactive_partner(db, fresh_company):
    pricelist = make_pricelist(db, fresh_company.id, name="Live PL")
    partner = _partner(db, fresh_company.id, is_active=False, pricelist_id=pricelist.id)

    assert resolve_partner_pricelist(db, partner).id == pricelist.id


def test_cross_tenant_never_leaks(db, fresh_company, seeded_company):
    foreign = make_pricelist(db, seeded_company.id, name="Foreign", sequence=1)
    partner = _partner(db, fresh_company.id, pricelist_id=foreign.id)

    resolved = resolve_partner_pricelist(db, partner)
    # The stored FOREIGN pricelist is ignored; any resolution stays in-tenant.
    if resolved is not None:
        assert resolved.company_id == fresh_company.id
        assert resolved.id != foreign.id
