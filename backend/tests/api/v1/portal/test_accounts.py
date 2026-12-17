"""Family accounts: inviting, accepting the emailed link, resending,
switching off and on, deleting, the lists, and the guard that keeps a portal
sign-in out of every staff screen."""

import uuid
from datetime import UTC, datetime, timedelta

from api.v1.auth.models import RefreshToken
from api.v1.users.models import User

from .conftest import (
    PASSWORD,
    P,
    accept,
    family_headers,
    guardian,
    invite_parent,
    last_token,
    partner_id,
    pget,
    ppost,
    thread,
)


def _user(db, email):
    db.expire_all()
    return db.query(User).filter(User.email == email).one()


# ── Inviting and accepting ────────────────────────────────────────────────────


def test_invite_then_accept_signs_the_guardian_in(
    client, db, ptl_manager, admin, world, sent
):
    out = invite_parent(client, ptl_manager["headers"], world, "Kofi")
    assert out["state"] == "invited"
    mail = sent.call_args_list[-1].kwargs
    assert mail["to"] == world["emails"]["Kofi"]
    assert "Kofi" in mail["html_body"], "the email names the child"
    user = _user(db, world["emails"]["Kofi"])
    assert user.portal_kind.value == "guardian" and not user.active
    assert user.groups == [], "a portal account holds no security groups"

    token = last_token(sent, world["emails"]["Kofi"])
    info = ppost(client, {}, "/public/welcome/check", {"token": token})
    assert info["email"] == world["emails"]["Kofi"] and info["kind"] == "guardian"

    r = client.post(
        f"{P}/public/welcome",
        json={"token": token, "password": "short", "password_confirm": "short"},
    )
    assert r.status_code == 422 and "password" in r.text.lower()
    r = client.post(
        f"{P}/public/welcome",
        json={"token": token, "password": PASSWORD, "password_confirm": PASSWORD + "x"},
    )
    assert r.status_code == 422 and "don't match" in r.text

    h = family_headers(client, token)
    me = client.get("/users/me", headers=h).json()
    assert me["portal_kind"] == "guardian"
    pme = pget(client, h, "/me")
    assert [c["name"] for c in pme["children"]] == ["Kofi Mensah"]
    assert pme["children"][0]["sees_fees"] is True

    # The link works once.
    accept(client, token, status=400)
    # The normal sign-in works with the chosen password.
    r = client.post(
        "/auth/token", data={"username": world["emails"]["Kofi"], "password": PASSWORD}
    )
    assert r.status_code in (200, 202), r.text

    notes = thread(client, admin["headers"], "partners", partner_id(world, "Kofi"))
    assert f"Portal: invited ({world['emails']['Kofi']})." in notes
    assert "Portal: account set up by the family." in notes


def test_resend_replaces_the_link_and_waits_an_hour(
    client, db, ptl_manager, world, sent
):
    h = ptl_manager["headers"]
    out = invite_parent(client, h, world, "Kofi")
    first = last_token(sent, world["emails"]["Kofi"])
    r = client.post(f"{P}/accounts/{out['user_id']}/resend", headers=h)
    assert r.status_code == 409 and "less than an hour" in r.text

    user = _user(db, world["emails"]["Kofi"])
    user.activation_token_sent_at = datetime.now(UTC) - timedelta(hours=2)
    db.commit()
    ppost(client, h, f"/accounts/{out['user_id']}/resend")
    second = last_token(sent, world["emails"]["Kofi"])
    assert second != first
    r = client.post(f"{P}/public/welcome/check", json={"token": first})
    assert r.status_code == 400 and "newer invitation" in r.text
    accept(client, second)


def test_an_expired_invitation_says_so(client, db, ptl_manager, world, sent):
    h = ptl_manager["headers"]
    out = invite_parent(client, h, world, "Kofi")
    user = _user(db, world["emails"]["Kofi"])
    user.activation_token_sent_at = datetime.now(UTC) - timedelta(days=8)
    db.commit()
    row = next(
        a for a in pget(client, h, "/accounts")["items"] if a["id"] == out["user_id"]
    )
    assert row["state"] == "expired"
    # Resend is allowed straight away for an expired one.
    ppost(client, h, f"/accounts/{out['user_id']}/resend")


def test_cannot_invite_without_email_or_twice(client, ptl_manager, world):
    h = ptl_manager["headers"]
    r = invite_parent(client, h, world, "Yaw", status=409)
    assert "Add an email address to Kojo Boateng" in r["message"]
    invite_parent(client, h, world, "Kofi")
    r = invite_parent(client, h, world, "Kofi", status=409)
    assert "already has a portal account" in r["message"]


