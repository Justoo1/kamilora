"""Signed-in test users without the HTTP round trips.

Most tests need a user who exists, is verified and holds a token — not a test
of signing in. Doing that over HTTP is three requests per user (register,
verify the emailed code, log in), and a module test often makes two or three
users, so it was the bulk of the suite's setup time.

`create_verified_user` writes the same rows registration and verification do
— the user with a hashed password and encrypted secret, the default security
groups, an empty profile — and marks it verified and active, with no email.
`bearer` signs the same access token `/auth/token` returns. The auth module's
own tests still go through the real endpoints; that is what they test.
"""

from __future__ import annotations

import uuid

from api.v1.auth.service import create_access_token
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.security_groups.services import GRANTED_DEFAULT
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.security import create_new_user_secret, encrypt_secret, hash_password

TEST_PASSWORD = "TestPassword123!"


def create_verified_user(
    db,
    *,
    email: str | None = None,
    password: str = TEST_PASSWORD,
    company_id=None,
    **fields,
) -> User:
    """A verified, active user, as registering and verifying would leave it:
    the user, its default security groups and an empty profile.

    One commit, where registration makes three (`auth/service.py`
    `register_user`: the user, then `assign_default_groups_to_user`, then
    `create_user_profile`). Tests make thousands of users, so the extra
    round trips added up; `tests/core/test_user_helper.py` checks the rows
    are the same as a real registration's.
    """
    user = User(
        id=uuid.uuid4(),
        email=email or f"user_{uuid.uuid4().hex[:10]}@test.com",
        password=hash_password(password),
        secret=encrypt_secret(create_new_user_secret()),
        email_verified=True,
        active=True,
        company_id=company_id,
        **fields,
    )
    db.add(user)
    db.flush()
    defaults = db.query(SecurityGroup).filter(SecurityGroup.is_default.is_(True)).all()
    for group in defaults:
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, granted_via=GRANTED_DEFAULT)
        )
    db.add(UserProfile(user_id=user.id, full_name="", picture=None))
    db.commit()
    db.refresh(user)
    return user


def bearer(email: str, user_id) -> dict[str, str]:
    """The Authorization header `/auth/token` would have produced."""
    token = create_access_token(email=email, user_id=user_id, groups=[])
    return {"Authorization": f"Bearer {token}"}


def bearer_for_email(email: str) -> dict[str, str]:
    """`bearer` for a user known only by email — what the module helpers'
    `_login(client, creds)` receive."""
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        user = session.query(User).filter(User.email == email).one()
        return bearer(user.email, user.id)
    finally:
        session.close()
