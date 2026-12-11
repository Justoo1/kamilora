"""Companion groups: one grant opens the whole module.

A module's ``COMPANION_GROUPS`` (permissions.py) are the read-only groups a
user gets along with any grant that opens the module. The rules under test:

- an administrator's grant brings the module's companions, module-wise;
- removing the trigger takes the companions away again;
- a companion an administrator took off by hand stays off (opt-out) until
  granted again by hand, and a group granted by hand is never pruned;
- companions never chain, platform defaults never trigger, admins get none;
- the startup backfill catches up and is idempotent;
- the session user says which groups are companions (no launcher card).
"""

import uuid

import pytest

from api.v1.security_groups.models import (
    CompanionGroupOptOut,
    SecurityGroup,
    UserGroup,
)
from api.v1.security_groups.services import (
    backfill_companion_group_memberships,
    sync_companion_groups,
)
from api.v1.users.models import User
from core.permissions import (
    collect_app_permissions,
    collect_companion_groups,
    validate_companion_groups,
)
from core.security import generate_otp

PASSWORD = "TestPassword123!"

HR_COMPANIONS = {
    ("hr_employees", "Employee User"),
    ("hr_departments", "Department User"),
    ("hr_configuration", "Configuration User"),
    ("hr_time_off", "Time Off User"),
}


def group(db, app_name, name) -> SecurityGroup:
    return (
        db.query(SecurityGroup)
        .filter(SecurityGroup.app_name == app_name, SecurityGroup.name == name)
        .one()
    )


def make_user(client, db, company_id, *, is_admin=False) -> User:
    email = f"companion_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": PASSWORD})
    user = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email", json={"email": email, "otp": generate_otp(user.secret)}
    )
    db.refresh(user)
    user.company_id = company_id
    user.is_admin = is_admin
    db.commit()
    return user