def test_a_staff_address_links_their_staff_sign_in(
    client, db, ptl_manager, manager, world, school
):
    """A guardian who works at the school keeps one sign-in."""
    from api.v1.partners.models import Partner

    staff = db.query(User).filter(User.id == manager["id"]).one()
    partner = db.get(Partner, partner_id(world, "Ama"))
    partner.email = staff.email
    db.commit()
    out = invite_parent(client, ptl_manager["headers"], world, "Ama")
    assert out["state"] == "staff"
    pme = pget(client, manager["headers"], "/me")
    assert pme["kind"] == "staff"
    assert [c["name"] for c in pme["children"]] == ["Ama Owusu"]
    # Staff are not limited by the portal guard.
    assert client.get("/school/students", headers=manager["headers"]).status_code == 200


def test_an_address_used_elsewhere_is_refused(client, db, ptl_manager, world):
    from api.v1.company.models import Company
    from api.v1.partners.models import Partner
    from tests.helpers.users import create_verified_user

    other = Company(company_name="Other school")
    db.add(other)
    db.commit()
    elsewhere = f"elsewhere.{world['emails']['Kofi']}"
    create_verified_user(db, email=elsewhere, company_id=other.id)
    partner = db.get(Partner, partner_id(world, "Kofi"))
    partner.email = elsewhere.upper()
    db.commit()
    r = invite_parent(client, ptl_manager["headers"], world, "Kofi", status=409)
    assert "another organisation" in r["message"]


def test_invite_a_student(client, db, ptl_manager, manager, world, sent):
    kofi = world["kids"]["Kofi"]
    kofi_email = "kofi." + world["emails"]["Kofi"]
    r = client.post(
        f"{P}/accounts/invite",
        headers=ptl_manager["headers"],
        json={"student_id": kofi["id"]},
    )
    assert r.status_code == 409 and "Add an email address" in r.text
    r = client.patch(
        f"/school/students/{kofi['id']}",
        headers=manager["headers"],
        json={"email": kofi_email},
    )
    assert r.status_code == 200, r.text
    ppost(
        client, ptl_manager["headers"], "/accounts/invite", {"student_id": kofi["id"]}
    )
    h = family_headers(client, last_token(sent, kofi_email))
    pme = pget(client, h, "/me")
    assert pme["kind"] == "student"
    assert pme["children"][0]["is_self"] and not pme["children"][0]["sees_fees"]
    assert f"Portal: invited ({kofi_email})." in thread(
        client, manager["headers"], "sch_students", kofi["id"]
    )


# ── Switching off and on, deleting ────────────────────────────────────────────


def test_switch_off_ends_sessions_at_once(client, db, ptl_manager, world, kwame):
    h = ptl_manager["headers"]
    user = _user(db, world["emails"]["Kofi"])
    assert client.get(f"{P}/me", headers=kwame).status_code == 200
    out = ppost(client, h, f"/accounts/{user.id}/switch-off")
    assert out["state"] == "off"
    r = client.get(f"{P}/me", headers=kwame)
    assert r.status_code == 403 and r.json()["code"] == "account_inactive"
    db.expire_all()
    live = (
        db.query(RefreshToken)
        .filter(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False))
        .count()
    )
    assert live == 0
    r = client.post(
        "/auth/token", data={"username": world["emails"]["Kofi"], "password": PASSWORD}
    )
    assert r.status_code == 400

    ppost(client, h, f"/accounts/{user.id}/switch-off", status=409)
    out = ppost(client, h, f"/accounts/{user.id}/switch-on")
    assert out["state"] == "active", "they had set a password, so they're back"


def test_switch_on_an_unaccepted_account_needs_a_new_invitation(
    client, ptl_manager, world
):
    h = ptl_manager["headers"]
    out = invite_parent(client, h, world, "Kofi")
    ppost(client, h, f"/accounts/{out['user_id']}/switch-off")
    back = ppost(client, h, f"/accounts/{out['user_id']}/switch-on")
    assert back["state"] == "invited" and "resend" in back["message"]


def test_bulk_delete_frees_the_contact_for_a_new_invitation(
    client, db, ptl_manager, manager, world
):
    h = ptl_manager["headers"]
    out = invite_parent(client, h, world, "Kofi")
    res = ppost(
        client, h, "/accounts/bulk-delete", {"ids": [out["user_id"], manager["id"]]}
    )
    assert res["done"] == 1 and "staff sign-in" in res["skipped"][0]
    db.expire_all()
    assert db.get(User, out["user_id"]) is None
    invite_parent(client, h, world, "Kofi")


# ── Lists and the student panel ───────────────────────────────────────────────


