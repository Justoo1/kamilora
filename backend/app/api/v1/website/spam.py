"""Keeping programs out of the public forms.

Anyone on the internet can post to a public form, so each submission
passes several checks. Only two of them refuse: a missing or forged form
token, and a failed visitor check when the deployment has one. The others
file the submission as spam instead, because they can be wrong and a real
enquiry thrown away is worse than a junk one kept in a folder nobody has
to read:

* **The token.** The form is sent with a signed note of when it was made.
  A submission must return it: proof the form was fetched first, and how
  long ago.
* **The trap field.** A field hidden from people; programs fill it in.
* **Speed.** Nobody fills a form in under three seconds.
* **Links.** Three or more web addresses in the answers.
* **Rate limits** on the route (``controllers.py``), per network address.
* **Cloudflare Turnstile**, when ``TURNSTILE_SECRET_KEY`` is set.
"""

import hashlib
import hmac
import re
import secrets
import time
from uuid import UUID

import httpx

from core.config import config
from core.loggers import logger

#: A form page may sit open in a tab for a long time before it is sent.
TOKEN_MAX_AGE_SECONDS = 24 * 60 * 60
MIN_FILL_SECONDS = 3
MAX_LINKS = 2

_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _sign(subject: str, issued: int, nonce: str) -> str:
    message = f"website-form:{subject}:{issued}:{nonce}".encode()
    return hmac.new(config.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def issue_token(subject: UUID | str, *, at: float | None = None) -> str:
    """A signed "this form was made at T" for one form (or other subject)."""
    issued = int(at if at is not None else time.time())
    nonce = secrets.token_hex(8)
    return f"{issued}.{nonce}.{_sign(str(subject), issued, nonce)}"


def token_age(
    subject: UUID | str, token: str, *, at: float | None = None
) -> int | None:
    """Seconds since the token was issued, or None when it is not one of
    ours, is for another form, or is too old."""
    try:
        issued_text, nonce, signature = token.split(".")
        issued = int(issued_text)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, _sign(str(subject), issued, nonce)):
        return None
    age = int(at if at is not None else time.time()) - issued
    if age < 0 or age > TOKEN_MAX_AGE_SECONDS:
        return None
    return age


def spam_reason(*, trap: str | None, age_seconds: int, texts: list[str]) -> str | None:
    """Why a submission looks like spam, or None when it does not."""
    if trap and trap.strip():
        return "Filled in a field hidden from people"
    if age_seconds < MIN_FILL_SECONDS:
        return "Sent within seconds of the form opening"
    links = sum(len(_LINK.findall(text)) for text in texts)
    if links > MAX_LINKS:
        return f"Contains {links} web links"
    return None


def turnstile_enabled() -> bool:
    return bool(config.TURNSTILE_SITE_KEY and config.TURNSTILE_SECRET_KEY)


def turnstile_passes(token: str | None, remote_ip: str | None) -> bool:
    """Whether Cloudflare vouches for the visitor. True when the check is
    not configured. If Cloudflare can't be reached the visitor is let
    through: their outage must not close every form on every site."""
    if not turnstile_enabled():
        return True
    if not token:
        return False
    try:
        response = httpx.post(
            TURNSTILE_VERIFY_URL,
            data={
                "secret": config.TURNSTILE_SECRET_KEY,
                "response": token,
                **({"remoteip": remote_ip} if remote_ip else {}),
            },
            timeout=5,
        )
        return bool(response.json().get("success"))
    except (httpx.HTTPError, ValueError):
        logger.warning("website: visitor check could not be reached; letting through")
        return True
