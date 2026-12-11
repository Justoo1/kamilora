"""Shared fixtures for the email-OTP login tests (test_login_otp.py,
test_trusted_devices.py)."""

import pytest


@pytest.fixture
def otp_on(monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "LOGIN_OTP_ENABLED", True)


@pytest.fixture
def codes(monkeypatch):
    """Each new code handed out is the next of these; returns the list so a
    test can see which were issued."""
    from api.v1.auth import service

    pool = iter(["111111", "222222", "333333", "444444", "555555"])
    issued: list[str] = []

    def nxt() -> str:
        code = next(pool)
        issued.append(code)
        return code

    monkeypatch.setattr(service, "_new_otp_code", nxt)
    return issued