def login(client, user) -> dict:
    resp = client.post(
        "/auth/token", data={"username": user.email, "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def memberships(db, user) -> dict[tuple[str, str], str | None]:
    """{(app_name, group_name): granted_via} for every group the user holds."""
    db.expire_all()
    rows = (
        db.query(UserGroup, SecurityGroup)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(UserGroup.user_id == user.id)
        .all()
    )
    return {(g.app_name, g.name): m.granted_via for m, g in rows}


def opt_outs(db, user) -> set[uuid.UUID]:
    db.expire_all()
    return {
        gid
        for (gid,) in db.query(CompanionGroupOptOut.group_id).filter(
            CompanionGroupOptOut.user_id == user.id
        )
    }


def add_groups(client, headers, user, *groups):
    return client.patch(
        f"/users/add-to-groups/{user.id}",
        json={"group_ids": [str(g.id) for g in groups]},
        headers=headers,
    )


def set_groups(client, headers, user, groups):
    return client.patch(
        f"/users/set-groups/{user.id}",
        json={"group_ids": [str(g.id) for g in groups]},
        headers=headers,
    )


def remove_groups(client, headers, user, *groups):
    return client.patch(
        f"/users/remove-from-group/{user.id}",
        json={"group_ids": [str(g.id) for g in groups]},
        headers=headers,
    )


@pytest.fixture
def user(client, db, seeded_company):
    return make_user(client, db, seeded_company.id)


@pytest.fixture
def employee_manager(db):
    return group(db, "hr_employees", "Employee Manager")


@pytest.fixture
def department_user(db):
    return group(db, "hr_departments", "Department User")


class TestDeclarations:
    def test_every_declaration_is_valid(self):
        companions = collect_companion_groups()
        validate_companion_groups(collect_app_permissions(), companions)
        assert "hr" in companions
        assert set(companions["hr"]["grants"]) == HR_COMPANIONS
        # The training apps do not open the module (a Trainee stays narrow).
        assert "hr_training" not in companions["hr"]["opens_with"]
        assert "hr_employees" in companions["hr"]["opens_with"]

    def test_opens_with_defaults_to_the_modules_own_apps(self):
        companions = collect_companion_groups()
        assert companions["crm"]["opens_with"] == {"crm"}

    def test_a_companion_must_be_read_only(self):
        perms = {"a": {"Admin": ["read", "delete"], "Viewer": ["read"]}}
        with pytest.raises(ValueError, match="read-only"):
            validate_companion_groups(
                perms, {"m": {"opens_with": {"a"}, "grants": [("a", "Admin")]}}
            )
        validate_companion_groups(
            perms, {"m": {"opens_with": {"a"}, "grants": [("a", "Viewer")]}}
        )

    def test_a_companion_must_exist(self):
        perms = {"a": {"Viewer": ["read"]}}
        with pytest.raises(ValueError, match="not a declared group"):
            validate_companion_groups(
                perms, {"m": {"opens_with": {"a"}, "grants": [("a", "Nope")]}}
            )
        with pytest.raises(ValueError, match="unknown app"):
            validate_companion_groups(
                perms, {"m": {"opens_with": {"zzz"}, "grants": [("a", "Viewer")]}}
            )


class TestGrants:
    def test_a_grant_brings_the_modules_companions(
        self, client, db, admin_auth_headers, user, employee_manager
    ):
        resp = add_groups(client, admin_auth_headers, user, employee_manager)
        assert resp.status_code == 200, resp.text

        held = memberships(db, user)
        assert held[("hr_employees", "Employee Manager")] is None
        for key in HR_COMPANIONS:
            assert held[key] == "companion:hr", key
        # Payroll is not a companion, and nothing outside the module came along.
        assert ("hr_payroll", "Payroll User") not in held
        assert ("partners", "Contact User") not in held

    def test_the_session_user_marks_companions(
        self, client, db, admin_auth_headers, user, employee_manager, department_user
    ):
        add_groups(client, admin_auth_headers, user, employee_manager)
        me = client.get("/users/me", headers=login(client, user)).json()
        names = {g["name"] for g in me["groups"]}
        assert "Department User" in names
        companion_ids = set(me["companion_group_ids"])
        assert str(department_user.id) in companion_ids
        assert str(employee_manager.id) not in companion_ids

    def test_removing_the_trigger_removes_the_companions(
        self, client, db, admin_auth_headers, user, employee_manager
    ):
        add_groups(client, admin_auth_headers, user, employee_manager)
        keep = [g for g in user.groups if g.id != employee_manager.id]
        resp = set_groups(client, admin_auth_headers, user, keep)
        assert resp.status_code == 200, resp.text

        held = memberships(db, user)
        assert ("hr_employees", "Employee Manager") not in held
        assert not (HR_COMPANIONS & set(held))
        # Pruned because nothing implies them any more, not taken off by hand.
        assert opt_outs(db, user) == set()

    def test_a_companion_taken_off_by_hand_stays_off(
        self, client, db, admin_auth_headers, user, employee_manager, department_user
    ):
        add_groups(client, admin_auth_headers, user, employee_manager)
        keep = [g for g in user.groups if g.id != department_user.id]
        resp = set_groups(client, admin_auth_headers, user, keep)
        assert resp.status_code == 200, resp.text

        held = memberships(db, user)
        assert ("hr_departments", "Department User") not in held
        assert held[("hr_configuration", "Configuration User")] == "companion:hr"
        assert opt_outs(db, user) == {department_user.id}

        # Neither the startup backfill nor a later grant brings it back.
        backfill_companion_group_memberships(db)
        assert ("hr_departments", "Department User") not in memberships(db, user)
        add_groups(
            client, admin_auth_headers, user, group(db, "hr_time_off", "Time Off User")
        )
        assert ("hr_departments", "Department User") not in memberships(db, user)

        # Granting it by hand ends the opt-out, and it is then the
        # administrator's own grant.
        resp = add_groups(client, admin_auth_headers, user, department_user)
        assert resp.status_code == 200, resp.text
        assert memberships(db, user)[("hr_departments", "Department User")] is None
        assert opt_outs(db, user) == set()

    def test_the_remove_endpoint_also_opts_out(
        self, client, db, admin_auth_headers, user, employee_manager, department_user
    ):
        add_groups(client, admin_auth_headers, user, employee_manager)
        resp = remove_groups(client, admin_auth_headers, user, department_user)
        assert resp.status_code == 200, resp.text
        assert ("hr_departments", "Department User") not in memberships(db, user)
        assert opt_outs(db, user) == {department_user.id}
        backfill_companion_group_memberships(db)
        assert ("hr_departments", "Department User") not in memberships(db, user)

    def test_a_group_granted_by_hand_survives_its_trigger(
        self, client, db, admin_auth_headers, user
    ):
        # Contact User by hand, then CRM User, whose companions include that
        # same Contact User (plus Sales Viewer).
        contact_user = group(db, "partners", "Contact User")
        crm_user = group(db, "crm", "CRM User")
        add_groups(client, admin_auth_headers, user, contact_user)
        add_groups(client, admin_auth_headers, user, crm_user)
        held = memberships(db, user)
        assert held[("partners", "Contact User")] is None
        assert held[("sales", "Sales Viewer")] == "companion:crm"

        # Taking CRM away prunes Sales Viewer; the hand-granted Contact User
        # is not the sync's to touch.
        keep = [g for g in user.groups if g.id != crm_user.id]
        set_groups(client, admin_auth_headers, user, keep)
        held = memberships(db, user)
        assert held[("partners", "Contact User")] is None
        assert ("sales", "Sales Viewer") not in held

    def test_granting_a_held_companion_by_hand_makes_it_explicit(
        self, client, db, admin_auth_headers, user, employee_manager, department_user
    ):
        add_groups(client, admin_auth_headers, user, employee_manager)
        assert memberships(db, user)[("hr_departments", "Department User")] == (
            "companion:hr"
        )
        add_groups(client, admin_auth_headers, user, department_user)
        assert memberships(db, user)[("hr_departments", "Department User")] is None

    def test_companions_do_not_chain(self, client, db, admin_auth_headers, user):
        add_groups(client, admin_auth_headers, user, group(db, "crm", "CRM User"))
        held = memberships(db, user)
        assert held[("sales", "Sales Viewer")] == "companion:crm"
        # Sales' own companion, not CRM's.
        assert ("study_radar", "Guest") not in held

    def test_platform_defaults_do_not_trigger(self, db, user):
        held = memberships(db, user)
        assert held, "a new user holds the platform defaults"
        assert all(via == "default" for via in held.values())
        assert not any((via or "").startswith("companion:") for via in held.values())

    def test_administrators_get_none(
        self, client, db, admin_auth_headers, seeded_company, employee_manager
    ):
        admin = make_user(client, db, seeded_company.id, is_admin=True)
        add_groups(client, admin_auth_headers, admin, employee_manager)
        held = memberships(db, admin)
        assert ("hr_employees", "Employee Manager") in held
        assert not (HR_COMPANIONS & set(held))


class TestBackfill:
    def test_catches_up_a_seeded_grant_and_is_idempotent(
        self, db, user, employee_manager
    ):
        # A grant made outside the users service (a seed, a script): no
        # companions yet.
        db.add(UserGroup(user_id=user.id, group_id=employee_manager.id))
        db.commit()
        assert not (HR_COMPANIONS & set(memberships(db, user)))

        users_changed, added, removed = backfill_companion_group_memberships(db)
        assert users_changed >= 1
        assert added >= len(HR_COMPANIONS)
        held = memberships(db, user)
        for key in HR_COMPANIONS:
            assert held[key] == "companion:hr", key

        assert backfill_companion_group_memberships(db) == (0, 0, 0)

    def test_sync_drops_what_no_module_declares_any_more(
        self, db, user, employee_manager
    ):
        db.add(UserGroup(user_id=user.id, group_id=employee_manager.id))
        stale = group(db, "hr_payroll", "Payroll User")
        db.add(
            UserGroup(user_id=user.id, group_id=stale.id, granted_via="companion:hr")
        )
        db.commit()

        added, removed = sync_companion_groups(db, user)
        db.commit()
        assert {g.name for g in removed} == {"Payroll User"}
        assert {(g.app_name, g.name) for g in added} == HR_COMPANIONS
