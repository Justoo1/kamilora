import uuid

from api.v1.users.models import User
from core.utils import check_user_exist, find_user_by_email


def _user(db, email):
    user = User(id=uuid.uuid4(), email=email, active=True, email_verified=True)
    db.add(user)
    db.flush()
    return user


def test_matches_ignoring_case_and_spaces(db):
    tag = uuid.uuid4().hex[:8]
    user = _user(db, f"KamiloraSOPValU1-{tag}@example.org")

    assert find_user_by_email(db, f"kamilorasopvalu1-{tag}@example.org") == user
    assert find_user_by_email(db, f"  KAMILORASOPVALU1-{tag}@EXAMPLE.ORG ") == user
    assert check_user_exist(f"kamilorasopvalu1-{tag}@Example.org", db)


def test_exact_case_wins_between_accounts_differing_only_by_case(db):
    tag = uuid.uuid4().hex[:8]
    lower = _user(db, f"dup-{tag}@example.com")
    mixed = _user(db, f"Dup-{tag}@example.com")

    assert find_user_by_email(db, f"dup-{tag}@example.com") == lower
    assert find_user_by_email(db, f"Dup-{tag}@example.com") == mixed


def test_blank_or_unknown_email_finds_nobody(db):
    assert find_user_by_email(db, "") is None
    assert find_user_by_email(db, None) is None
    assert find_user_by_email(db, f"nobody-{uuid.uuid4().hex}@example.com") is None
    assert not check_user_exist("", db)
