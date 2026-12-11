"""Fixtures for Study Radar API tests.

One role fixture per group in ``study_radar/permissions.py``, so a test can say
"as a Study Technician" and get exactly the verbs that role really holds. The
groups are asserted to exist rather than created here: they are synced from
``APP_PERMISSIONS`` at application startup, and a missing one means the registry
and the tests have drifted apart.

Study Radar is ONE app, so verbs union across a caller's groups — which is what
makes ``sr_costing_and_milestones_headers`` below a real combination rather than
a fixture that needs its own group.
"""

from __future__ import annotations

import uuid

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(scope="module")
def seeded_company(db):
    """The shared test tenant.

    Matched by name rather than ``.first()`` so parallel xdist workers do not
    pick up each other's company (see the root conftest for the same pattern).
    """
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "Kamilora Test Tenant").first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


@pytest.fixture(scope="module")
def seeded_config(db, seeded_company):
    """Study Radar's seeded configuration for the test tenant.

    Startup seeding runs against whatever companies existed then, and the test
    tenant is created by the fixture above — so seed it explicitly here rather
    than relying on ordering.
    """
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.study_radar.seed import seed_study_radar_for_company

    # Study numbering draws from the `sr_study` sequence, so the tenant needs
    # its sequences too. The root conftest seeds them for its own company
    # fixture; this module defines its own, so it seeds them here.
    seed_sequences_for_company(db, seeded_company.id)
    seed_study_radar_for_company(db, seeded_company.id)
    db.commit()
    return seeded_company


