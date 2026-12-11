import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def fresh_company(db):
    """A brand-new tenant with no product data yet — so per-company seed counts
    are deterministic regardless of what other tests committed to the shared
    session DB."""
    from api.v1.company.models import Company

    company = Company(id=uuid.uuid4(), company_name=f"Seed Test {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_role_user(client, db, seeded_company, *, groups):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"prod_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = seeded_company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) should be auto-synced"
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


# The three products tiers are gone (NAP-217) — they mirrored the inventory
# ones and meant two grants for one job. These fixtures keep their names,
# because what they mean to a test is unchanged ("somebody who can administer
# the catalogue"), and now get there through the inventory tier that answers
# for it via `require_products_*`.
#
# One tier is NOT a straight swap and no test should assume it is: Product
# User held `read` alone, while Inventory User holds read/create/update. The
# floor for products writes is genuinely higher than it was, which is the
# consequence of having three tiers instead of six.


@pytest.fixture
def product_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("inventory", "Inventory Admin"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def product_manager_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("inventory", "Inventory Manager"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def product_user_headers(client, db, seeded_company):
    """A plain Inventory User — the real lowest tier, not a hand-made one.

    This was briefly a fabricated read-only group, because the tests needed a
    caller who gets a 403 on a config write and no real role did. That was the
    tell: the boundary the tests wanted did not exist in the code.

    It does now (NAP-218). UoM and unit categories moved behind `configure`,
    which an Inventory User does not hold — so the endpoints agree with the
    sidebar, which has always hidden Configuration from them.

    What this user CAN do is deliberate and wide: products, categories,
    attributes, receipts, deliveries, adjustments. Products sits under
    Inventory and cataloguing is an operator's job; only the warehouse's own
    setup is gated.
    """
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("inventory", "Inventory User"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def cost_blind_headers(client, db, seeded_company):
    """Reads the catalogue, cannot see what anything cost.

    No standard role has this shape, and that is deliberate rather than an
    oversight: `read_cost` borrows from `read`, so anyone who can open the
    warehouse sees costs. Inventory Valuation already showed stock value to any
    reader, so the per-unit figure is consistent with it.

    The masking mechanism is still worth covering because it is still
    reachable — a tenant can hand-make exactly this group — and the day one
    does, these tests are what say the column comes back masked rather than
    leaked. Same reasoning as `test_update_cost_requires_update_cost`, which
    has always had to build its own group.
    """
    import uuid as _uuid

    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    group = SecurityGroup(
        app_name="products",
        name=f"Cost-blind Reader {_uuid.uuid4().hex[:6]}",
        permissions="read",
    )
    db.add(group)
    db.commit()

    creds = _make_role_user(client, db, seeded_company, groups=[])
    user = db.query(User).filter(User.email == creds["email"]).first()
    db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id))
    db.commit()
    return _login(client, creds)


# Pricelist access now folds into the products tiers (sub-app split merged).
@pytest.fixture
def pricelist_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def pricelist_manager_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Manager")]
    )
    return _login(client, creds)


@pytest.fixture
def pricelist_user_headers(client, db, seeded_company, product_user_headers):
    """Read-only, for the same reason as `product_user_headers`.

    Pricelist access folds into the products rights, so "a user who cannot
    create a pricelist" is the same caller — one read-only group, not two.
    """
    return product_user_headers


@pytest.fixture
def partner_admin_headers(client, db, seeded_company):
    """Partner-capable user for the §4.14 partner-pricelist write rules."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("partners", "Contact Admin")]
    )
    return _login(client, creds)
