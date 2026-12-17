import pytest


class TestCreateUser:
    def test_non_admin_gets_403(self, client, auth_token):
        """Authenticated non-admin user cannot create a user."""
        resp = client.post(
            "/users/",
            json={"email": "someone@example.com"},
            headers={"Authorization": f"Bearer {auth_token}"},
        )
        assert resp.status_code == 403

    def test_admin_can_create_user(self, client, db, privileged_user, seeded_company):
        """Admin user can successfully create a new user via POST /users/."""
        import uuid

        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user.is_admin = True
        user.company_id = seeded_company.id
        db.commit()

        login = client.post(
            "/auth/token",
            data={
                "username": privileged_user["email"],
                "password": privileged_user["password"],
            },
        )
        token = login.json()["access_token"]

        email = f"created_{uuid.uuid4().hex[:6]}@example.com"
        resp = client.post(
            "/users/",
            json={"email": email, "full_name": "Test User"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["email"] == email
        assert data["active"] is False

    def test_admin_can_provision_user(
        self, client, db, privileged_user, seeded_company
    ):
        """Admin can create a user via POST /users/ with correct defaults."""
        import uuid

        from api.v1.users.models import User

        email = f"new_user_{uuid.uuid4().hex[:6]}@example.org"

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user.is_admin = True
        user.company_id = seeded_company.id
        db.commit()

        login = client.post(
            "/auth/token",
            data={
                "username": privileged_user["email"],
                "password": privileged_user["password"],
            },
        )
        token = login.json()["access_token"]

        resp = client.post(
            "/users/",
            json={"email": email, "full_name": ""},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201

        db.expire_all()
        new_user = db.query(User).filter(User.email == email).first()
        assert new_user is not None
        assert new_user.sso_only is not True
        assert new_user.password is not None
        assert new_user.active is False

    def test_duplicate_email_returns_400(
        self, client, db, privileged_user, seeded_company
    ):
        """Provisioning an existing email returns 400."""
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user.is_admin = True
        user.company_id = seeded_company.id
        db.commit()

        login = client.post(
            "/auth/token",
            data={
                "username": privileged_user["email"],
                "password": privileged_user["password"],
            },
        )
        token = login.json()["access_token"]

        resp = client.post(
            "/users/",
            json={"email": privileged_user["email"]},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400

    def test_unauthenticated_returns_401(self, client):
        resp = client.post(
            "/users/",
            json={"email": "someone@example.com"},
        )
        assert resp.status_code == 401


class TestGetMe:
    def test_authenticated(self, client, auth_headers, verified_user):
        response = client.get("/users/me", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == verified_user["email"]
        assert data["email_verified"] is True
        assert data["active"] is True

    def test_unauthenticated(self, client):
        response = client.get("/users/me")
        assert response.status_code == 401

    def test_invalid_token(self, client):
        response = client.get("/users/me", headers={"Authorization": "Bearer invalid"})
        assert response.status_code == 400


class TestListUsers:
    def test_authenticated_returns_paginated(
        self, client, privileged_auth_headers, privileged_user
    ):
        response = client.get("/users/all", headers=privileged_auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "total" in data
        assert data["total"] >= 1

    def test_unauthenticated(self, client):
        response = client.get("/users/all")
        assert response.status_code == 401


class TestListUsersScoping:
    """Tenant scoping (NAP-150) and the active-only filter (NAP-149).

    The filtering itself is asserted against the service rather than the
    endpoint: /users/all is paginated and the test database accumulates users
    from the whole session, so one page is not a reliable window onto the query —
    an "absent" email may simply be on page 4. The endpoint tests cover the
    wiring using `total`, which is page-independent.
    """

    @staticmethod
    def _tenant_with_users(db):
        """A fresh company holding one active and one deactivated user."""
        import uuid

        from api.v1.company.models import Company
        from api.v1.users.models import User

        company = Company(
            id=uuid.uuid4(), company_name=f"Tenant {uuid.uuid4().hex[:6]}"
        )
        db.add(company)
        db.flush()
        live = User(
            id=uuid.uuid4(),
            email=f"live-{uuid.uuid4().hex[:8]}@example.com",
            active=True,
            company_id=company.id,
        )
        dormant = User(
            id=uuid.uuid4(),
            email=f"dormant-{uuid.uuid4().hex[:8]}@example.com",
            active=False,
            company_id=company.id,
        )
        db.add_all([live, dormant])
        db.commit()
        return company, live, dormant

    def test_returns_only_the_callers_tenant(self, db):
        from api.v1.users.services import get_all_users

        company, live, dormant = self._tenant_with_users(db)
        _, outsider, _ = self._tenant_with_users(db)

        emails = {u.email for u in get_all_users(db, company_id=company.id)}
        assert emails == {live.email, dormant.email}
        assert outsider.email not in emails

    def test_active_only_drops_deactivated_users(self, db):
        from api.v1.users.services import get_all_users

        company, live, dormant = self._tenant_with_users(db)

        emails = {
            u.email for u in get_all_users(db, company_id=company.id, active_only=True)
        }
        # Not empty, and not the dormant one — the NAP-143 failure mode.
        assert emails == {live.email}

    def test_active_only_still_scopes_to_the_tenant(self, db):
        from api.v1.users.services import get_all_users

        company, live, _ = self._tenant_with_users(db)
        _, outsider, _ = self._tenant_with_users(db)

        emails = {
            u.email for u in get_all_users(db, company_id=company.id, active_only=True)
        }
        assert emails == {live.email}
        assert outsider.email not in emails

    def test_endpoint_defaults_to_unfiltered_and_honours_active_only(
        self, client, db, privileged_auth_headers, seeded_company
    ):
        import uuid

        from api.v1.users.models import User

        db.add(
            User(
                id=uuid.uuid4(),
                email=f"dormant-{uuid.uuid4().hex[:8]}@example.com",
                active=False,
                company_id=seeded_company.id,
            )
        )
        db.commit()

        unfiltered = client.get("/users/all", headers=privileged_auth_headers)
        filtered = client.get(
            "/users/all?active_only=true", headers=privileged_auth_headers
        )
        assert unfiltered.status_code == 200
        assert filtered.status_code == 200
        # The admin user-management screen needs deactivated accounts, so the
        # default stays unfiltered. The exact gap is not asserted: other tests
        # register users into this tenant and create_new_user leaves them
        # active=False, so there are more dormant accounts than the one above.
        assert filtered.json()["total"] < unfiltered.json()["total"]
        # ...and the picker is not left empty for a tenant with active users.
        assert filtered.json()["total"] >= 1

    def test_endpoint_ignores_users_in_other_tenants(
        self, client, db, privileged_auth_headers, seeded_company
    ):
        before = client.get("/users/all", headers=privileged_auth_headers)
        assert before.status_code == 200

        self._tenant_with_users(db)  # two users, a different company

        after = client.get("/users/all", headers=privileged_auth_headers)
        assert after.status_code == 200
        assert after.json()["total"] == before.json()["total"]

    def test_caller_without_a_company_is_refused(
        self, client, db, privileged_auth_headers, privileged_user
    ):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user.company_id = None
        db.commit()

        response = client.get("/users/all", headers=privileged_auth_headers)
        assert response.status_code == 403


class TestGetUserById:
    def test_authenticated(self, client, auth_headers, verified_user):
        # Get own user id from /me first
        me = client.get("/users/me", headers=auth_headers).json()
        user_id = me["id"]

        response = client.get(f"/users/{user_id}", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["id"] == user_id

    def test_not_found(self, client, auth_headers):
        response = client.get(
            "/users/00000000-0000-0000-0000-000000000000",
            headers=auth_headers,
        )
        assert response.status_code == 404

    def test_unauthenticated(self, client):
        response = client.get("/users/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 401


class TestChangePassword:
    def test_success(self, client, auth_headers, verified_user):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "NewSecurePass456!",
                "new_password_confirm": "NewSecurePass456!",
            },
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json()["message"] == "Password changed successfully"

    def test_wrong_current_password(self, client, auth_headers):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": "WrongCurrentPass!",
                "new_password": "NewSecurePass456!",
                "new_password_confirm": "NewSecurePass456!",
            },
            headers=auth_headers,
        )
        assert response.status_code == 400
        # Under its own field, so the form shows it there.
        assert response.json()["details"]["fields"] == {
            "current_password": "Current password is incorrect."
        }

    def test_password_confirm_mismatch(self, client, auth_headers, verified_user):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "NewSecurePass456!",
                "new_password_confirm": "DifferentPass456!",
            },
            headers=auth_headers,
        )
        assert response.status_code == 400

    def test_unauthenticated(self, client):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": "any",
                "new_password": "any",
                "new_password_confirm": "any",
            },
        )
        assert response.status_code == 401


class TestPasswordReset:
    def test_send_reset_email_known_user(self, client, verified_user):
        response = client.post(
            "/users/send-password-reset",
            json={
                "email": verified_user["email"],
            },
        )
        assert response.status_code == 200
        assert "message" in response.json()

    def test_send_reset_email_unknown_user(self, client):
        response = client.post(
            "/users/send-password-reset",
            json={
                "email": "nobody@example.com",
            },
        )
        assert response.status_code == 404


class TestDeleteUser:
    def test_delete_own_account(self, client, verified_user):
        # Login as the user to be deleted
        login = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": verified_user["password"],
            },
        )
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        me = client.get("/users/me", headers=headers).json()
        user_id = me["id"]

        response = client.delete(f"/users/delete/{user_id}", headers=headers)
        assert response.status_code == 200

        # Verify the user is gone
        check = client.get(f"/users/{user_id}", headers=headers)
        assert check.status_code in (404, 400)

    def test_unauthenticated(self, client):
        response = client.delete("/users/delete/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 401

    def test_delete_nonexistent_user(self, client, auth_headers):
        response = client.delete(
            "/users/delete/00000000-0000-0000-0000-000000000000",
            headers=auth_headers,
        )
        assert response.status_code == 404


class TestResetPassword:
    def test_reset_with_valid_token(self, client, db, verified_user):
        """Password reset via valid token in JSON body succeeds."""
        from core.security import generate_confirmation_token

        token = generate_confirmation_token(verified_user["email"])
        resp = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "ResetPass123!"},
        )
        assert resp.status_code == 200

        # Verify the new password works
        login = client.post(
            "/auth/token",
            data={
                "username": verified_user["email"],
                "password": "ResetPass123!",
            },
        )
        assert login.status_code == 200

    def test_reset_with_invalid_token(self, client):
        resp = client.post(
            "/users/reset-password",
            json={"token": "invalid-token", "new_password": "NewPass123!"},
        )
        assert resp.status_code == 400

    def test_reset_via_query_params_now_fails(self, client, verified_user):
        """Regression guard: old query-param style must no longer be accepted."""
        from core.security import generate_confirmation_token

        token = generate_confirmation_token(verified_user["email"])
        resp = client.post(
            f"/users/reset-password?token={token}&new_password=ResetPass123!"
        )
        # FastAPI returns 422 when required body fields are missing
        assert resp.status_code == 422


