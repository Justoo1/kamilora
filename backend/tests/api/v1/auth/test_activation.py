"""Tests for the admin-creates-user + account activation flow."""

from unittest.mock import patch

import pytest

from core.security import generate_activation_token, hash_password


class TestAdminCreateUser:
    def test_create_user_dispatches_activation_email(
        self, client, admin_auth_headers, fresh_email, mock_send_email_fn
    ):
        mock_send_email_fn.reset_mock()  # clear any calls from fixture setup
        response = client.post(
            "/users/",
            json={"email": fresh_email, "full_name": "Test User"},
            headers=admin_auth_headers,
        )
        assert response.status_code == 201, response.json()
        data = response.json()
        assert data["email"] == fresh_email
        assert data["active"] is False
        assert data["email_verified"] is False
        mock_send_email_fn.assert_called_once()
        call_args = mock_send_email_fn.call_args[0]
        assert call_args[0] == fresh_email
        assert "Activate" in call_args[1]

    def test_create_user_duplicate_email(
        self, client, admin_auth_headers, verified_user
    ):
        response = client.post(
            "/users/",
            json={"email": verified_user["email"], "full_name": "Dup"},
            headers=admin_auth_headers,
        )
        assert response.status_code == 400


class TestActivateAccount:
    @pytest.fixture
    def pending_user(self, client, db, fresh_email, admin_auth_headers):
        """Create an inactive user via admin endpoint and return the ORM object."""
        client.post(
            "/users/",
            json={"email": fresh_email, "full_name": "Pending User"},
            headers=admin_auth_headers,
        )
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == fresh_email).first()
        return user

    def test_activate_success(self, client, db, pending_user):
        token = generate_activation_token(pending_user.email)
        known_temp = "TempPass123!"
        pending_user.password = hash_password(known_temp)
        db.commit()

        response = client.post(
            "/auth/activate",
            json={
                "token": token,
                "temp_password": known_temp,
                "new_password": "NewSecurePass456!",
            },
        )
        assert response.status_code == 200
        assert response.json()["message"] == "Account activated. You can now log in."

        db.refresh(pending_user)
        assert pending_user.active is True
        assert pending_user.email_verified is True

    def test_activate_wrong_temp_password(self, client, pending_user):
        token = generate_activation_token(pending_user.email)
        response = client.post(
            "/auth/activate",
            json={
                "token": token,
                "temp_password": "WrongPassword!",
                "new_password": "NewSecurePass456!",
            },
        )
        assert response.status_code == 400
        assert "temporary password" in response.json()["message"].lower()

    def test_activate_expired_token(self, client):
        with patch("api.v1.auth.service.confirm_activation_token") as mock_confirm:
            from itsdangerous import SignatureExpired

            mock_confirm.side_effect = SignatureExpired("expired")
            response = client.post(
                "/auth/activate",
                json={
                    "token": "any.expired.token",
                    "temp_password": "any",
                    "new_password": "ValidPass123!",
                },
            )
        assert response.status_code == 400
        assert "expired" in response.json()["message"].lower()

    def test_activate_invalid_token(self, client):
        response = client.post(
            "/auth/activate",
            json={
                "token": "completely-invalid-token",
                "temp_password": "any",
                "new_password": "NewSecurePass456!",
            },
        )
        assert response.status_code == 400

    def test_activate_reuse_returns_already_activated(self, client, db, pending_user):
        token = generate_activation_token(pending_user.email)
        known_temp = "TempReuse123!"
        pending_user.password = hash_password(known_temp)
        db.commit()

        # First activation — succeeds
        client.post(
            "/auth/activate",
            json={
                "token": token,
                "temp_password": known_temp,
                "new_password": "FirstPass123!",
            },
        )

        # Second attempt — should fail with "Already activated"
        response = client.post(
            "/auth/activate",
            json={
                "token": token,
                "temp_password": known_temp,
                "new_password": "SecondPass12!",
            },
        )
        assert response.status_code == 400
        assert "already activated" in response.json()["message"].lower()
