"""A school of its own for each tenants test, with an administrator, so one
test switching a school off never touches another test's school."""

from __future__ import annotations

import uuid

import pytest

from api.v1.company.models import Company
from api.v1.sequences.seed import seed_sequences_for_company
from api.v1.tenants import accounts
from api.v1.tenants.models import (
    AccountState,
    TntAccount,
    TntEvent,
    TntInvoice,
    TntPlan,
    TntStorageObject,
)
from api.v1.users.models import User
from tests.helpers.users import bearer, create_verified_user


@pytest.fixture
def school(db):
    company = Company(company_name=f"Tenant School {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()
    seed_sequences_for_company(db, company.id)
    db.commit()
    yield company
    accounts.forget(company.id)
    db.rollback()
    account_ids = [
        a.id for a in db.query(TntAccount).filter(TntAccount.school_id == company.id)
    ]
    if account_ids:
        db.query(TntEvent).filter(TntEvent.account_id.in_(account_ids)).delete()
        db.query(TntInvoice).filter(TntInvoice.account_id.in_(account_ids)).delete()
        db.query(TntAccount).filter(TntAccount.id.in_(account_ids)).delete()
    db.query(TntStorageObject).filter(TntStorageObject.school_id == company.id).delete()
    db.query(User).filter(User.company_id == company.id).update(
        {User.company_id: None, User.is_admin: False}
    )
    db.commit()


@pytest.fixture
def school_admin(db, school):
    user = create_verified_user(db, company_id=school.id, is_admin=True)
    return user, bearer(user.email, user.id)


@pytest.fixture
def operator(db):
    user = create_verified_user(db, is_operator=True)
    return user, bearer(user.email, user.id)


@pytest.fixture
def plan(db):
    row = TntPlan(
        code=f"P{uuid.uuid4().hex[:6].upper()}",
        name=f"Plan {uuid.uuid4().hex[:6]}",
        period_months=12,
        trial_days=30,
        base_price=100,
        per_student_price=5,
    )
    db.add(row)
    db.commit()
    yield row
    db.rollback()
    db.query(TntAccount).filter(TntAccount.plan_id == row.id).update(
        {TntAccount.plan_id: None}
    )
    db.query(TntAccount).filter(TntAccount.next_plan_id == row.id).update(
        {TntAccount.next_plan_id: None}
    )
    db.query(TntInvoice).filter(TntInvoice.plan_id == row.id).update(
        {TntInvoice.plan_id: None}
    )
    db.query(TntPlan).filter(TntPlan.id == row.id).delete()
    db.commit()


def put_on(db, school, plan=None, *, state=AccountState.active, covered_until=None):
    """The school's account on ``plan`` in ``state``; forgets the cache."""
    account = accounts.account_for(db, school.id)
    account.plan_id = plan.id if plan else None
    account.state = state
    account.covered_until = covered_until
    db.commit()
    db.refresh(account)
    accounts.forget(school.id)
    return account
