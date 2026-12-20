"""Phase 15c: Start your school, an operator opening one, and the set-up
wizard's own routes."""

from __future__ import annotations

import time
import uuid

import pytest

from api.v1.company.models import Company
from api.v1.school.models import SchSettings
from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.tenants import accounts, signup
from api.v1.tenants.models import (
    AccountState,
    SignupVia,
    TntAccount,
    TntEvent,
    TntSignup,
)
from api.v1.users.models import User
from api.v1.website import spam
from core.security import generate_otp
from tests.helpers.users import TEST_PASSWORD, create_verified_user

from .conftest import put_on

PASSWORD = "Str0ng!Passw0rd"


@pytest.fixture
def signup_open(db, plan):
    """Sign-up open, with ``plan`` offered and the default."""
    settings = accounts.get_settings(db)
    before = (settings.signup_enabled, settings.default_plan_id)
    plan.public = True
    settings.signup_enabled = True
    settings.default_plan_id = plan.id
    db.commit()
    yield plan
    db.rollback()
    settings = accounts.get_settings(db)
    settings.signup_enabled, settings.default_plan_id = before
    db.commit()


@pytest.fixture
def anon(isolated_client):
    return isolated_client


def _token(age: float = 60) -> str:
    return spam.issue_token(signup.FORM_SUBJECT, at=time.time() - age)


def _form(**overrides) -> dict:
    body = {
        "school_name": f"Hilltop Academy {uuid.uuid4().hex[:6]}",
        "country": "gh",
        "level": "basic",
        "full_name": "Ama Mensah",
        "email": f"head_{uuid.uuid4().hex[:8]}@test.com",
        "password": PASSWORD,
        "form_token": _token(),
    }
    body.update(overrides)
    return body


def _code(db, signup_id: str) -> str:
    db.expire_all()
    row = db.get(TntSignup, uuid.UUID(signup_id))
    return generate_otp(row.secret)


def _start(anon, **overrides) -> dict:
    r = anon.post("/tenants/public/signup", json=_form(**overrides))
    assert r.status_code == 200, r.text
    return r.json()


# ── Info ──────────────────────────────────────────────────────────────────────


def test_info_lists_public_plans_countries_and_a_form_token(anon, signup_open):
    r = anon.get("/tenants/public/signup")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["open"] is True
    assert str(signup_open.id) in [p["id"] for p in body["plans"]]
    assert body["default_plan_id"] == str(signup_open.id)
    assert "gh" in [c["key"] for c in body["countries"]]
    assert {lv["key"] for lv in body["levels"]} >= {"primary", "basic", "shs"}
    assert body["form_token"]


def test_closed_signup_offers_nothing_and_refuses(db, anon, signup_open):
    settings = accounts.get_settings(db)
    settings.signup_enabled = False
    db.commit()
    body = anon.get("/tenants/public/signup").json()
    assert body == {**body, "open": False, "plans": [], "form_token": None}
    r = anon.post("/tenants/public/signup", json=_form())
    assert r.status_code == 404


# ── Start, verify ─────────────────────────────────────────────────────────────


def test_signup_opens_the_school_and_signs_its_administrator_in(db, anon, signup_open):
    form = _form(level="shs")
    started = anon.post("/tenants/public/signup", json=form)
    assert started.status_code == 200, started.text
    started = started.json()
    assert started["email"] == form["email"]

    r = anon.post(
        "/tenants/public/signup/verify",
        json={
            "signup_id": started["signup_id"],
            "code": _code(db, started["signup_id"]),
        },
    )
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    assert "set-cookie" in r.headers, "the refresh and CSRF cookies are set"

    db.expire_all()
    user = db.query(User).filter(User.email == form["email"]).one()
    assert user.is_admin and user.email_verified and user.active
    company = db.get(Company, user.company_id)
    assert company.company_name == form["school_name"]
    assert company.country == "Ghana"
    assert company.default_currency == "GHS"
    assert company.timezone == "Africa/Accra"
    settings = db.query(SchSettings).filter(SchSettings.company_id == company.id).one()
    assert settings.school_type, "the level became the school type"

    account = db.query(TntAccount).filter(TntAccount.school_id == company.id).one()
    assert account.signed_up_via == SignupVia.self_serve
    assert account.state == AccountState.trial
    assert account.plan_id == signup_open.id
    assert account.setup_done_at is None
    assert db.query(TntSignup).filter(TntSignup.email == form["email"]).count() == 0
    opened = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id, TntEvent.kind == "opened")
        .one()
    )
    assert opened.visible_to_school

    me = anon.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text
    school = me.json()["school"]
    assert school["state"] == "trial"
    assert school["setup_done"] is False


