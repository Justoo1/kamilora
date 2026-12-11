"""PROD-304a — §5.5 partner→pricelist resolution
(product_pricelist.py:295-341, res_partner.py).

Priority per partner:
1. the partner's explicitly stored ``pricelist_id`` if set AND still active;
2. else the first active pricelist (sequence order) whose
   ``pricelist_countries`` contain the partner's country (D-15 per-country
   match — Kamilora partners carry a free-text country, matched as an ISO
   alpha-2 code when it looks like one);
3. else the fallback chain: first active pricelist with NO countries, else
   the tenant default ("Public Pricelist"), else the first active pricelist
   of any kind.

Lookups work for INACTIVE partners (the queries never filter partners) and
never cross tenants.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Pricelist, pricelist_countries
from .seed import _PUBLIC_PRICELIST


def _partner_country_code(partner) -> str | None:
    """D-15: partners carry a free-text country; treat it as ISO 3166-1
    alpha-2 when it looks like one (documented deviation — no country
    entity exists on the platform)."""
    country = (partner.country or "").strip().upper()
    return country if len(country) == 2 else None


def _first_active(query):
    return query.order_by(Pricelist.sequence, Pricelist.created_at).first()


def resolve_partner_pricelist(db: Session, partner) -> Pricelist | None:
    company_id = partner.company_id

    # 1 — stored pricelist, only while it is still active (§5.5).
    if partner.pricelist_id:
        stored = (
            db.query(Pricelist)
            .filter_by(id=partner.pricelist_id, company_id=company_id, active=True)
            .first()
        )
        if stored is not None:
            return stored

    active = db.query(Pricelist).filter_by(company_id=company_id, active=True)

    # 2 — per-country match, lowest sequence wins.
    code = _partner_country_code(partner)
    if code:
        by_country = _first_active(
            active.join(
                pricelist_countries,
                pricelist_countries.c.pricelist_id == Pricelist.id,
            ).filter(pricelist_countries.c.country_code == code)
        )
        if by_country is not None:
            return by_country

    # 3 — fallback chain.
    countryless_ids = select(pricelist_countries.c.pricelist_id)
    no_countries = _first_active(active.filter(~Pricelist.id.in_(countryless_ids)))
    if no_countries is not None:
        return no_countries

    tenant_default = _first_active(active.filter(Pricelist.name == _PUBLIC_PRICELIST))
    if tenant_default is not None:
        return tenant_default

    return _first_active(active)
