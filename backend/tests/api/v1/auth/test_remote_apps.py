"""Apps available from home (auth/remote_access.py).

A user with an IP list signs in only from it, as before — unless they also
have `remote_apps`: then they may sign in from anywhere, and outside the list
only those apps answer. Checked on every request, not only at sign-in.
"""

import uuid

import pytest

from api.v1.auth.audit import AuthEvent, EventType
from api.v1.auth.remote_access import OFFICE_ONLY_CODE
from api.v1.users.models import User
from tests.helpers.users import TEST_PASSWORD, bearer, create_verified_user

OFFICE = "203.0.113.5"
HOME = "198.51.100.7"


def _at(ip: str, headers: dict | None = None) -> dict:
    return {**(headers or {}), "X-Forwarded-For": ip}


@pytest.fixture
def make_user(db, seeded_company):
    """An admin (so app rights never get in the way; the network check
    applies to administrators too) with the given IP list and home apps."""

    def make(allowed_ips=None, remote_apps=None) -> User:
        return create_verified_user(
            db,
            company_id=seeded_company.id,
            is_admin=True,
            allowed_ips=allowed_ips,
            remote_apps=remote_apps,
        )

    return make


def _refused(resp) -> bool:
    return resp.status_code == 403 and resp.json().get("code") == OFFICE_ONLY_CODE


class TestRequestsFromHome:
    def test_no_ip_list_reaches_every_app_from_anywhere(self, client, make_user):
        user = make_user()
        resp = client.get("/partners/", headers=_at(HOME, bearer(user.email, user.id)))
        assert resp.status_code == 200, resp.text

    def test_ip_list_with_home_apps_reaches_only_those_from_home(
        self, client, make_user
    ):
        user = make_user([OFFICE], ["calendar"])
        auth = bearer(user.email, user.id)

        assert (
            client.get("/calendar/my-invitations", headers=_at(HOME, auth)).status_code
            == 200
        )
        assert _refused(client.get("/partners/", headers=_at(HOME, auth)))

    def test_everything_still_works_at_the_office(self, client, make_user):
        user = make_user([OFFICE], ["calendar"])
        auth = bearer(user.email, user.id)

        assert client.get("/partners/", headers=_at(OFFICE, auth)).status_code == 200
        assert (
            client.get(
                "/calendar/my-invitations", headers=_at(OFFICE, auth)
            ).status_code
            == 200
        )

    def test_a_cidr_range_counts_as_the_office(self, client, make_user):
        user = make_user(["203.0.113.0/24"], ["calendar"])
        auth = bearer(user.email, user.id)
        resp = client.get("/partners/", headers=_at("203.0.113.200", auth))
        assert resp.status_code == 200, resp.text

    def test_a_session_from_the_office_is_limited_once_at_home(self, client, make_user):
        """The check is per request: leaving the office limits the same
        session at its next request, no new sign-in needed."""
        user = make_user([OFFICE], ["calendar"])
        auth = bearer(user.email, user.id)

        assert client.get("/partners/", headers=_at(OFFICE, auth)).status_code == 200
        assert _refused(client.get("/partners/", headers=_at(HOME, auth)))

    def test_the_page_frame_loads_from_home(self, client, make_user):
        """A refused /users/me signs the browser out, so it, the company's
        display settings and the auth routes are always open."""
        user = make_user([OFFICE], ["calendar"])
        auth = bearer(user.email, user.id)

        me = client.get("/users/me", headers=_at(HOME, auth))
        assert me.status_code == 200, me.text
        assert me.json()["off_network"] is True
        assert me.json()["remote_apps"] == ["calendar"]
        assert client.get("/company/", headers=_at(HOME, auth)).status_code == 200

    def test_users_me_says_on_network_at_the_office(self, client, make_user):
        user = make_user([OFFICE], ["calendar"])
        me = client.get("/users/me", headers=_at(OFFICE, bearer(user.email, user.id)))
        assert me.json()["off_network"] is False

    def test_users_me_never_off_network_without_a_list(self, client, make_user):
        user = make_user()
        me = client.get("/users/me", headers=_at(HOME, bearer(user.email, user.id)))
        assert me.json()["off_network"] is False

    def test_calendar_opens_facility_summaries_and_the_directory(
        self, client, make_user
    ):
        """Calendar's event popover reads Facility's summaries and its
        attendee picker reads the user directory; the rest of Facility stays
        office-only."""
        user = make_user([OFFICE], ["calendar"])
        auth = bearer(user.email, user.id)
        missing = uuid.uuid4()

        for path in (
            f"/facility/reservations/{missing}/summary",
            f"/facility/tasks/{missing}/summary",
            f"/facility/child-tasks/{missing}/summary",
            "/users/directory",
        ):
            resp = client.get(path, headers=_at(HOME, auth))
            assert not _refused(resp), path
        assert _refused(
            client.get(f"/facility/reservations/{missing}", headers=_at(HOME, auth))
        )

    def test_routes_opened_for_calendar_stay_closed_for_synapse_alone(
        self, client, make_user
    ):
        user = make_user([OFFICE], ["synapse"])
        auth = bearer(user.email, user.id)

        assert _refused(client.get("/users/directory", headers=_at(HOME, auth)))
        assert _refused(client.get("/calendar/my-invitations", headers=_at(HOME, auth)))
        assert (
            client.get("/synapse/channels", headers=_at(HOME, auth)).status_code == 200
        )

    def test_synapse_from_home_brings_its_calls(self, client, make_user):
        """The Call buttons are in Synapse; the calls API is its own module
        (voice_calls) and comes with Synapse, writes included."""
        synapse_user = make_user([OFFICE], ["synapse"])
        calendar_user = make_user([OFFICE], ["calendar"])

        assert (
            client.get(
                "/voice_calls/ice",
                headers=_at(HOME, bearer(synapse_user.email, synapse_user.id)),
            ).status_code
            == 200
        )
        assert _refused(
            client.get(
                "/voice_calls/ice",
                headers=_at(HOME, bearer(calendar_user.email, calendar_user.id)),
            )
        )

    def test_the_event_stream_token_in_the_url_is_checked(self, client, make_user):
        """EventSource can't send headers, so Synapse's stream takes the
        token as ?token=; the check reads it there too."""
        user = make_user([OFFICE], ["calendar"])
        token = bearer(user.email, user.id)["Authorization"].split(" ", 1)[1]
        resp = client.get(f"/synapse/events/stream?token={token}", headers=_at(HOME))
        assert _refused(resp)

    def test_no_token_is_left_to_the_routes_own_auth(self, client):
        resp = client.get("/partners/", headers=_at(HOME))
        assert resp.status_code == 401


