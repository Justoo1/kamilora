import pytest

from core.security import generate_confirmation_token, validate_password_complexity


class TestValidatePasswordComplexity:
    """Unit tests for validate_password_complexity — each rule individually."""

    def test_valid_password(self):
        assert validate_password_complexity("SecurePass1!") == "SecurePass1!"

    def test_too_short(self):
        with pytest.raises(ValueError, match="at least 12 characters"):
            validate_password_complexity("Sh0rt!")

    def test_no_uppercase(self):
        with pytest.raises(ValueError, match="1 uppercase letter"):
            validate_password_complexity("nouppercase1!")

    def test_no_lowercase(self):
        with pytest.raises(ValueError, match="1 lowercase letter"):
            validate_password_complexity("NOLOWERCASE1!")

    def test_no_digit(self):
        with pytest.raises(ValueError, match="1 digit"):
            validate_password_complexity("NoDigitHere!!")

    def test_no_special_character(self):
        with pytest.raises(ValueError, match="1 special character"):
            validate_password_complexity("NoSpecial1Abc")

    def test_multiple_violations_listed(self):
        with pytest.raises(ValueError) as exc_info:
            validate_password_complexity("short")
        msg = str(exc_info.value)
        assert "at least 12 characters" in msg
        assert "1 uppercase letter" in msg
        assert "1 digit" in msg
        assert "1 special character" in msg

    def test_exactly_12_characters_passes(self):
        assert validate_password_complexity("SecurePass1!") == "SecurePass1!"

    def test_11_characters_fails(self):
        with pytest.raises(ValueError, match="at least 12 characters"):
            validate_password_complexity("SecurePas1!")

    def test_common_password_rejected(self):
        # "Password1234!" meets all structural rules but is in the leaked-passwords list
        with pytest.raises(ValueError, match="too common"):
            validate_password_complexity("Password1234!")


class TestRegisterPasswordValidation:
    """Integration tests: register endpoint rejects weak passwords."""

    def test_weak_password_rejected(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "weak"},
        )
        assert response.status_code == 422

    def test_no_uppercase_rejected(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "nouppercase1!"},
        )
        assert response.status_code == 422

    def test_no_digit_rejected(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "NoDigitHere!!"},
        )
        assert response.status_code == 422

    def test_no_special_char_rejected(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "NoSpecial1Abc"},
        )
        assert response.status_code == 422

    def test_strong_password_accepted(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "StrongPass1!"},
        )
        assert response.status_code == 201

    def test_error_message_lists_unmet_requirements(self, client, unique_email):
        response = client.post(
            "/auth/register",
            json={"email": unique_email, "password": "weak"},
        )
        assert response.status_code == 422
        detail = str(response.json())
        assert "Password must contain" in detail


class TestChangePasswordValidation:
    """Integration tests: change-password endpoint rejects weak new passwords."""

    def test_weak_new_password_rejected(self, client, auth_headers, verified_user):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "weak",
                "new_password_confirm": "weak",
            },
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_no_uppercase_rejected(self, client, auth_headers, verified_user):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "nouppercase1!",
                "new_password_confirm": "nouppercase1!",
            },
            headers=auth_headers,
        )
        assert response.status_code == 422

    def test_strong_new_password_accepted(self, client, auth_headers, verified_user):
        response = client.post(
            "/users/change-password",
            json={
                "current_password": verified_user["password"],
                "new_password": "NewSecurePass1!",
                "new_password_confirm": "NewSecurePass1!",
            },
            headers=auth_headers,
        )
        assert response.status_code == 200


class TestResetPasswordValidation:
    """Integration tests: reset-password endpoint rejects weak passwords (SEC-011)."""

    def test_single_character_rejected(self, client, verified_user):
        """Single character 'a' must be rejected with 422."""
        token = generate_confirmation_token(verified_user["email"])
        response = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "a"},
        )
        assert response.status_code == 422

    def test_numeric_sequence_rejected(self, client, verified_user):
        """Common numeric sequence '12345678' must be rejected with 422."""
        token = generate_confirmation_token(verified_user["email"])
        response = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "12345678"},
        )
        assert response.status_code == 422

    def test_common_word_rejected(self, client, verified_user):
        """Common word 'password' must be rejected with 422."""
        token = generate_confirmation_token(verified_user["email"])
        response = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "password"},
        )
        assert response.status_code == 422

    def test_weak_password_rejected_before_hashing(self, client, verified_user, db):
        """Weak password must be rejected before any DB write occurs."""
        from api.v1.users.models import User

        token = generate_confirmation_token(verified_user["email"])
        original_hash = (
            db.query(User).filter(User.email == verified_user["email"]).first().password
        )

        client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "weak"},
        )

        current_hash = (
            db.query(User).filter(User.email == verified_user["email"]).first().password
        )
        assert current_hash == original_hash, (
            "Password hash must not change on failed reset"
        )

    def test_error_message_details_requirements(self, client, verified_user):
        """422 response must describe which requirements the password failed."""
        token = generate_confirmation_token(verified_user["email"])
        response = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "a"},
        )
        assert response.status_code == 422
        assert "Password must contain" in response.json()["message"]

    def test_strong_password_accepted(self, client, verified_user):
        """A strong password must reset successfully and return 200."""
        token = generate_confirmation_token(verified_user["email"])
        response = client.post(
            "/users/reset-password",
            json={"token": token, "new_password": "NewSecurePass1!"},
        )
        assert response.status_code == 200
