"""CRM test tenant and role fixtures.

Every role is a real security-group user — never an admin, who bypasses
every check and so proves nothing about who can reach what. ``_make_role_user``
returns the user's id too, because the module's own-vs-all rule is about
*whose* opportunity it is.
"""

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "CRM Test Tenant").first()
    )
    if existing:
        return existing
    company = Company(id=uuid.uuid4(), company_name="CRM Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "CRM Other Tenant").first()
    )
    if existing:
        return existing
    company = Company(id=uuid.uuid4(), company_name="CRM Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_role_user(db, company, *, groups: list[tuple[str, str]]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"crm_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, password="TestPassword123!")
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
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup"
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()
    db.refresh(user)
    return {"headers": bearer_for_email(email), "id": str(user.id), "email": email}


@pytest.fixture
def crm_admin(db, seeded_company):
    return _make_role_user(db, seeded_company, groups=[("crm", "CRM Admin")])


@pytest.fixture
def crm_manager(db, seeded_company):
    return _make_role_user(db, seeded_company, groups=[("crm", "CRM Manager")])


@pytest.fixture
def crm_user(db, seeded_company):
    """A salesperson: own opportunities and the unassigned ones only."""
    return _make_role_user(db, seeded_company, groups=[("crm", "CRM User")])


@pytest.fixture
def crm_colleague(db, seeded_company):
    """A second salesperson, whose opportunities the first must not see."""
    return _make_role_user(db, seeded_company, groups=[("crm", "CRM User")])


@pytest.fixture
def crm_user_with_sales(db, seeded_company):
    """A salesperson who may also raise quotations."""
    return _make_role_user(
        db, seeded_company, groups=[("crm", "CRM User"), ("sales", "Sales User")]
    )


@pytest.fixture
def crm_manager_with_studies(db, seeded_company):
    """A manager who may also create studies — the hand-over needs both."""
    return _make_role_user(
        db,
        seeded_company,
        groups=[("crm", "CRM Manager"), ("study_radar", "Study Admin")],
    )


@pytest.fixture
def other_company_admin(db, other_company):
    return _make_role_user(db, other_company, groups=[("crm", "CRM Admin")])


@pytest.fixture
def seeded_crm(db, seeded_company):
    """Stages, the Sales team, the lost reasons (sales') and the `so`
    sequence the quotation link needs — all on the CRM tenant."""
    from api.v1.chatter.seed import seed_chatter_for_company
    from api.v1.crm.seed import seed_crm_for_company
    from api.v1.sales.seed import seed_sales_for_company
    from api.v1.sequences.seed import seed_sequences_for_company

    seed_crm_for_company(db, seeded_company.id)
    seed_sales_for_company(db, seeded_company.id)
    seed_chatter_for_company(db, seeded_company.id)
    seed_sequences_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


@pytest.fixture
def stages(db, seeded_crm):
    from api.v1.crm.models import CrmStage

    rows = (
        db.query(CrmStage)
        .filter(CrmStage.company_id == seeded_crm.id)
        .order_by(CrmStage.sequence)
        .all()
    )
    assert rows, "the CRM seed should have produced stages"
    return {s.name: s for s in rows}


@pytest.fixture
def lost_reason(db, seeded_crm):
    from api.v1.sales.models import SaleLostReason

    reason = (
        db.query(SaleLostReason)
        .filter(
            SaleLostReason.company_id == seeded_crm.id,
            SaleLostReason.is_active.is_(True),
        )
        .first()
    )
    assert reason is not None
    return reason


@pytest.fixture
def customer_partner(db, seeded_company):
    from api.v1.partners.models import Partner, PartnerType

    existing = (
        db.query(Partner)
        .filter(
            Partner.company_id == seeded_company.id, Partner.name == "CRM Test Sponsor"
        )
        .first()
    )
    if existing:
        return existing
    partner = Partner(
        company_id=seeded_company.id,
        name="CRM Test Sponsor",
        partner_type=PartnerType.company,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


@pytest.fixture
def sales_admin_for_crm(db, seeded_company):
    """A Sales Admin on the CRM tenant with CRM Manager rights too — sends and
    confirms the quotations the hand-over tests raise."""
    return _make_role_user(
        db, seeded_company, groups=[("sales", "Sales Admin"), ("crm", "CRM Manager")]
    )
