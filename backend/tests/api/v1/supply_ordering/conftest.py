import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

BASE = "/supply_ordering"


def _make_role_user(client, db, company, *, groups):
    """A real user in real security groups — never `is_admin`, which
    short-circuits every permission check on the server and so proves only
    that the route exists."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"so_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) should be auto-synced"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password, "user_id": user.id}


def _login(client, creds):
    return bearer_for_email(creds["email"])


def _make_company(db, label):
    from api.v1.company.models import Company
    from api.v1.products.seed import seed_products_defaults
    from api.v1.sequences.seed import seed_sequences_for_company

    company = Company(id=uuid.uuid4(), company_name=f"{label} {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    seed_sequences_for_company(db, company.id)
    seed_products_defaults(db)
    db.commit()
    return company


@pytest.fixture
def so_company(db):
    """A tenant of this module's own: the summary tests count rows per state,
    and a shared tenant makes those counts depend on every other suite."""
    return _make_company(db, "Supply Test")


@pytest.fixture
def other_company(db):
    return _make_company(db, "Supply Other")


def _role(client, db, company, *group_names):
    creds = _make_role_user(
        client, db, company, groups=[("supply_ordering", g) for g in group_names]
    )
    return {"headers": _login(client, creds), **creds}


USER = "Supply Ordering User"
APPROVER = "Supply Ordering Approver"
MANAGER = "Supply Ordering Manager"
ANIMAL_ORDERER = "Supply Ordering Animal Orderer"


@pytest.fixture
def admin(client, db, so_company):
    """Every Supply right: Manager and Approver together, as six of Odoo's
    seven approvers held them. Not `is_admin`."""
    return _role(client, db, so_company, MANAGER, APPROVER)


@pytest.fixture
def manager(client, db, so_company):
    return _role(client, db, so_company, MANAGER)


@pytest.fixture
def animal_orderer(client, db, so_company):
    return _role(client, db, so_company, ANIMAL_ORDERER)


@pytest.fixture
def approver(client, db, so_company):
    return _role(client, db, so_company, APPROVER)


@pytest.fixture
def buyer(client, db, so_company):
    """The approver who places the order. Odoo had no buyer group: its
    "Create PO" button was drawn for Approvers, so this is a second Approver,
    named for the job it does in these tests."""
    return _role(client, db, so_company, APPROVER)


@pytest.fixture
def requester(client, db, so_company):
    return _role(client, db, so_company, USER)


@pytest.fixture
def second_requester(client, db, so_company):
    return _role(client, db, so_company, USER)


@pytest.fixture
def other_tenant_admin(client, db, other_company):
    """Every right, in a different company. A 404 from here is provably about
    tenancy and not about a missing permission."""
    return _role(client, db, other_company, MANAGER, APPROVER)


# ── Domain fixtures ──────────────────────────────────────────────────────────


def make_product(db, company_id, *, name, supplier=None, purchase_ok=True, code=None):
    """A purchasable variant, optionally with one supplier price line.

    `supplier` is `(vendor, price, product_code)`; the vendor is a Partner.
    """
    from api.v1.products.models import ProductSupplier, ProductTemplate, ProductVariant
    from api.v1.products.services import _default_category, _default_uom

    uom = _default_uom(db, company_id)
    assert uom is not None, "products seed should provide a default UoM"
    category = _default_category(db, company_id)
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=category.id if category else None,
        purchase_ok=purchase_ok,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, default_code=code
    )
    db.add(variant)
    db.flush()
    if supplier is not None:
        vendor, price, product_code = supplier
        db.add(
            ProductSupplier(
                company_id=company_id,
                partner_id=vendor.id,
                product_tmpl_id=template.id,
                price=Decimal(str(price)),
                product_code=product_code,
                min_qty=Decimal("0"),
                sequence=1,
            )
        )
    db.commit()
    db.refresh(variant)
    return variant


def make_vendor(db, company_id, name):
    from api.v1.partners.models import Partner

    vendor = Partner(company_id=company_id, name=name, is_vendor=True)
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return vendor


@pytest.fixture
def vendor(db, so_company):
    return make_vendor(db, so_company.id, "VWR International")


@pytest.fixture
def other_vendor(db, so_company):
    return make_vendor(db, so_company.id, "Fisher Scientific")


@pytest.fixture
def gloves(db, so_company, vendor):
    """Nitrile gloves with VWR's price on file — the prefill case."""
    return make_product(
        db,
        so_company.id,
        name="Nitrile gloves, medium",
        supplier=(vendor, "12.50", "VWR-GLV-M"),
        code="GLV-M",
    )


@pytest.fixture
def unsourced_product(db, so_company):
    """A product nobody has quoted yet — the form must ask for vendor and price."""
    return make_product(db, so_company.id, name="Custom cage divider")


def next_week():
    return (date.today() + timedelta(days=7)).isoformat()


def create_request(client, headers, product, **overrides):
    payload = {
        "product_id": str(product.id),
        "quantity": "4",
        "date_needed": next_week(),
        **overrides,
    }
    response = client.post(f"{BASE}/item-requests", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def item_request(client, requester, gloves):
    return create_request(client, requester["headers"], gloves)
