"""PROD-204b/c: D-13 cost visibility.

`read_cost`/`update_cost` gate `standard_price` at the service layer: masked
(null) in responses for callers lacking `read_cost`; writes require
`update_cost` (403). Internal pricing/derivation reads always bypass the mask
(the Odoo sudo path). Cross-tenant isolation is the D-2 replacement for Odoo's
per-company cost test.
"""

import uuid

from api.v1.products.models import ProductVariant, UoM, UoMCategory
from api.v1.security_groups.models import SecurityGroup, UserGroup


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


def _costed_template(client, db, company_id, admin_headers):
    uom = _uom(db, company_id)
    resp = client.post(
        "/products",
        json={
            "name": f"P {uuid.uuid4().hex[:6]}",
            "uom_id": str(uom.id),
            "standard_price": "55.5",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_standard_price_masked_without_read_cost(
    client, db, seeded_company, product_admin_headers, cost_blind_headers
):
    """The mask still works, and is still reachable.

    `cost_blind_headers` is a hand-made read-only group now, not a tier — no
    standard role lacks `read_cost` since NAP-217, because every inventory tier
    maps it from `read`. The mechanism is still worth covering: a tenant can
    make exactly this group, and this is what says the column comes back masked
    rather than leaked.
    """
    body = _costed_template(client, db, seeded_company.id, product_admin_headers)

    # An admin holds read_cost → sees the cost.
    assert float(body["standard_price"]) == 55.5

    # The read-only caller → masked to null.
    got = client.get(f"/products/{body['id']}", headers=cost_blind_headers)
    assert got.status_code == 200, got.text
    assert got.json()["standard_price"] is None


def test_no_standard_role_hides_cost_any_more(db):
    """Says out loud what the test above no longer proves.

    Worth recording rather than leaving implicit: with three inventory tiers
    and `read_cost` borrowing from `read`, anyone who can open the warehouse
    can see what stock cost. Inventory Valuation already showed stock value to
    any reader, so the per-unit figure is consistent with it — but it is a
    real widening from the days of a read-only Product User, and somebody
    reading these tests in a year should find it stated.
    """
    from api.v1.products.dependencies import INVENTORY_EQUIVALENT

    assert INVENTORY_EQUIVALENT["read_cost"] == "read"
    tiers = db.query(SecurityGroup).filter_by(app_name="inventory").all()
    assert tiers, "the inventory tiers are missing"
    for tier in tiers:
        assert "read" in tier.permissions.split(",")


def test_update_cost_requires_update_cost(
    client, db, seeded_company, product_admin_headers
):
    """A caller with products update but WITHOUT update_cost gets 403 on a
    cost write (no §6.2 tier has this shape, so build a custom group)."""
    from tests.api.v1.products.conftest import _login, _make_role_user

    group = SecurityGroup(
        app_name="products",
        name=f"Cost-less Editor {uuid.uuid4().hex[:6]}",
        permissions="read,create,update",
    )
    db.add(group)
    db.commit()

    creds = _make_role_user(client, db, seeded_company, groups=[])
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == creds["email"]).first()
    db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id))
    db.commit()
    headers = _login(client, creds)

    body = _costed_template(client, db, seeded_company.id, product_admin_headers)

    ok = client.put(
        f"/products/{body['id']}", json={"name": "Renamed"}, headers=headers
    )
    assert ok.status_code == 200, ok.text

    blocked = client.put(
        f"/products/{body['id']}",
        json={"standard_price": "1.0"},
        headers=headers,
    )
    assert blocked.status_code == 403


def test_internal_derivation_reads_cost(
    client, db, seeded_company, product_admin_headers
):
    # The underlying variant row keeps the true cost regardless of masking —
    # internal pricing/derivation reads it directly (Odoo sudo path).
    body = _costed_template(client, db, seeded_company.id, product_admin_headers)
    variant = (
        db.query(ProductVariant).filter_by(product_tmpl_id=uuid.UUID(body["id"])).one()
    )
    assert float(variant.standard_price) == 55.5


def test_cross_tenant_cost_isolation(client, db, product_admin_headers):
    """D-2 replacement for Odoo's per-company cost test (test_variants.py:
    241-262): another tenant's template/variant is not even visible."""
    from api.v1.company.models import Company
    from api.v1.products.models import ProductTemplate

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    uom = _uom(db, other.id)
    tmpl = ProductTemplate(
        company_id=other.id,
        name="Foreign",
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(tmpl)
    db.flush()
    db.add(
        ProductVariant(
            company_id=other.id,
            product_tmpl_id=tmpl.id,
            standard_price=99,
            combination_indices="",
        )
    )
    db.commit()

    resp = client.get(f"/products/{tmpl.id}", headers=product_admin_headers)
    assert resp.status_code == 404
