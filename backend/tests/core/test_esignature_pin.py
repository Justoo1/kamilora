"""core.esignature.reauthenticate_pin: the platform's signing credential is
the account signature PIN (User.validation_pin)."""

import uuid

import pytest
from fastapi import HTTPException

from core.esignature import reauthenticate_pin
from core.security import hash_password
from tests.helpers.users import create_verified_user


def _user(db, pin: str | None):
    user = create_verified_user(
        db, email=f"pin_{uuid.uuid4().hex[:8]}@example.com", password="Pw123456!"
    )
    user.validation_pin = hash_password(pin) if pin else None
    db.commit()
    return user


def test_right_pin_passes(db):
    user = _user(db, "1357")
    assert reauthenticate_pin(db, user.id, "1357").id == user.id


def test_wrong_pin_is_401_under_the_pin_field(db):
    user = _user(db, "1357")
    with pytest.raises(HTTPException) as exc:
        reauthenticate_pin(db, user.id, "0000")
    assert exc.value.status_code == 401
    assert exc.value.detail["code"] == "signature.reauthentication_failed"
    assert "pin" in exc.value.detail["fields"]


def test_password_is_not_a_pin(db):
    user = _user(db, "1357")
    with pytest.raises(HTTPException) as exc:
        reauthenticate_pin(db, user.id, "Pw123456!")
    assert exc.value.status_code == 401


def test_no_pin_set_is_412(db):
    user = _user(db, None)
    with pytest.raises(HTTPException) as exc:
        reauthenticate_pin(db, user.id, "1357")
    assert exc.value.status_code == 412
    assert exc.value.detail["code"] == "signature.pin_not_set"
