"""users.is_admin refuses NULL and defaults to false (migration f3b5d7e9a1c2).
The other yes/no flags on users are deliberately left as they were.

An account inserted outside the app used to get NULL in it: the startup
companion backfill skipped it (is_admin = false never matches NULL), and the
user list errored on it, since the API schema needs a true/false. Each check
runs in its own transaction and is rolled back, so the shared test database
never keeps a changed row.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from api.v1.users.models import User

FLAGS = ("is_admin",)


@pytest.fixture
def user_id(db, verified_user):
    return db.query(User.id).filter(User.email == verified_user["email"]).scalar()


@pytest.mark.parametrize("flag", FLAGS)
def test_a_flag_cannot_be_blank(db, user_id, flag):
    with db.get_bind().connect() as conn:
        trans = conn.begin()
        try:
            with pytest.raises(IntegrityError):
                conn.execute(
                    text(f"UPDATE users SET {flag} = NULL WHERE id = :id"),
                    {"id": user_id},
                )
        finally:
            trans.rollback()


@pytest.mark.parametrize("flag", FLAGS)
def test_a_flag_not_given_is_false(db, user_id, flag):
    with db.get_bind().connect() as conn:
        trans = conn.begin()
        try:
            value = conn.execute(
                text(
                    f"UPDATE users SET {flag} = DEFAULT WHERE id = :id RETURNING {flag}"
                ),
                {"id": user_id},
            ).scalar_one()
        finally:
            trans.rollback()
    assert value is False
