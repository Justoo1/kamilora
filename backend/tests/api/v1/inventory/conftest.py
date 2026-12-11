import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user

# Filled by the autouse `counterparty` fixture below, so a helper that only has
# a client and headers can still name who a transfer is with.
_COUNTERPARTY: dict[str, str] = {}


@pytest.fixture(autouse=True)
def counterparty(db, seeded_company):
    """Who the suite's receipts and customer deliveries are with.

    A receipt has to name its vendor and a sale its customer, so the tenant
    keeps one partner who is both, and `with_counterparty` puts it on a request
    body. Fetched or made once per test against the shared tenant — never a
    new row each time, which would pile partners up in the shared database.
    """
    from api.v1.partners.models import Partner, PartnerType

    row = (
        db.query(Partner)
        .filter_by(company_id=seeded_company.id, name="Test Counterparty")
        .first()
    )
    if row is None:
        row = Partner(
            company_id=seeded_company.id,
            partner_type=PartnerType.company,
            name="Test Counterparty",
            is_vendor=True,
            is_customer=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    _COUNTERPARTY["id"] = str(row.id)
    return row


# What a hand-made transfer in this suite names as its source document.
TEST_DELIVERY_NOTE = "DN-TEST-0001"


def with_counterparty(body: dict) -> dict:
    """`body` with the suite's counterparty as its partner, and a delivery note
    as its source document (a receipt is not validated without one since
    2026-10-22), unless it names its own — including an explicit None, which a
    test means."""
    return {"partner_id": _COUNTERPARTY["id"], "origin": TEST_DELIVERY_NOTE, **body}


def picking_type_sequence_id(db, company_id, sequence_code="TST"):
    """A Sequence id for a hand-built StockPickingType.

    ``stock_picking_types.sequence_id`` is NOT NULL (migration 4c5d6e7f8a9b) and
    ``next_picking_name`` numbers transfers from it. Tests that mint an operation
    type directly bypass the services that provision one, so they call this —
    it's the same helper the warehouse scaffold uses.
    """
    from api.v1.inventory.warehouses import _picking_type_sequence

    return _picking_type_sequence(db, company_id, "WH", sequence_code).id


@pytest.fixture
def fresh_company(db):
    """A brand-new tenant with no inventory data yet, so per-company seed counts
    are deterministic regardless of what other tests committed."""
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    company = Company(id=uuid.uuid4(), company_name=f"Inv Test {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    # Transfers and valuation entries number from these.
    seed_sequences_for_company(db, company.id)
    db.commit()
    return company


def _make_role_user(client, db, company, *, groups):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"inv_{uuid.uuid4().hex[:8]}@test.com"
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
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


@pytest.fixture
def inventory_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def inventory_manager_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory Manager")]
    )
    return _login(client, creds)


@pytest.fixture
def inventory_user_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    return _login(client, creds)


@pytest.fixture
def other_tenant_headers(client, db, fresh_company):
    """An Inventory Admin who belongs to a DIFFERENT company — full rights, no
    business seeing the first tenant's rows. Every cross-tenant test needs this
    shape: 404 must come from tenancy, not from a missing permission."""
    creds = _make_role_user(
        client, db, fresh_company, groups=[("inventory", "Inventory Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def seeded_inventory(db, seeded_company):
    """Run the inventory seed for the shared test tenant and hand back its
    warehouse. The app-startup seed runs before any test company exists, so the
    suite re-runs it here — which also exercises the idempotency guard."""
    from api.v1.inventory.seed import seed_inventory_defaults
    from api.v1.inventory.services import get_default_warehouse

    seed_inventory_defaults(db)
    return get_default_warehouse(db, seeded_company.id)


@pytest.fixture
def spare_shelf(db, seeded_company, seeded_inventory):
    """A second internal location under WH/Stock, made by the test that needs it.

    The seed makes no shelves, deliberately: a fresh tenant gets Stock and
    Input only, and the walkthrough builds its own destinations. Tests
    that need somewhere to move stock TO used to reach for "WH/Stock/Shelf 2"
    or "Shelf 3" and got `None` the moment that number changed — coupling a
    dozen assertions to how generous the seed happened to be feeling.

    Named uniquely because the test database is shared across the whole run, so
    a fixed name collides with itself the second time it is asked for.
    """
    from api.v1.inventory.models import LocationUsage, StockLocation
    from api.v1.inventory.services import recompute_complete_name

    stock = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )
    row = StockLocation(
        company_id=seeded_company.id,
        name=f"Spare {uuid.uuid4().hex[:8]}",
        usage=LocationUsage.internal,
        location_id=stock.id,
    )
    db.add(row)
    recompute_complete_name(db, row)
    db.commit()
    db.refresh(row)
    return row