def test_list_search_filters_and_sort(client, ptl_manager, world, kwame):
    h = ptl_manager["headers"]
    invite_parent(client, h, world, "Ama")
    rows = pget(client, h, "/accounts", sort="name")["items"]
    assert [r["name"] for r in rows] == ["Efua Owusu", "Kwame Mensah"]
    assert rows[1]["students"][0]["name"] == "Kofi Mensah"
    assert [r["name"] for r in pget(client, h, "/accounts", sort="-name")["items"]] == [
        "Kwame Mensah",
        "Efua Owusu",
    ]
    assert [
        r["name"] for r in pget(client, h, "/accounts", state="active")["items"]
    ] == ["Kwame Mensah"]
    assert [
        r["name"] for r in pget(client, h, "/accounts", state="invited")["items"]
    ] == ["Efua Owusu"]
    assert pget(client, h, "/accounts", q="efua")["total"] == 1
    assert pget(client, h, "/accounts", q="%")["total"] == 0
    assert pget(client, h, "/accounts", kind="student")["total"] == 0


def test_student_access_panel(client, ptl_viewer, ptl_manager, manager, world, kwame):
    kofi = world["kids"]["Kofi"]
    guardian(client, manager["headers"], kofi["id"], "Akua Mensah")
    panel = pget(client, ptl_viewer["headers"], f"/students/{kofi['id']}/access")
    assert panel["student"]["state"] == "none"
    assert "Add an email address" in panel["student"]["cannot_invite"]
    states = {g["name"]: (g["state"], g["cannot_invite"]) for g in panel["guardians"]}
    assert states["Kwame Mensah"] == ("active", None)
    assert states["Akua Mensah"][0] == "none" and "email" in states["Akua Mensah"][1]


def test_portal_accounts_are_not_staff(client, ptl_manager, world, kwame, db, school):
    """Not in Settings → Users or any picker, and can't be given groups."""
    from api.v1.security_groups.models import SecurityGroup
    from tests.helpers.users import bearer_for_email, create_verified_user

    admin_email = f"ptl_admin_{uuid.uuid4().hex[:6]}@example.com"
    admin = create_verified_user(db, email=admin_email, company_id=school.id)
    admin.is_admin = True
    db.commit()
    ah = bearer_for_email(admin_email)
    r = client.get("/users/all", headers=ah, params={"size": 100})
    emails = [u["email"] for u in r.json()["items"]]
    assert world["emails"]["Kofi"] not in emails
    directory = [u["email"] for u in client.get("/users/directory", headers=ah).json()]
    assert world["emails"]["Kofi"] not in directory
    user = _user(db, world["emails"]["Kofi"])
    group = (
        db.query(SecurityGroup).filter(SecurityGroup.name == "School Viewer").first()
    )
    r = client.patch(
        f"/users/set-groups/{user.id}", headers=ah, json={"group_ids": [str(group.id)]}
    )
    assert r.status_code == 409 and "portal sign-in" in r.text


# ── Bulk invitations ──────────────────────────────────────────────────────────


def test_bulk_invite_previews_then_invites(client, ptl_manager, world, sent):
    h = ptl_manager["headers"]
    body = {"audience": "classes", "class_ids": [world["class_id"]], "dry_run": True}
    preview = ppost(client, h, "/accounts/bulk-invite", body)
    assert preview == {"invited": 2, "already": 0, "no_email": 1, "problems": []}
    assert not sent.called, "a preview sends nothing"
    done = ppost(client, h, "/accounts/bulk-invite", {**body, "dry_run": False})
    assert done["invited"] == 2
    again = ppost(client, h, "/accounts/bulk-invite", {**body, "dry_run": True})
    assert again["invited"] == 0 and again["already"] == 2


# ── Permissions and the guard ─────────────────────────────────────────────────


def test_staff_permissions(client, ptl_viewer, ptl_user, ptl_outsider, world):
    pid = partner_id(world, "Kofi")
    assert (
        client.get(f"{P}/accounts", headers=ptl_outsider["headers"]).status_code == 403
    )
    assert client.get(f"{P}/accounts", headers=ptl_viewer["headers"]).status_code == 200
    r = client.post(
        f"{P}/accounts/invite", headers=ptl_viewer["headers"], json={"partner_id": pid}
    )
    assert r.status_code == 403
    out = ppost(client, ptl_user["headers"], "/accounts/invite", {"partner_id": pid})
    r = client.post(
        f"{P}/accounts/{out['user_id']}/switch-off", headers=ptl_user["headers"]
    )
    assert r.status_code == 403, "switching off needs Portal Manager"


def test_a_portal_sign_in_reaches_only_the_portal(client, world, kwame):
    for path in (
        "/school/students",
        "/users/directory",
        "/fees/bills",
        "/partners/",
        "/synapse/channels",
        "/calendar/events",
    ):
        r = client.get(path, headers=kwame)
        assert r.status_code == 403, (path, r.status_code)
        assert r.json()["code"] == "portal_only", path
    # The portal's own staff screens still need a portal group.
    assert client.get(f"{P}/accounts", headers=kwame).status_code == 403
    for path in ("/users/me", "/company/", "/user_profiles/me", f"{P}/me"):
        assert client.get(path, headers=kwame).status_code == 200, path