def _password_login(client, user: User, ip: str, cookies=None):
    client.cookies.clear()
    return client.post(
        "/auth/token",
        data={"username": user.email, "password": TEST_PASSWORD},
        headers=_at(ip),
        cookies=cookies,
    )


class TestSignInFromHome:
    def test_ip_list_without_home_apps_still_cannot_sign_in_from_home(
        self, client, make_user
    ):
        user = make_user([OFFICE])
        resp = _password_login(client, user, HOME)
        assert resp.status_code == 403, resp.text

    def test_home_apps_let_the_user_sign_in_from_home(self, client, db, make_user):
        user = make_user([OFFICE], ["calendar", "synapse"])
        resp = _password_login(client, user, HOME)
        assert resp.status_code == 200, resp.text

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id,
                AuthEvent.event_type == EventType.login_success,
            )
            .one()
        )
        assert event.detail["off_network"] is True
        assert event.detail["remote_apps"] == ["calendar", "synapse"]

    def test_a_sign_in_at_the_office_is_not_marked_off_network(
        self, client, db, make_user
    ):
        user = make_user([OFFICE], ["calendar"])
        assert _password_login(client, user, OFFICE).status_code == 200
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == user.id,
                AuthEvent.event_type == EventType.login_success,
            )
            .one()
        )
        assert not (event.detail or {}).get("off_network")

    def test_a_trusted_browser_never_skips_the_code_from_home(
        self, client, db, make_user, otp_on, codes
    ):
        user = make_user([OFFICE], ["calendar"])

        # Trust this browser at the office.
        challenge = _password_login(client, user, OFFICE).json()["challenge_id"]
        confirmed = client.post(
            "/auth/confirm-2fa",
            json={"challenge_id": challenge, "otp": codes[-1], "trust_device": True},
            headers=_at(OFFICE),
        )
        assert confirmed.status_code == 200, confirmed.text
        trusted = {
            "kamilora_trusted_device": confirmed.cookies.get("kamilora_trusted_device")
        }

        at_office = _password_login(client, user, OFFICE, cookies=trusted)
        assert "access_token" in at_office.json()

        at_home = _password_login(client, user, HOME, cookies=trusted)
        assert at_home.status_code == 202, at_home.text
        assert "challenge_id" in at_home.json()
        assert "access_token" not in at_home.json()


@pytest.fixture
def admin_headers(make_user):
    admin = make_user()
    return bearer(admin.email, admin.id)


class TestSettingHomeApps:
    def test_admin_sets_home_apps_and_it_is_logged(
        self, client, db, admin_headers, make_user
    ):
        target = make_user([OFFICE])
        resp = client.patch(
            f"/users/{target.id}",
            json={"remote_apps": ["calendar", "synapse", "calendar"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["remote_apps"] == ["calendar", "synapse"]

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == target.id,
                AuthEvent.event_type == EventType.remote_apps_changed,
            )
            .one()
        )
        assert event.detail["labels"] == ["Calendar", "Synapse"]

    def test_home_apps_need_an_ip_list(self, client, admin_headers, make_user):
        target = make_user()
        resp = client.patch(
            f"/users/{target.id}",
            json={"remote_apps": ["calendar"]},
            headers=admin_headers,
        )
        assert resp.status_code == 422, resp.text
        assert "remote_apps" in resp.json()["details"]["fields"]

    def test_list_and_apps_can_be_set_together(self, client, admin_headers, make_user):
        target = make_user()
        resp = client.patch(
            f"/users/{target.id}",
            json={"allowed_ips": [OFFICE], "remote_apps": ["calendar"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["remote_apps"] == ["calendar"]

    def test_an_app_not_offered_for_home_is_refused(
        self, client, admin_headers, make_user
    ):
        target = make_user([OFFICE])
        resp = client.patch(
            f"/users/{target.id}",
            json={"remote_apps": ["veterinary"]},
            headers=admin_headers,
        )
        assert resp.status_code == 422, resp.text
        assert "remote_apps" in resp.json()["details"]["fields"]

    def test_clearing_the_ip_list_clears_the_home_apps(
        self, client, db, admin_headers, make_user
    ):
        target = make_user([OFFICE], ["calendar"])
        resp = client.patch(
            f"/users/{target.id}", json={"allowed_ips": []}, headers=admin_headers
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["remote_apps"] is None

        db.refresh(target)
        assert target.remote_apps is None
        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.user_id == target.id,
                AuthEvent.event_type == EventType.remote_apps_changed,
            )
            .one()
        )
        assert event.detail["reason"] == "allowed IP list cleared"

    def test_the_offered_apps_are_listed_for_the_form(self, client, admin_headers):
        resp = client.get("/users/remote-apps", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json() == [
            {"key": "calendar", "label": "Calendar"},
            {"key": "synapse", "label": "Synapse"},
        ]
