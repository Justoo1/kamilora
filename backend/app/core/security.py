import base64
import hashlib
import re
import secrets

import pyotp
from cryptography.fernet import Fernet
from itsdangerous import URLSafeTimedSerializer
from passlib.context import CryptContext

from core.config import config as settings

# Ensure the secret key is in bytes and base32 encoded for pyotp
secret_key = base64.b32encode(settings.SECRET_KEY.encode()).decode()

# Create a password hashing context. BCRYPT_ROUNDS is only set in tests, where
# it's dropped to bcrypt's minimum — see core/config.py for why.
_pwd_context_kwargs: dict = {"schemes": ["bcrypt"], "deprecated": "auto"}
if settings.BCRYPT_ROUNDS:
    _pwd_context_kwargs["bcrypt__rounds"] = int(settings.BCRYPT_ROUNDS)
pwd_context = CryptContext(**_pwd_context_kwargs)


def generate_fingerprint(user_agent: str) -> str:
    """Generate a stable, salted hash of a User-Agent string for token binding.

    Uses BLAKE2b with the server SECRET_KEY as the key so an attacker who
    intercepts the token cannot pre-compute a matching fingerprint without
    knowing the secret.  The digest is 16 bytes (32 hex chars) — compact
    enough to embed in a JWT while still being collision-resistant.

    Edge cases:
    - Users with rotating User-Agents (some privacy browsers) will receive a
      fingerprint mismatch on each rotation and must re-authenticate.
    - Empty/missing User-Agent is treated as the literal empty string so the
      token is still bound to "no UA" rather than skipping the check.
    """
    # BLAKE2b key must be 1–64 bytes; truncate if the secret is unusually long.
    raw_key = settings.SECRET_KEY.encode()
    key = (raw_key[:64]) or b"default-fingerprint-salt"
    digest = hashlib.blake2b(user_agent.encode(), key=key, digest_size=16)
    return digest.hexdigest()


# 1. Generate a brand new secret for a new user (Run this during signup)
def create_new_user_secret() -> str:
    return pyotp.random_base32()


_COMMON_PASSWORDS = {
    "password",
    "12345678",
    "123456789",
    "qwerty123",
    "iloveyou",
    "password1",
    "password123",
    "Password1!",
    "Password1234!",
    "Admin1234!",
    "Welcome1!",
    "Letmein1!",
    "Monkey123!",
    "Dragon123!",
    "Summer2024!",
    "Winter2024!",
}


def validate_password_complexity(v: str) -> str:
    """Validate password meets complexity requirements.

    Rules:
    - Minimum 12 characters
    - At least 1 uppercase letter
    - At least 1 lowercase letter
    - At least 1 digit
    - At least 1 special character
    - Must not be a commonly leaked password

    Raises ValueError listing all unmet requirements.
    """
    errors = []
    if len(v) < 12:
        errors.append("at least 12 characters")
    if not re.search(r"[A-Z]", v):
        errors.append("1 uppercase letter")
    if not re.search(r"[a-z]", v):
        errors.append("1 lowercase letter")
    if not re.search(r"\d", v):
        errors.append("1 digit")
    if not re.search(r'[!@#$%^&*(),.?":{}|<>_\-+=\[\]\\;\'/`~]', v):
        errors.append("1 special character")
    if errors:
        raise ValueError(f"Password must contain: {', '.join(errors)}")
    if v in _COMMON_PASSWORDS:
        raise ValueError(
            "Password is too common. Please choose a more unique password."
        )
    return v


def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a hashed password against a plain password."""
    return pwd_context.verify(plain_password, hashed_password)


def verify_pin(plain_pin: str, hashed_pin: str) -> bool:
    """Verify a 4–6 digit PIN against its bcrypt hash. Same algorithm as verify_password."""
    return pwd_context.verify(plain_pin, hashed_pin)


def generate_otp(user_secret: str) -> str:
    """Generate a 4-digit OTP code as a string."""
    secret = decrypt_secret(
        user_secret
    )  # Assuming user_secret is already a base32 string
    totp = pyotp.TOTP(secret, digits=4, interval=300)
    return totp.now()


def verify_otp(otp: str, user_secret: str) -> bool:
    """Verify if the input OTP matches the actual OTP.

    valid_window=2 allows codes from one window before and after the current
    window, giving a ~15-minute acceptance range to account for email delivery
    delays.
    """
    secret = decrypt_secret(
        user_secret
    )  # Assuming user_secret is already a base32 string
    totp = pyotp.TOTP(secret, digits=4, interval=300)
    return totp.verify(otp, valid_window=2)


def generate_confirmation_token(email):
    """Generates a URL-safe, time-sensitive token from an email."""
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(email, salt="email-confirmation-salt")


def confirm_token(token, expiration=3600):
    """Validates a token and returns the email if valid."""
    serializer = URLSafeTimedSerializer(secret_key)
    try:
        email = serializer.loads(
            token, salt="email-confirmation-salt", max_age=expiration
        )
    except Exception:
        return False
    return email


def generate_activation_token(email: str) -> str:
    """Generate a signed, time-limited token for account activation."""
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.dumps(email, salt="account-activation-salt")


def confirm_activation_token(token: str, expiration: int = 3600) -> str:
    """Validate an activation token and return the email.

    Raises:
        SignatureExpired: if the token has expired.
        BadSignature: if the token is invalid or tampered with.
    """
    serializer = URLSafeTimedSerializer(secret_key)
    return serializer.loads(token, salt="account-activation-salt", max_age=expiration)


def encrypt_secret(plain_secret: str) -> str:
    """Encrypt the OTP secret using Fernet symmetric encryption."""
    fernet = Fernet(settings.ENCRYPTION_KEY)
    encrypted = fernet.encrypt(plain_secret.encode())
    return encrypted.decode()


def decrypt_secret(encrypted_secret: str) -> str:
    """Decrypt the OTP secret."""
    fernet = Fernet(settings.ENCRYPTION_KEY)
    decrypted = fernet.decrypt(encrypted_secret.encode())
    return decrypted.decode()


def generate_csrf_token() -> str:
    """Generate a cryptographically random CSRF token (32 URL-safe bytes = 256-bit entropy).

    Used by the Double-Submit Cookie pattern: the same value is written to a
    readable (non-HttpOnly) cookie AND returned in the JSON response body.
    Validation compares the cookie against the X-CSRF-Token request header
    using a constant-time comparison to prevent timing oracle attacks.
    """
    return secrets.token_urlsafe(32)