def test_the_code_is_emailed(db, anon, signup_open, mock_send_email_fn):
    from unittest.mock import patch

    with patch("tasks.email.send_email_task.delay") as delay:
        started = _start(anon)
    to, subject, html = delay.call_args.args[:3]
    assert to == started["email"]
    assert "sign-up code" in subject
    assert _code(db, started["signup_id"]) in html
    assert delay.call_args.kwargs["category"] == "auth"


def test_a_wrong_code_counts_and_five_end_the_signup(db, anon, signup_open):
    started = _start(anon)
    right = _code(db, started["signup_id"])
    wrong = "0000" if right != "0000" else "1111"
    for _ in range(signup.MAX_ATTEMPTS - 1):
        r = anon.post(
            "/tenants/public/signup/verify",
            json={"signup_id": started["signup_id"], "code": wrong},
        )
        assert r.status_code == 422
        assert "code" in r.json()["details"]["fields"]
    r = anon.post(
        "/tenants/public/signup/verify",
        json={"signup_id": started["signup_id"], "code": wrong},
    )
    assert r.status_code == 410
    r = anon.post(
        "/tenants/public/signup/verify",
        json={"signup_id": started["signup_id"], "code": right},
    )
    assert r.status_code == 410, "the sign-up is gone"


def test_an_expired_signup_is_gone(db, anon, signup_open):
    from datetime import UTC, datetime, timedelta

    started = _start(anon)
    row = db.get(TntSignup, uuid.UUID(started["signup_id"]))
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    r = anon.post(
        "/tenants/public/signup/verify",
        json={
            "signup_id": started["signup_id"],
            "code": _code(db, started["signup_id"]),
        },
    )
    assert r.status_code == 410
    r = anon.post(
        "/tenants/public/signup/resend", json={"signup_id": started["signup_id"]}
    )
    assert r.status_code == 410


def test_resend_sends_the_code_again(db, anon, signup_open):
    from unittest.mock import patch

    started = _start(anon)
    with patch("tasks.email.send_email_task.delay") as delay:
        r = anon.post(
            "/tenants/public/signup/resend", json={"signup_id": started["signup_id"]}
        )
    assert r.status_code == 200, r.text
    assert delay.call_args.args[0] == started["email"]


def test_a_second_signup_from_one_address_replaces_the_first(db, anon, signup_open):
    email = f"twice_{uuid.uuid4().hex[:8]}@test.com"
    _start(anon, email=email)
    second = _start(anon, email=email)
    rows = db.query(TntSignup).filter(TntSignup.email == email).all()
    assert [str(r.id) for r in rows] == [second["signup_id"]]


def test_an_address_with_an_account_is_refused(db, anon, signup_open):
    user = create_verified_user(db)
    r = anon.post("/tenants/public/signup", json=_form(email=user.email.upper()))
    assert r.status_code == 422
    assert "already has an account" in r.json()["details"]["fields"]["email"]


def test_the_spam_guard_refuses_bots(anon, signup_open):
    r = anon.post("/tenants/public/signup", json=_form(website="http://spam.test"))
    assert r.status_code == 400, "the hidden field was filled in"
    r = anon.post("/tenants/public/signup", json=_form(form_token=_token(age=0)))
    assert r.status_code == 400, "filled in faster than a person can"
    r = anon.post("/tenants/public/signup", json=_form(form_token="forged"))
    assert r.status_code == 400


