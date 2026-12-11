"""`tests/helpers/users.py::create_verified_user` writes in one commit what
registration writes in three. It must leave the same rows as a real sign-up
through the API, or every test built on it tests a user the app never makes.
"""

import uuid

from api.v1.security_groups.models import UserGroup
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.security import generate_otp
from tests.helpers.users import create_verified_user


def _shape(db, user_id):
    groups = {
        (row.group_id, row.granted_via)
        for row in db.query(UserGroup).filter(UserGroup.user_id == user_id)
    }
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).one()
    user = db.query(User).filter(User.id == user_id).one()
    return {
        "groups": groups,
        "profile": (profile.full_name or "", profile.picture),
        "flags": (user.email_verified, user.active, user.is_admin, user.is_locked),
    }


def test_the_helper_leaves_the_rows_a_real_sign_up_does(client, db, user_password):
    email = f"signup_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": user_password})
    registered = db.query(User).filter(User.email == email).one()
    client.post(
        "/auth/verify-email",
        json={"email": email, "otp": generate_otp(registered.secret)},
    )
    db.expire_all()

    helper = create_verified_user(db)

    real = _shape(db, registered.id)
    made = _shape(db, helper.id)
    assert real["groups"], "a sign-up should get the default groups"
    assert made == real
