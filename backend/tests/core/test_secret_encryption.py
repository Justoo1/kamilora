import os

import pytest
from cryptography.fernet import Fernet, InvalidToken

# Provide a valid Fernet key before importing the module under test so that
# settings.ENCRYPTION_KEY is set at import time.
_TEST_KEY = Fernet.generate_key().decode()
os.environ.setdefault("ENCRYPTION_KEY", _TEST_KEY)

from core.security import decrypt_secret, encrypt_secret  # noqa: E402


class TestEncryptSecret:
    def test_returns_string(self):
        result = encrypt_secret("my-otp-secret")
        assert isinstance(result, str)

    def test_output_is_not_plaintext(self):
        result = encrypt_secret("my-otp-secret")
        assert "my-otp-secret" not in result

    def test_two_calls_produce_different_ciphertext(self):
        # Fernet uses a random IV, so each call must produce a unique token.
        a = encrypt_secret("same-secret")
        b = encrypt_secret("same-secret")
        assert a != b

    def test_empty_string(self):
        result = encrypt_secret("")
        assert isinstance(result, str)
        assert result != ""


class TestDecryptSecret:
    def test_roundtrip(self):
        plain = "my-otp-secret"
        assert decrypt_secret(encrypt_secret(plain)) == plain

    def test_roundtrip_empty_string(self):
        assert decrypt_secret(encrypt_secret("")) == ""

    def test_roundtrip_unicode(self):
        plain = "secret-\u00e9\u00e0\u00fc"
        assert decrypt_secret(encrypt_secret(plain)) == plain

    def test_tampered_token_raises(self):
        token = encrypt_secret("my-otp-secret")
        tampered = token[:-4] + "XXXX"
        with pytest.raises(InvalidToken):
            decrypt_secret(tampered)

    def test_garbage_input_raises(self):
        with pytest.raises(InvalidToken):
            decrypt_secret("not-a-fernet-token")

    def test_wrong_key_raises(self):
        other_key = Fernet.generate_key()
        token = Fernet(other_key).encrypt(b"secret").decode()
        with pytest.raises(InvalidToken):
            decrypt_secret(token)