@pytest.fixture(scope="module")
def sponsor_partner(db, seeded_company):
    """A sponsor to hang studies off.

    Created directly rather than through the partners API: these tests are
    about Study Radar, and going through another module's endpoints would make
    them fail for reasons that have nothing to do with studies.
    """
    from api.v1.partners.models import Partner, PartnerType

    existing = (
        db.query(Partner)
        .filter(
            Partner.company_id == seeded_company.id,
            Partner.name == "Study Radar Test Sponsor",
        )
        .first()
    )
    if existing:
        return existing

    partner = Partner(
        company_id=seeded_company.id,
        name="Study Radar Test Sponsor",
        partner_type=PartnerType.company,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _make_order(db, company, partner, *, name, state, amount):
    """Get-or-create one sale order."""
    import datetime
    from decimal import Decimal

    from api.v1.sales.models import SaleOrder

    existing = (
        db.query(SaleOrder)
        .filter(SaleOrder.company_id == company.id, SaleOrder.name == name)
        .first()
    )
    if existing:
        return str(existing.id)

    order = SaleOrder(
        company_id=company.id,
        name=name,
        partner_id=partner.id,
        date_order=datetime.date(2026, 1, 15),
        state=state,
        amount_untaxed=Decimal(amount),
        amount_tax=Decimal("0"),
        amount_total=Decimal(amount),
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return str(order.id)


@pytest.fixture(scope="module")
def sale_order_id(db, seeded_company, sponsor_partner):
    """A **confirmed** order for a study to originate from.

    Confirmed, because that is what the business requires: a study takes its
    client and its agreed value from the order, so both have to have stopped
    moving. Module-scoped because it is inert -- nothing under test writes to it.
    """
    from api.v1.sales.models import SaleOrderState

    return _make_order(
        db,
        seeded_company,
        sponsor_partner,
        name="SR-TEST-Q1",
        state=SaleOrderState.sale,
        amount="125000.00",
    )


@pytest.fixture(scope="module")
def second_sale_order_id(db, seeded_company, other_partner):
    """A second confirmed order, for swapping a study onto the right one.

    Deliberately a different customer and a different total, so a swap that
    re-derives only half of what it should is visible.
    """
    from api.v1.sales.models import SaleOrderState

    return _make_order(
        db,
        seeded_company,
        other_partner,
        name="SR-TEST-Q2",
        state=SaleOrderState.sale,
        amount="80000.00",
    )


@pytest.fixture(scope="module")
def draft_sale_order_id(db, seeded_company, sponsor_partner):
    """An unconfirmed quotation, for the refusal it should produce."""
    from api.v1.sales.models import SaleOrderState

    return _make_order(
        db,
        seeded_company,
        sponsor_partner,
        name="SR-TEST-DRAFT",
        state=SaleOrderState.draft,
        amount="99000.00",
    )


@pytest.fixture(scope="module")
def other_partner(db, seeded_company):
    """A second customer, to prove the client cannot disagree with the order."""
    from api.v1.partners.models import Partner, PartnerType

    existing = (
        db.query(Partner)
        .filter(
            Partner.company_id == seeded_company.id,
            Partner.name == "Study Radar Other Sponsor",
        )
        .first()
    )
    if existing:
        return existing

    partner = Partner(
        company_id=seeded_company.id,
        name="Study Radar Other Sponsor",
        partner_type=PartnerType.company,
        is_customer=True,
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _make_sr_user(client, db, seeded_company, *, fixture_slug: str, groups: list[str]):
    """Register a verified user in the test tenant holding ``groups``."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"sr_{fixture_slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id

    for group_name in groups:
        # Bare names are Study Radar's. "app:Group" reaches another module's --
        # needed because a finance user genuinely holds both, and the revenue
        # tests raise credit notes through the accounting API the way finance
        # does rather than reaching past it into the service layer.
        app_name, _, name = group_name.rpartition(":")
        app_name = app_name or "study_radar"

        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == name,
            )
            .first()
        )
        assert group is not None, (
            f"({app_name!r}, {name!r}) should be auto-synced at startup "
            "from APP_PERMISSIONS"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


def _role_fixture(slug: str, groups: list[str]):
    """Build a header fixture for one role.

    Seventeen roles written out by hand would be seventeen chances to mistype a
    group name; the factory keeps each fixture to its name and its groups.
    """

    @pytest.fixture
    def _fixture(client, db, seeded_company):
        creds = _make_sr_user(
            client, db, seeded_company, fixture_slug=slug, groups=groups
        )
        return _login(client, creds)

    return _fixture


# ── Role fixtures ─────────────────────────────────────────────────────────────

sr_guest_headers = _role_fixture("guest", ["Guest"])
sr_technician_headers = _role_fixture("technician", ["Study Technician"])
sr_coordinator_headers = _role_fixture("coordinator", ["Study Coordinator"])
sr_director_headers = _role_fixture("director", ["Study Director"])
sr_admin_headers = _role_fixture("admin", ["Study Admin"])
sr_costing_headers = _role_fixture("costing", ["Study Costing"])
sr_invoice_manager_headers = _role_fixture(
    "invoice_manager", ["Invoice Schedule Manager"]
)
sr_qa_headers = _role_fixture("qa", ["Quality Assurance"])
sr_document_headers = _role_fixture("document", ["Document Management"])
sr_milestone_manager_headers = _role_fixture("milestone_manager", ["Milestone Manager"])
sr_archivist_headers = _role_fixture("archivist", ["Archivist"])
sr_schedule_reviewer_headers = _role_fixture(
    "schedule_reviewer", ["Master Schedule Reviewer"]
)
sr_accounting_reviewer_headers = _role_fixture(
    "accounting_reviewer", ["Accounting Reviewer"]
)

#: Two groups on one user. Verbs union across them because Study Radar is one
#: app — the property the sop_tracker registry was collapsed to regain.
sr_costing_and_milestones_headers = _role_fixture(
    "costing_milestones", ["Study Costing", "Milestone Manager"]
)

#: A base role plus the delete add-on, mirroring the legacy "Can Delete
#: Milestone" group, which existed for exactly this stacking.
sr_coordinator_with_delete_headers = _role_fixture(
    "coordinator_delete", ["Study Coordinator", "Can Delete Milestone"]
)


@pytest.fixture
def sr_admin_identity(client, db, seeded_company):
    """A Study Admin's headers AND password.

    Electronic signatures re-authenticate (21 CFR Part 11), so a test that signs
    needs the password as well as the token -- holding a session is exactly what
    a signature is not allowed to rely on.
    """
    creds = _make_sr_user(
        client, db, seeded_company, fixture_slug="signer", groups=["Study Admin"]
    )
    return {"creds": creds, "headers": _login(client, creds)}


@pytest.fixture
def sr_outsider_headers(client, db, seeded_company):
    """A verified user in the tenant with no Study Radar group at all.

    Deny by default (spec 8) means this user must be refused everywhere, not
    merely limited.
    """
    creds = _make_sr_user(
        client, db, seeded_company, fixture_slug="outsider", groups=[]
    )
    return _login(client, creds)


# ── The accounting boundary ───────────────────────────────────────────────────


@pytest.fixture(scope="module")
def sr_ledger(db, seeded_company):
    """A minimal chart of accounts and a sales journal for the test tenant.

    Built directly against the ORM rather than through the accounting API: these
    tests are about Study Radar's use of accounting, and a failure in the
    accounting module's own endpoints should not read as a Study Radar failure.
    Returns the ids the invoice endpoints ask for.
    """
    from api.v1.accounting.models import Account, AccountType, Journal, JournalType

    def account(code: str, name: str, atype: AccountType, reconcilable: bool):
        existing = (
            db.query(Account)
            .filter(Account.company_id == seeded_company.id, Account.code == code)
            .first()
        )
        if existing:
            return existing
        row = Account(
            company_id=seeded_company.id,
            code=code,
            name=name,
            type=atype,
            is_reconcilable=reconcilable,
        )
        db.add(row)
        db.flush()
        return row

    receivable = account("SR1100", "SR Receivable", AccountType.asset, True)
    revenue = account("SR4000", "SR Study Revenue", AccountType.income, False)
    # A bank journal too, so the "a payment is not revenue" regression test has
    # somewhere to take the money -- it is the second of the three legacy
    # defects, and skipping it for want of a fixture would defeat the point.
    bank = account("SR1010", "SR Bank", AccountType.asset, True)
    # Customer deposits: a liability, not income. An advance is the sponsor's
    # money held, and crediting revenue on receipt is the mistake the whole of
    # spec 9.3 exists to prevent.
    deposits = account("SR2200", "SR Customer Deposits", AccountType.liability, False)

    def journal(code: str, name: str, jtype: JournalType, debit, credit):
        existing = (
            db.query(Journal)
            .filter(Journal.company_id == seeded_company.id, Journal.code == code)
            .first()
        )
        if existing:
            return existing
        row = Journal(
            company_id=seeded_company.id,
            name=name,
            code=code,
            type=jtype,
            default_debit_account_id=debit.id,
            default_credit_account_id=credit.id,
        )
        db.add(row)
        db.flush()
        return row

    sales = journal(
        "SRSAJ", "Study Radar Sales", JournalType.sales, receivable, revenue
    )
    bank_journal = journal("SRBNK", "Study Radar Bank", JournalType.bank, bank, bank)
    db.commit()

    return {
        "journal_id": str(sales.id),
        "bank_journal_id": str(bank_journal.id),
        "revenue_account_id": str(revenue.id),
        "receivable_account_id": str(receivable.id),
        "bank_account_id": str(bank.id),
        "liability_account_id": str(deposits.id),
    }


#: Study Radar plus the accounting verbs a finance user really holds. The
#: revenue tests raise credit notes and payments through the accounting API,
#: because the defect being tested lived in how the two modules are joined.
sr_finance_headers = _role_fixture(
    "finance",
    ["Study Admin", "accounting:Accounting Admin", "journals:Journal Admin"],
)


# ── Reading a record's history ────────────────────────────────────────────────
#
# The module keeps no audit table of its own any more. A study's history is its
# Chatter thread: field changes arrive as `tracking` messages posted by the
# platform's listener, and everything the listener cannot see -- creates,
# deletions, batches, and the 1:1 satellite tables -- as `note` messages posted
# by the services. These two helpers are what the tests assert against.


def thread(client, headers, res_id, res_model: str = "sr_study") -> list[dict]:
    """Every message on a record's thread, newest first."""
    response = client.get(
        f"/chatter/{res_model}/{res_id}/messages?limit=200", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def history(client, headers, res_id, res_model: str = "sr_study") -> str:
    """The whole thread flattened to one searchable string.

    Deliberately not a structured query. A reader of the history sees prose --
    a note's body, or a tracking entry's "Field: old → new" -- and a test that
    asserts on what they would actually read stays true whether a given change
    arrives as a note or as a tracked field.
    """
    parts: list[str] = []
    for message in thread(client, headers, res_id, res_model):
        if message.get("body"):
            parts.append(message["body"])
        for value in message.get("tracking_values") or []:
            parts.append(
                f"{value['field_name']} {value['field_label']}: "
                f"{value.get('old_value')} → {value.get('new_value')}"
            )
    return "\n".join(parts)
