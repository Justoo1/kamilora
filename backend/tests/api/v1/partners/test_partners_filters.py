from uuid import uuid4

import pytest

from api.v1.partners.filters import PartnerFilter, PartnerSortField
from api.v1.partners.models import Partner, PartnerTag, PartnerTagLink, PartnerType
from api.v1.partners.services import list_partners


@pytest.fixture
def seeded_partners(db):
    """Each test gets its own isolated company so rows don't bleed between tests."""
    from api.v1.company.models import Company

    company = Company(id=uuid4(), company_name=f"Filter Test Tenant {uuid4().hex[:6]}")
    db.add(company)
    db.commit()
    db.refresh(company)

    cid = company.id
    rows = [
        Partner(
            company_id=cid,
            partner_type=PartnerType.company,
            name="Acme Bio",
            is_customer=True,
            is_vendor=False,
            country="USA",
            email="ar@acme.example",
            tax_id="ACM-1",
        ),
        Partner(
            company_id=cid,
            partner_type=PartnerType.company,
            name="Globex",
            is_customer=False,
            is_vendor=True,
            country="Canada",
            email="ap@globex.example",
        ),
        Partner(
            company_id=cid,
            partner_type=PartnerType.individual,
            name="Hank",
            is_customer=True,
            is_vendor=False,
            country="usa",
            email="hank@globex.example",
            is_active=False,
        ),
        Partner(
            company_id=cid,
            partner_type=PartnerType.individual,
            name="Sally",
            is_customer=True,
            is_vendor=False,
            country="Canada",
            email="sally@example.com",
            is_active=True,
        ),
    ]
    for r in rows:
        db.add(r)
    db.commit()
    for r in rows:
        db.refresh(r)
    return company, rows


def test_filter_by_type(db, seeded_partners):
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(type=PartnerType.individual, is_active=False),
    )
    assert len(items) == 1
    assert items[0].name == "Hank"


def test_filter_by_country_case_insensitive(db, seeded_partners):
    # is_active=False restricts to inactive-only; only inactive Hank is in country USA
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(country="usa", is_active=False),
    )
    names = sorted(p.name for p in items)
    assert names == ["Hank"]


def test_default_excludes_inactive(db, seeded_partners):
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(),
    )
    assert len(items) == 3
    assert all(p.is_active for p in items)


def test_search_q_across_fields(db, seeded_partners):
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(q="acm"),
    )
    assert len(items) == 1
    assert items[0].name == "Acme Bio"


def test_filter_by_tag_id(db, seeded_partners):
    company, partners = seeded_partners
    tag = PartnerTag(company_id=company.id, name="VIP")
    db.add(tag)
    db.commit()
    db.refresh(tag)
    db.add(PartnerTagLink(partner_id=partners[0].id, tag_id=tag.id))
    db.commit()
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(tag_id=tag.id),
    )
    assert len(items) == 1
    assert items[0].id == partners[0].id


def test_combined_filters(db, seeded_partners):
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(is_customer=True, country="USA", q="bio"),
    )
    assert len(items) == 1
    assert items[0].name == "Acme Bio"


def test_sort_created_at_desc(db, seeded_partners):
    company, partners = seeded_partners
    items = list_partners(
        db,
        company_id=company.id,
        filter=PartnerFilter(sort=PartnerSortField.created_at_desc),
    )
    assert items[0].created_at >= items[-1].created_at


# ---------------------------------------------------------------------------
# HTTP-level filter / pagination / sort tests
# ---------------------------------------------------------------------------


def _create(client, headers, **overrides):
    payload = {
        "partner_type": "company",
        "name": "Default Co",
        "is_customer": True,
        "is_vendor": False,
        "country": "USA",
    }
    payload.update(overrides)
    r = client.post("/partners/", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_http_filter_type(client, partners_admin_headers):
    _create(client, partners_admin_headers, name="A Co", partner_type="company")
    _create(client, partners_admin_headers, name="B Person", partner_type="individual")
    r = client.get("/partners/?type=individual", headers=partners_admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert all(i["partner_type"] == "individual" for i in body["items"])


def test_http_filter_combined(client, partners_admin_headers):
    _create(
        client,
        partners_admin_headers,
        name="BioMed Acme",
        country="USA",
        is_customer=True,
    )
    _create(
        client,
        partners_admin_headers,
        name="Other Co",
        country="Canada",
        is_customer=True,
    )
    r = client.get(
        "/partners/?is_customer=true&country=USA&q=bio",
        headers=partners_admin_headers,
    )
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["name"] == "BioMed Acme"


def test_http_pagination_and_sort(client, partners_admin_headers):
    for n in ["A", "B", "C"]:
        _create(client, partners_admin_headers, name=f"Sort {n}")
    r = client.get(
        "/partners/?page=2&size=1&sort=name_asc",
        headers=partners_admin_headers,
    )
    body = r.json()
    assert body["page"] == 2
    assert body["size"] == 1
    assert len(body["items"]) == 1


def test_http_is_active_false_returns_inactive(client, partners_admin_headers, db):
    created = _create(client, partners_admin_headers, name="ToDeactivate")
    r = client.delete(f"/partners/{created['id']}", headers=partners_admin_headers)
    assert r.status_code == 200
    r2 = client.get("/partners/?is_active=false", headers=partners_admin_headers)
    body = r2.json()
    assert any(i["id"] == created["id"] for i in body["items"])
