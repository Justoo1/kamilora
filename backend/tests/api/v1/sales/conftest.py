import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "Sales Test Tenant").first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Sales Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_role_user(client, db, seeded_company, *, groups: list[tuple[str, str]]):
    """Register a verified user, link them to seeded_company, and assign every
    (app_name, group_name) tuple in ``groups``."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"role_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


@pytest.fixture
def sales_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("sales", "Sales Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def sales_admin_identity(client, db, seeded_company):
    """Headers plus the raw password — for endpoints beyond plain bearer auth."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("sales", "Sales Admin")]
    )
    return {"headers": _login(client, creds), "creds": creds}


@pytest.fixture
def study_radar_admin_headers(client, db, seeded_company):
    """A user with both Sales and Study Radar admin access — for the
    cross-module tests proving a sale order's own invoice schedule feeds a
    study's billing schedule."""
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[("sales", "Sales Admin"), ("study_radar", "Study Admin")],
    )
    return _login(client, creds)


@pytest.fixture
def seeded_sequences(db, seeded_company):
    """Sale orders are numbered from the ``so`` sequence on first save."""
    from api.v1.sequences.seed import seed_sequences_for_company

    seed_sequences_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


@pytest.fixture
def seeded_invoice_schedule_config(db, seeded_company, seeded_sequences):
    """Study Radar's own Invoice Schedule Config, seeded on the same tenant.

    A Study Sale order's lines reference real Config rows (spec: "reuse the
    existing model" for selectable stages) — seeded here rather than through
    the study_radar test conftest so this directory stays self-contained.
    """
    from api.v1.study_radar.seed import seed_study_radar_for_company

    seed_study_radar_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


@pytest.fixture
def invoice_schedule_stages(db, seeded_invoice_schedule_config):
    """The seeded Invoice Schedule Config rows, as (id, code, percentage)."""
    from api.v1.study_radar.models import InvoiceScheduleTemplate

    rows = (
        db.query(InvoiceScheduleTemplate)
        .filter(InvoiceScheduleTemplate.company_id == seeded_invoice_schedule_config.id)
        .order_by(InvoiceScheduleTemplate.sequence)
        .all()
    )
    assert rows, "study_radar's seed should have produced billing stages"
    return rows


@pytest.fixture
def customer_partner(db, seeded_company):
    from api.v1.partners.models import Partner, PartnerType

    existing = (
        db.query(Partner)
        .filter(
            Partner.company_id == seeded_company.id,
            Partner.name == "Sales Test Customer",
        )
        .first()
    )
    if existing:
        return existing

    partner = Partner(
        company_id=seeded_company.id,
        name="Sales Test Customer",
        partner_type=PartnerType.company,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


@pytest.fixture
def sales_manager_headers(client, db, seeded_company):
    """Sales Manager: may configure lost reasons / tags and restore a lost
    quotation, but not delete orders."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("sales", "Sales Manager")]
    )
    return _login(client, creds)


@pytest.fixture
def sales_user_headers(client, db, seeded_company):
    """Sales User: raises, edits, sends and marks quotations lost — nothing
    that reshapes what the rest of the team sees."""
    creds = _make_role_user(
        client, db, seeded_company, groups=[("sales", "Sales User")]
    )
    return _login(client, creds)


@pytest.fixture
def other_company(db):
    """A second tenant, for proving sales configuration never crosses over."""
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "Sales Other Tenant").first()
    )
    if existing:
        return existing
    company = Company(id=uuid.uuid4(), company_name="Sales Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture
def other_company_sales_admin_headers(client, db, other_company):
    creds = _make_role_user(
        client, db, other_company, groups=[("sales", "Sales Admin")]
    )
    return _login(client, creds)