def test_other_country_lists_every_problem_at_once(anon, signup_open):
    r = anon.post(
        "/tenants/public/signup",
        json=_form(country="other", currency="u1", timezone="Mars/Base"),
    )
    assert r.status_code == 422
    fields = r.json()["details"]["fields"]
    assert set(fields) == {"country_name", "currency", "timezone", "date_format"}


def test_other_country_opens_with_what_was_given(db, anon, signup_open):
    started = _start(
        anon,
        country="other",
        country_name="Malawi",
        currency="mwk",
        timezone="Africa/Blantyre",
        date_format="DD/MM/YYYY",
    )
    r = anon.post(
        "/tenants/public/signup/verify",
        json={
            "signup_id": started["signup_id"],
            "code": _code(db, started["signup_id"]),
        },
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    user = db.query(User).filter(User.email == started["email"]).one()
    company = db.get(Company, user.company_id)
    assert (company.country, company.default_currency, company.timezone) == (
        "Malawi",
        "MWK",
        "Africa/Blantyre",
    )


def test_a_plan_not_offered_is_refused(db, anon, signup_open, plan):
    plan.public = False
    db.commit()
    r = anon.post("/tenants/public/signup", json=_form(plan_id=str(plan.id)))
    assert r.status_code == 422
    assert "plan_id" in r.json()["details"]["fields"]


def test_a_weak_password_and_a_blank_name_are_refused(anon, signup_open):
    r = anon.post(
        "/tenants/public/signup", json=_form(password="short", school_name="   ")
    )
    assert r.status_code == 422
    fields = r.json()["details"]["fields"]
    assert {"password", "school_name"} <= set(fields)


# ── An operator opens a school ────────────────────────────────────────────────


def test_an_operator_opens_a_school_and_invites_its_administrator(
    db, client, operator, plan
):
    _, headers = operator
    email = f"admin_{uuid.uuid4().hex[:8]}@test.com"
    r = client.post(
        "/tenants/operator/schools",
        headers=headers,
        json={
            "school_name": f"Riverside {uuid.uuid4().hex[:6]}",
            "country": "ke",
            "level": "primary",
            "plan_id": str(plan.id),
            "admin_name": "Wanjiru Kamau",
            "admin_email": email,
        },
    )
    assert r.status_code == 201, r.text
    detail = r.json()
    assert detail["state"] == "trial"
    db.expire_all()
    admin = db.query(User).filter(User.email == email).one()
    assert admin.is_admin
    assert not admin.email_verified, "they set a password from the invitation"
    account = (
        db.query(TntAccount).filter(TntAccount.school_id == admin.company_id).one()
    )
    assert account.signed_up_via == SignupVia.operator
    assert db.get(Company, admin.company_id).default_currency == "KES"


def test_only_operators_open_schools(client, school_admin):
    _, headers = school_admin
    r = client.post(
        "/tenants/operator/schools",
        headers=headers,
        json={
            "school_name": "Not Mine",
            "country": "gh",
            "level": "primary",
            "admin_name": "X Y",
            "admin_email": "x@test.com",
        },
    )
    assert r.status_code == 403
    assert (
        client.get("/tenants/operator/opening-options", headers=headers).status_code
        == 403
    )


def test_operator_open_refuses_an_address_in_use(db, client, operator):
    _, headers = operator
    taken = create_verified_user(db)
    r = client.post(
        "/tenants/operator/schools",
        headers=headers,
        json={
            "school_name": f"Dup {uuid.uuid4().hex[:6]}",
            "country": "gh",
            "level": "primary",
            "admin_name": "Kofi Owusu",
            "admin_email": taken.email,
        },
    )
    assert r.status_code == 422
    assert "admin_email" in r.json()["details"]["fields"]


def test_opening_options(client, operator, plan):
    _, headers = operator
    r = client.get("/tenants/operator/opening-options", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert str(plan.id) in [p["id"] for p in body["plans"]]
    assert "DD/MM/YYYY" in body["date_formats"]


# ── The set-up wizard ─────────────────────────────────────────────────────────


def _groups(db, user_id) -> set[str]:
    return {
        name
        for (name,) in db.query(SecurityGroup.name)
        .join(UserGroup, UserGroup.group_id == SecurityGroup.id)
        .filter(UserGroup.user_id == user_id)
    }


def test_invite_staff_by_role_one_result_each(db, client, school, school_admin):
    _, headers = school_admin
    taken = create_verified_user(db)
    teacher = f"teach_{uuid.uuid4().hex[:8]}@test.com"
    bursar = f"bursar_{uuid.uuid4().hex[:8]}@test.com"
    deputy = f"deputy_{uuid.uuid4().hex[:8]}@test.com"
    r = client.post(
        "/tenants/my/setup/invite",
        headers=headers,
        json={
            "people": [
                {"email": teacher, "full_name": "Yaw Boateng", "role": "teacher"},
                {"email": taken.email, "full_name": "Someone Else", "role": "teacher"},
                {"email": bursar, "full_name": "Efua Ansah", "role": "bursar"},
                {"email": deputy, "full_name": "Kojo Asare", "role": "administrator"},
                {
                    "email": f"x_{uuid.uuid4().hex[:6]}@test.com",
                    "full_name": "A B",
                    "role": "janitor",
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    results = r.json()
    assert [x["ok"] for x in results] == [True, False, True, True, False]
    assert results[1]["message"]
    db.expire_all()
    t = db.query(User).filter(User.email == teacher).one()
    assert t.company_id == school.id and not t.is_admin
    assert {"School User", "Attendance User", "Exams User"} <= _groups(db, t.id)
    b = db.query(User).filter(User.email == bursar).one()
    assert "Fees Manager" in _groups(db, b.id)
    d = db.query(User).filter(User.email == deputy).one()
    assert d.is_admin


def test_invite_needs_an_administrator(db, client, school):
    user = create_verified_user(db, company_id=school.id)
    from tests.helpers.users import bearer

    r = client.post(
        "/tenants/my/setup/invite",
        headers=bearer(user.email, user.id),
        json={
            "people": [{"email": "z@test.com", "full_name": "Z Z", "role": "teacher"}]
        },
    )
    assert r.status_code == 403


def test_setup_done_is_recorded_once(db, client, school, school_admin):
    _, headers = school_admin
    account = accounts.account_for(db, school.id)
    account.signed_up_via = SignupVia.self_serve
    db.commit()
    accounts.forget(school.id)
    assert (
        client.get("/users/me", headers=headers).json()["school"]["setup_done"] is False
    )

    r = client.post("/tenants/my/setup/done", headers=headers, json={"skipped": True})
    assert r.status_code == 204, r.text
    r = client.post("/tenants/my/setup/done", headers=headers, json={})
    assert r.status_code == 204
    db.expire_all()
    events = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id, TntEvent.kind == "setup")
        .all()
    )
    assert [e.body for e in events] == ["Set-up skipped."]
    assert (
        client.get("/users/me", headers=headers).json()["school"]["setup_done"] is True
    )


def test_setup_routes_are_closed_while_read_only(
    db, client, school, school_admin, plan
):
    _, headers = school_admin
    put_on(db, school, plan, state=AccountState.read_only)
    r = client.post("/tenants/my/setup/done", headers=headers, json={})
    assert r.status_code == 403
    assert r.json()["code"] == "school_read_only"
    assert client.get("/tenants/my", headers=headers).status_code == 200


def test_signed_up_admin_password_is_theirs(db, anon, signup_open):
    """The password typed at sign-up signs in later (not the test default)."""
    started = _start(anon)
    anon.post(
        "/tenants/public/signup/verify",
        json={
            "signup_id": started["signup_id"],
            "code": _code(db, started["signup_id"]),
        },
    )
    from core.security import verify_password

    db.expire_all()
    user = db.query(User).filter(User.email == started["email"]).one()
    assert verify_password(PASSWORD, user.password)
    assert not verify_password(TEST_PASSWORD, user.password)