class TestResendActivation:
    def _create_pending_user(self, client, admin_auth_headers):
        """Admin-creates an inactive user and returns (user_id, email)."""
        import uuid

        email = f"pending_{uuid.uuid4().hex[:6]}@example.com"
        resp = client.post(
            "/users/",
            json={"email": email, "full_name": "Pending User"},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 201
        return resp.json()["id"], email

    def _expire_token_window(self, db, email):
        """Backdate activation_token_sent_at by 2 hours so the resend guard passes."""
        from datetime import UTC, datetime, timedelta

        from api.v1.users.models import User

        user = db.query(User).filter(User.email == email).first()
        user.activation_token_sent_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()

    def test_admin_can_resend_activation(self, client, db, admin_auth_headers):
        """Admin successfully resends activation email to a pending user."""
        user_id, email = self._create_pending_user(client, admin_auth_headers)
        self._expire_token_window(db, email)
        resp = client.post(
            f"/users/resend-activation/{user_id}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["message"] == "Activation email resent successfully"

    def test_password_hash_changes_on_resend(self, client, db, admin_auth_headers):
        """Resending generates a fresh temp password — the old hash must change."""
        from api.v1.users.models import User

        _, email = self._create_pending_user(client, admin_auth_headers)
        self._expire_token_window(db, email)
        user = db.query(User).filter(User.email == email).first()
        old_hash = user.password

        client.post(f"/users/resend-activation/{user.id}", headers=admin_auth_headers)

        db.refresh(user)
        assert user.password != old_hash

    def test_cannot_resend_to_already_active_user(
        self, client, db, admin_auth_headers, verified_user
    ):
        """Returns 400 when the target user is already active."""
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()
        resp = client.post(
            f"/users/resend-activation/{user.id}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 400

    def test_non_admin_gets_403(self, client, auth_headers):
        resp = client.post(
            "/users/resend-activation/00000000-0000-0000-0000-000000000001",
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_nonexistent_user_returns_404(self, client, admin_auth_headers):
        resp = client.post(
            "/users/resend-activation/00000000-0000-0000-0000-000000000000",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404

    def test_unauthenticated_returns_401(self, client):
        resp = client.post(
            "/users/resend-activation/00000000-0000-0000-0000-000000000000"
        )
        assert resp.status_code == 401

    def test_resend_within_expiry_window_returns_409(
        self, client, db, admin_auth_headers
    ):
        """Second resend within 1 hour of initial invitation returns 409."""
        user_id, _ = self._create_pending_user(client, admin_auth_headers)
        # Token was just set by create_new_user — immediate resend must be blocked.
        resp = client.post(
            f"/users/resend-activation/{user_id}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 409
        assert "valid activation link" in resp.json()["message"].lower()


class TestRequireAdmin:
    """Non-admin users must receive 403 on every require_admin-protected endpoint."""

    def test_list_users_non_admin_gets_403(self, client, auth_headers):
        resp = client.get("/users/all", headers=auth_headers)
        assert resp.status_code == 403

    def test_create_user_non_admin_gets_403(self, client, auth_headers):
        resp = client.post(
            "/users/",
            json={"email": "blocked@example.com"},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_add_to_groups_non_admin_gets_403(self, client, auth_headers):
        resp = client.patch(
            "/users/add-to-groups/00000000-0000-0000-0000-000000000001",
            json={"group_ids": ["00000000-0000-0000-0000-000000000001"]},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_remove_from_group_non_admin_gets_403(self, client, auth_headers):
        resp = client.patch(
            "/users/remove-from-group/00000000-0000-0000-0000-000000000001",
            json={"group_ids": ["00000000-0000-0000-0000-000000000001"]},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_set_groups_non_admin_gets_403(self, client, auth_headers):
        resp = client.patch(
            "/users/set-groups/00000000-0000-0000-0000-000000000001",
            json={"group_ids": []},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_update_user_non_admin_gets_403(self, client, auth_headers):
        resp = client.patch(
            "/users/00000000-0000-0000-0000-000000000001",
            json={"full_name": "Hacker"},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    def test_unlock_user_non_admin_gets_403(self, client, auth_headers):
        resp = client.post(
            "/users/unlock/00000000-0000-0000-0000-000000000001",
            headers=auth_headers,
        )
        assert resp.status_code == 403


class TestSetGroups:
    def test_admin_can_set_groups(
        self, client, db, admin_auth_headers, privileged_user
    ):
        from api.v1.security_groups.models import SecurityGroup
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        group = db.query(SecurityGroup).first()

        resp = client.patch(
            f"/users/set-groups/{user.id}",
            json={"group_ids": [str(group.id)]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert any(g["id"] == str(group.id) for g in data.get("groups", []))

    def test_unauthenticated(self, client):
        resp = client.patch(
            "/users/set-groups/00000000-0000-0000-0000-000000000000",
            json={"group_ids": []},
        )
        assert resp.status_code == 401


class TestUpdateUser:
    def test_admin_can_update_user(
        self, client, db, admin_auth_headers, privileged_user
    ):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        resp = client.patch(
            f"/users/{user.id}",
            json={"full_name": "Updated Name"},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["full_name"] == "Updated Name"

    def test_unauthenticated(self, client):
        resp = client.patch(
            "/users/00000000-0000-0000-0000-000000000000",
            json={"full_name": "x"},
        )
        assert resp.status_code == 401

    def test_not_found(self, client, admin_auth_headers):
        resp = client.patch(
            "/users/00000000-0000-0000-0000-000000000000",
            json={"full_name": "x"},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404


class TestUnlockUser:
    def test_admin_can_unlock_user(
        self, client, db, admin_auth_headers, privileged_user
    ):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user.failed_login_attempts = 5
        user.is_locked = True
        db.commit()

        resp = client.post(f"/users/unlock/{user.id}", headers=admin_auth_headers)
        assert resp.status_code == 200

        db.refresh(user)
        assert user.is_locked is False
        assert user.failed_login_attempts == 0

    def test_unauthenticated(self, client):
        resp = client.post("/users/unlock/00000000-0000-0000-0000-000000000000")
        assert resp.status_code == 401

    def test_not_found(self, client, admin_auth_headers):
        resp = client.post(
            "/users/unlock/00000000-0000-0000-0000-000000000000",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404


class TestUserGroups:
    def test_add_user_to_groups(self, client, db, admin_auth_headers, privileged_user):
        """Add a user to a security group."""
        from api.v1.security_groups.models import SecurityGroup
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        group = db.query(SecurityGroup).first()

        resp = client.patch(
            f"/users/add-to-groups/{user.id}",
            json={"group_ids": [str(group.id)]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200

    def test_add_to_nonexistent_group_returns_404(
        self, client, db, admin_auth_headers, privileged_user
    ):
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()

        resp = client.patch(
            f"/users/add-to-groups/{user.id}",
            json={"group_ids": ["00000000-0000-0000-0000-000000000000"]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404

    def test_add_to_groups_unauthenticated(self, client):
        resp = client.patch(
            "/users/add-to-groups/00000000-0000-0000-0000-000000000000",
            json={"group_ids": ["00000000-0000-0000-0000-000000000000"]},
        )
        assert resp.status_code == 401

    def test_remove_user_from_group(
        self, client, db, admin_auth_headers, privileged_user
    ):
        """Remove a user from a security group."""
        from api.v1.security_groups.models import SecurityGroup
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        group = db.query(SecurityGroup).first()

        # First add user to group
        client.patch(
            f"/users/add-to-groups/{user.id}",
            json={"group_ids": [str(group.id)]},
            headers=admin_auth_headers,
        )

        # Then remove
        resp = client.patch(
            f"/users/remove-from-group/{user.id}",
            json={"group_ids": [str(group.id)]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200

    def test_remove_from_group_unauthenticated(self, client):
        resp = client.patch(
            "/users/remove-from-group/00000000-0000-0000-0000-000000000000",
            json={"group_ids": ["00000000-0000-0000-0000-000000000000"]},
        )
        assert resp.status_code == 401


class TestUserAccessManager:
    """settings / "User Access Manager": may change OTHER users' groups in its own
    company, and nothing else — never itself, never Administrator or its own
    group, and none of the other require_admin user/group endpoints."""

    PASSWORD = "TestPassword123!"

    @staticmethod
    def _group(db, name, app_name, permissions):
        from uuid import uuid4

        from api.v1.security_groups.models import SecurityGroup

        group = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.name == name, SecurityGroup.app_name == app_name)
            .first()
        )
        if group is None:
            group = SecurityGroup(
                id=uuid4(), name=name, app_name=app_name, permissions=permissions
            )
            db.add(group)
            db.commit()
        return group

    def _user(self, client, db, company_id, groups=()):
        import uuid

        from api.v1.users.models import User
        from core.security import generate_otp

        email = f"uam_{uuid.uuid4().hex[:8]}@test.com"
        client.post("/auth/register", json={"email": email, "password": self.PASSWORD})
        user = db.query(User).filter(User.email == email).first()
        client.post(
            "/auth/verify-email",
            json={"email": email, "otp": generate_otp(user.secret)},
        )
        db.refresh(user)
        user.company_id = company_id
        user.groups = list(groups)
        db.commit()
        db.refresh(user)
        return user

    def _headers(self, client, user):
        resp = client.post(
            "/auth/token", data={"username": user.email, "password": self.PASSWORD}
        )
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    @pytest.fixture
    def manager_group(self, db):
        return self._group(db, "User Access Manager", "settings", "assign_groups,read")

    @pytest.fixture
    def admin_group(self, db):
        return self._group(db, "Administrator", "users", "create,delete,read,update")

    @pytest.fixture
    def plain_group(self, db):
        import uuid

        return self._group(db, f"Plain {uuid.uuid4().hex[:6]}", "inventory", "read")

    @pytest.fixture
    def manager(self, client, db, seeded_company, manager_group):
        return self._user(client, db, seeded_company.id, [manager_group])

    @pytest.fixture
    def manager_headers(self, client, manager):
        return self._headers(client, manager)

    @pytest.fixture
    def target(self, client, db, seeded_company):
        return self._user(client, db, seeded_company.id)

    def _set(self, client, headers, user, groups):
        return client.patch(
            f"/users/set-groups/{user.id}",
            json={"group_ids": [str(g.id) for g in groups]},
            headers=headers,
        )

    # ── allowed ──────────────────────────────────────────────────────────

    def test_can_list_users(self, client, manager_headers):
        resp = client.get("/users/all", headers=manager_headers)
        assert resp.status_code == 200

    def test_can_assign_ordinary_groups(
        self, client, db, manager_headers, target, plain_group
    ):
        resp = self._set(client, manager_headers, target, [plain_group])
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # The grant itself, plus whatever the module hands out as companions
        # (security_groups/services.py) — never any other grant.
        granted = {g["id"] for g in body["groups"]} - set(body["companion_group_ids"])
        assert granted == {str(plain_group.id)}

        resp = self._set(client, manager_headers, target, [])
        assert resp.status_code == 200
        assert resp.json()["groups"] == []

    def test_existing_admin_keeps_admin_when_other_groups_change(
        self, client, db, seeded_company, manager_headers, admin_group, plain_group
    ):
        target = self._user(client, db, seeded_company.id, [admin_group])
        target.is_admin = True
        db.commit()

        resp = self._set(client, manager_headers, target, [admin_group, plain_group])
        assert resp.status_code == 200, resp.text
        db.refresh(target)
        assert target.is_admin is True
        assert {g.id for g in target.groups} == {admin_group.id, plain_group.id}

    # ── refused ──────────────────────────────────────────────────────────

    def test_cannot_change_own_groups(
        self, client, manager, manager_headers, manager_group, plain_group
    ):
        resp = self._set(client, manager_headers, manager, [manager_group, plain_group])
        assert resp.status_code == 403

    def test_cannot_grant_administrator(
        self, client, db, manager_headers, target, admin_group
    ):
        resp = self._set(client, manager_headers, target, [admin_group])
        assert resp.status_code == 403
        db.refresh(target)
        assert target.is_admin is False
        assert target.groups == []

    def test_cannot_revoke_administrator(
        self, client, db, seeded_company, manager_headers, admin_group
    ):
        target = self._user(client, db, seeded_company.id, [admin_group])
        target.is_admin = True
        db.commit()

        resp = self._set(client, manager_headers, target, [])
        assert resp.status_code == 403
        db.refresh(target)
        assert target.is_admin is True

    def test_cannot_grant_user_access_manager(
        self, client, manager_headers, target, manager_group
    ):
        resp = self._set(client, manager_headers, target, [manager_group])
        assert resp.status_code == 403

    def test_cannot_revoke_user_access_manager(
        self, client, db, seeded_company, manager_headers, manager_group
    ):
        other = self._user(client, db, seeded_company.id, [manager_group])
        resp = self._set(client, manager_headers, other, [])
        assert resp.status_code == 403

    def test_cannot_touch_user_in_another_company(
        self, client, db, manager_headers, plain_group
    ):
        import uuid

        from api.v1.company.models import Company

        foreign = Company(
            id=uuid.uuid4(), company_name=f"Foreign {uuid.uuid4().hex[:6]}"
        )
        db.add(foreign)
        db.commit()
        outsider = self._user(client, db, foreign.id)

        resp = self._set(client, manager_headers, outsider, [plain_group])
        assert resp.status_code == 404
        db.refresh(outsider)
        assert outsider.groups == []

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("post", "/users/", {"email": "uam_blocked@example.com"}),
            ("patch", "/users/{id}", {"full_name": "Renamed"}),
            ("post", "/users/unlock/{id}", None),
            ("post", "/users/resend-activation/{id}", None),
            ("delete", "/users/delete/{id}", None),
            ("patch", "/users/add-to-groups/{id}", {"group_ids": []}),
            ("patch", "/users/remove-from-group/{id}", {"group_ids": []}),
            ("post", "/security_groups/groups", {"name": "X", "app_name": "x"}),
            ("patch", "/security_groups/groups/{gid}", {"name": "Renamed"}),
            ("delete", "/security_groups/groups/{gid}", None),
        ],
    )
    def test_other_admin_endpoints_still_forbidden(
        self, client, manager_headers, target, plain_group, method, path, body
    ):
        url = path.format(id=target.id, gid=plain_group.id)
        kwargs = {"headers": manager_headers}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(url, **kwargs)
        assert resp.status_code == 403, (url, resp.status_code, resp.text)


class TestUserSupport:
    """settings / "User Support": opens Settings → Users to send a password
    reset or resend an invitation, and nothing else — a resend only to a user
    in its own company, and no group or account changes at all."""

    helper = TestUserAccessManager()

    @pytest.fixture
    def support_group(self, db):
        return self.helper._group(
            db, "User Support", "settings", "read,resend_invitations,reset_passwords"
        )

    def _support_headers(self, client, db, company_id, support_group):
        support = self.helper._user(client, db, company_id, [support_group])
        return self.helper._headers(client, support)

    def _pending(self, client, db, admin_auth_headers):
        """An invited user who never activated, past the 1-hour resend window."""
        from datetime import UTC, datetime, timedelta

        from api.v1.users.models import User

        user_id, email = TestResendActivation()._create_pending_user(
            client, admin_auth_headers
        )
        user = db.query(User).filter(User.email == email).one()
        user.activation_token_sent_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        return user

    def test_can_list_users(self, client, db, seeded_company, support_group):
        headers = self._support_headers(client, db, seeded_company.id, support_group)
        assert client.get("/users/all", headers=headers).status_code == 200

    def test_can_resend_an_invitation_in_its_own_company(
        self, client, db, admin_auth_headers, support_group
    ):
        pending = self._pending(client, db, admin_auth_headers)
        headers = self._support_headers(client, db, pending.company_id, support_group)

        resp = client.post(f"/users/resend-activation/{pending.id}", headers=headers)

        assert resp.status_code == 200, resp.text

    def test_cannot_resend_to_another_company(
        self, client, db, admin_auth_headers, support_group
    ):
        import uuid

        from api.v1.company.models import Company

        pending = self._pending(client, db, admin_auth_headers)
        foreign = Company(
            id=uuid.uuid4(), company_name=f"Foreign {uuid.uuid4().hex[:6]}"
        )
        db.add(foreign)
        db.commit()
        headers = self._support_headers(client, db, foreign.id, support_group)

        resp = client.post(f"/users/resend-activation/{pending.id}", headers=headers)

        assert resp.status_code == 404

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("post", "/users/", {"email": "support_blocked@example.com"}),
            ("patch", "/users/{id}", {"full_name": "Renamed"}),
            ("patch", "/users/set-groups/{id}", {"group_ids": []}),
            ("post", "/users/unlock/{id}", None),
            ("delete", "/users/delete/{id}", None),
            ("patch", "/users/add-to-groups/{id}", {"group_ids": []}),
            ("patch", "/users/remove-from-group/{id}", {"group_ids": []}),
            ("get", "/users/remote-apps", None),
            ("get", "/security_groups/catalog", None),
            ("post", "/security_groups/groups", {"name": "X", "app_name": "x"}),
        ],
    )
    def test_everything_else_is_forbidden(
        self, client, db, seeded_company, support_group, method, path, body
    ):
        target = self.helper._user(client, db, seeded_company.id)
        headers = self._support_headers(client, db, seeded_company.id, support_group)
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(path.format(id=target.id), **kwargs)
        assert resp.status_code == 403, (path, resp.status_code, resp.text)


class TestAdministratorGroupMatching:
    def test_same_name_other_app_does_not_grant_admin(
        self, client, db, admin_auth_headers, seeded_company
    ):
        """Only users/Administrator mirrors is_admin — a look-alike group named
        "Administrator" in another app must not promote anyone."""
        import uuid

        from api.v1.security_groups.models import SecurityGroup

        helper = TestUserAccessManager()
        lookalike = SecurityGroup(
            id=uuid.uuid4(),
            name="Administrator",
            app_name=f"lookalike_{uuid.uuid4().hex[:6]}",
            permissions="read",
        )
        db.add(lookalike)
        db.commit()
        target = helper._user(client, db, seeded_company.id)

        resp = client.patch(
            f"/users/set-groups/{target.id}",
            json={"group_ids": [str(lookalike.id)]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        db.refresh(target)
        assert target.is_admin is False
