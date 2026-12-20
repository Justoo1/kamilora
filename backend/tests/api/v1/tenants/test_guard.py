"""Phase 15b: a school's state is enforced on every request (guard.py)."""

from __future__ import annotations

import pytest

from api.v1.tenants.guard import decide
from api.v1.tenants.models import AccountState

from .conftest import put_on


def _code(refusal):
    return None if refusal is None else refusal.detail["code"]


def _decide(**kw):
    values = dict(
        module_name="school",
        route_path="/school/students",
        method="GET",
        state=AccountState.active,
        is_family=False,
        is_support=False,
        support_on=False,
    )
    values.update(kw)
    return _code(decide(**values))


class TestDecide:
    @pytest.mark.parametrize("state", [AccountState.trial, AccountState.active])
    @pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
    def test_a_working_school_is_let_through(self, state, method):
        assert _decide(state=state, method=method) is None

    def test_read_only_reads_but_does_not_save(self):
        state = AccountState.read_only
        assert _decide(state=state, method="GET") is None
        assert _decide(state=state, method="HEAD") is None
        assert _decide(state=state, method="POST") == "school_read_only"
        assert _decide(state=state, method="DELETE") == "school_read_only"

    @pytest.mark.parametrize(
        "path",
        [
            "/users/change-password",
            "/users/me/pin",
            "/user_profiles/update",
            "/tenants/my",
            "/tenants/my/pay",
        ],
    )
    def test_read_only_staff_keep_their_own_account_and_subscription(self, path):
        assert (
            _decide(
                state=AccountState.read_only,
                method="POST",
                route_path=path,
                module_name=path.split("/")[1],
            )
            is None
        )

    def test_read_only_families_keep_working(self):
        assert (
            _decide(
                state=AccountState.read_only,
                method="POST",
                is_family=True,
                module_name="portal",
                route_path="/portal/my/payments",
            )
            is None
        )

    @pytest.mark.parametrize("state", [AccountState.off, AccountState.closed])
    def test_off_answers_nothing_but_the_essentials(self, state):
        assert _decide(state=state, method="GET") == "school_off"
        assert _decide(state=state, method="GET", is_family=True) == "school_off"
        assert _decide(state=state, route_path="/users/me", module_name="users") is None
        assert (
            _decide(state=state, route_path="/company/", module_name="company") is None
        )
        assert (
            _decide(
                state=state,
                method="POST",
                route_path="/tenants/my/export",
                module_name="tenants",
            )
            is None
        )
        assert _decide(state=state, method="POST", module_name="auth") is None

    def test_a_support_session_only_reads_and_only_while_allowed(self):
        assert _decide(is_support=True, support_on=True) is None
        assert (
            _decide(is_support=True, support_on=True, method="POST")
            == "support_read_only"
        )
        assert _decide(is_support=True, support_on=False) == "support_ended"
        # Even on the routes always open to staff.
        assert (
            _decide(
                is_support=True,
                support_on=True,
                method="POST",
                route_path="/tenants/my",
                module_name="tenants",
            )
            == "support_read_only"
        )


class TestOnRequests:
    def test_read_only_school(self, client, db, school, school_admin):
        _, headers = school_admin
        put_on(db, school, state=AccountState.read_only)

        assert client.get("/company/apps", headers=headers).status_code == 200
        me = client.get("/users/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["school"]["state"] == "read_only"
        assert me.json()["school"]["state_label"] == "Read-only"

        resp = client.patch("/company/update", data={"tagline": "x"}, headers=headers)
        assert resp.status_code == 403
        assert resp.json()["code"] == "school_read_only"

    def test_switched_off_school(self, client, db, school, school_admin):
        _, headers = school_admin
        put_on(db, school, state=AccountState.off)

        resp = client.get("/company/apps", headers=headers)
        assert resp.status_code == 403
        assert resp.json()["code"] == "school_off"
        assert client.get("/users/me", headers=headers).status_code == 200
        assert client.get("/company/", headers=headers).status_code == 200
        assert client.get("/tenants/my", headers=headers).status_code == 200

    def test_back_on_at_once(self, client, db, school, school_admin):
        _, headers = school_admin
        put_on(db, school, state=AccountState.off)
        assert client.get("/company/apps", headers=headers).status_code == 403
        put_on(db, school, state=AccountState.active)
        assert client.get("/company/apps", headers=headers).status_code == 200
