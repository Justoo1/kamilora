import pytest

from core.security import hash_password, verify_pin


def _get_user(db, email):
    from api.v1.users.models import User

    db.expire_all()
    return db.query(User).filter(User.email == email).first()


def test_verify_pin_round_trip():
    h = hash_password("1234")
    assert verify_pin("1234", h) is True
    assert verify_pin("0000", h) is False


def test_set_pin_happy_path(client, db, auth_headers, verified_user):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": verified_user["password"], "new_pin": "1234"},
        headers=auth_headers,
    )
    assert resp.status_code == 204, resp.text

    user = _get_user(db, verified_user["email"])
    assert user.validation_pin is not None
    assert verify_pin("1234", user.validation_pin) is True


def test_set_pin_wrong_current_password(client, auth_headers):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "wrong-password", "new_pin": "1234"},
        headers=auth_headers,
    )
    assert resp.status_code == 403
    assert resp.json()["message"] == "Current password is incorrect"


@pytest.mark.parametrize("bad_pin", ["123", "1234567", "abcd", "12 4", ""])
def test_set_pin_invalid_format_rejected(client, auth_headers, verified_user, bad_pin):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": verified_user["password"], "new_pin": bad_pin},
        headers=auth_headers,
    )
    assert resp.status_code == 422


def test_delete_pin_clears_it(client, db, auth_headers, verified_user):
    set_resp = client.put(
        "/users/me/pin",
        json={"current_password": verified_user["password"], "new_pin": "1234"},
        headers=auth_headers,
    )
    assert set_resp.status_code == 204, set_resp.text

    del_resp = client.delete("/users/me/pin", headers=auth_headers)
    assert del_resp.status_code == 204, del_resp.text

    user = _get_user(db, verified_user["email"])
    assert user.validation_pin is None


def test_pin_endpoints_require_auth(client):
    put_resp = client.put(
        "/users/me/pin",
        json={"current_password": "whatever", "new_pin": "1234"},
    )
    assert put_resp.status_code in (401, 403)

    del_resp = client.delete("/users/me/pin")
    assert del_resp.status_code in (401, 403)
