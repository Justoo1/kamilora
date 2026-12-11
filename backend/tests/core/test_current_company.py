"""Which failure `get_current_company` is looking at.

`get_current_user` only verifies the JWT's signature — it never asks whether
the account behind it still exists. So a token can be perfectly valid and point
at nobody, which is what a browser holds the moment a dev database is rebuilt
underneath a live session.

That case and "this account is attached to no tenant" used to answer
identically: 403, "No tenant company associated with the current user". Printed
over the Internal Transfers board it named something the reader has no way to
act on and hid the one thing that fixes it — sign in again. The two are told
apart here because only one of them is worth signing out for.
"""

import uuid

import pytest
from fastapi import HTTPException

from core.dependencies import get_current_company


class _Token:
    """The shape `get_current_user` hands downstream: an id, nothing more."""

    def __init__(self, user_id):
        self.user_id = user_id


@pytest.fixture
def company(db):
    from api.v1.company.models import Company

    existing = db.query(Company).first()
    if existing:
        return existing
    row = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def make_user(db):
    """A throwaway account, removed again afterwards.

    Both halves matter. `@test.com`, not `.test`: `EmailStr` refuses the
    reserved TLD, and a row carrying one only fails later — when some other
    suite lists users and its own response fails to serialise.

    And the rows go: this database is shared across the whole run, so anything
    left behind is a fixture for tests that never asked for one.
    """
    from api.v1.users.models import User

    created = []

    def _make(*, company_id):
        row = User(
            id=uuid.uuid4(),
            email=f"current_company_{uuid.uuid4().hex[:8]}@test.com",
            password="unused-by-this-dependency",
            company_id=company_id,
            email_verified=True,
            active=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        created.append(row.id)
        return row

    yield _make

    for user_id in created:
        db.query(User).filter(User.id == user_id).delete()
    db.commit()


def test_it_returns_the_tenant_for_a_normal_account(db, company, make_user):
    user = make_user(company_id=company.id)

    assert get_current_company(db, _Token(user.id)) == company.id


def test_a_token_for_an_account_that_is_gone_is_401(db):
    """Not 403.

    401 is the status the client already knows how to handle: it refreshes,
    fails, and sends the person to sign in. As a 403 the browser sat on the
    page repeating a message about tenant companies with no way forward.
    """
    with pytest.raises(HTTPException) as caught:
        get_current_company(db, _Token(uuid.uuid4()))

    assert caught.value.status_code == 401
    assert "sign in" in caught.value.detail.lower()
    # Without the challenge header this is not a well-formed 401.
    assert caught.value.headers.get("WWW-Authenticate") == "Bearer"


def test_a_real_account_with_no_tenant_stays_403(db, make_user):
    """Signing out and back in changes nothing here, so this must NOT be a 401.

    A 401 would log the person out on every request and they would land back in
    the same place — an account an administrator still has to attach to a
    company.
    """
    user = make_user(company_id=None)

    with pytest.raises(HTTPException) as caught:
        get_current_company(db, _Token(user.id))

    assert caught.value.status_code == 403
    assert "no tenant company" in caught.value.detail.lower()
