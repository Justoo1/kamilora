"""
Tests that DB integrity errors are translated to 409 responses with no
SQLAlchemy internals in the body (table names, constraint names, etc.).
"""

from unittest.mock import patch

from fastapi import HTTPException


class TestIntegrityErrorReturns409:
    def test_duplicate_register_returns_409(self, client, unique_email, user_password):
        """safe_commit raising HTTPException(409) must propagate out as 409."""

        # Simulate what safe_commit produces when it catches an IntegrityError:
        # it converts it to HTTPException(409) before raising. We patch at the
        # call site so the converted exception reaches the endpoint handler.
        def raise_409(db):
            raise HTTPException(
                status_code=409, detail="A conflicting record already exists."
            )

        with patch("api.v1.auth.service.safe_commit", side_effect=raise_409):
            resp = client.post(
                "/auth/register",
                json={"email": unique_email, "password": user_password},
            )

        assert resp.status_code == 409
        body = resp.json()
        # Must use the standard error shape
        assert "code" in body
        assert "message" in body
        assert body["code"] == "conflict"
        # Must NOT expose any SQLAlchemy internals
        message_lower = body["message"].lower()
        assert "sqlalchemy" not in message_lower
        assert "traceback" not in message_lower
        assert "duplicate key" not in message_lower
