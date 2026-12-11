"""Generic tamper-evident e-signature algorithm, shared across modules.

Extracted from ``study_radar/services/esignature.py`` (spec 9.1) so a second
module (``qadm``) can apply the same 21 CFR Part 11 pattern without a second,
possibly-drifting implementation of the hashing/re-auth/chaining logic. This
module is deliberately model-agnostic: it takes a ``signature_model`` (the
caller's own ORM class, e.g. ``sr_signature`` or ``qadm_signature``) as a
parameter rather than importing one, because each module keeps its own
signature table and its own ``meaning`` enum — see the docstring on
``study_radar/services/esignature.py`` for why those stay split.

A signature produced through here is not a confirmation dialog. Three things
make it a record an inspector can rely on:

* **Re-authentication.** The signer's signature PIN (or, for callers not yet
  moved to the PIN, their password) is verified again at the moment of
  signing. Holding a session proves someone logged in earlier; it does not
  prove who is at the keyboard now.
* **Signed meaning.** The attestation is stored as text alongside the
  signature, so the record says what was agreed, not merely that a button
  was pressed.
* **Tamper evidence.** ``content_hash`` fixes the state that was signed, and
  ``prev_hash`` chains to the previous signature on the same record.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.security import verify_password, verify_pin

ContentBuilder = Callable[[Session, UUID], dict[str, Any]]


class SignatureLike(Protocol):
    """The columns every module's signature model provides.

    Not a base class — each module keeps its own table and its own ``meaning``
    enum type (see the module docstring), so this is a structural contract
    only, checked by SQLAlchemy attribute access, not inheritance.
    """

    id: Any
    entity_type: str
    entity_id: UUID
    meaning: Any
    signed_meaning: str
    signer_id: UUID
    signed_at: Any
    reauth_method: str
    reason: str | None
    content_hash: str
    prev_hash: str | None
    hash: str
    ip_address: str | None
    user_agent: str | None


def content_hash(
    db: Session,
    *,
    entity_type: str,
    entity_id: UUID,
    content_builders: dict[str, ContentBuilder],
) -> str:
    builder = content_builders.get(entity_type)
    if builder is None:
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "signature.no_content_builder",
                "message": (
                    f"no signed-content builder registered for {entity_type!r}; "
                    "a signature that fixes nothing is not tamper-evident"
                ),
            },
        )
    content = builder(db, entity_id)
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def chain_tail(
    db: Session, *, signature_model: type, entity_type: str, entity_id: UUID
) -> str | None:
    row = (
        db.query(signature_model.hash)
        .filter(
            signature_model.entity_type == entity_type,
            signature_model.entity_id == entity_id,
        )
        .order_by(signature_model.signed_at.desc(), signature_model.id.desc())
        .first()
    )
    return row[0] if row else None


def reauthenticate(db: Session, user_id: UUID, password: str) -> User:
    """Verify the signer is who the session says, right now.

    A failed re-auth is 401, not 403: the caller is permitted to sign, they
    have simply not proved their identity.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not verify_password(password, user.password):
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "signature.reauthentication_failed",
                "message": "Password re-entry did not match. The signature was not applied.",
            },
        )
    return user


PIN_NOT_SET_MESSAGE = "Set your signature PIN (Profile → Signature PIN) before signing."


def reauthenticate_pin(db: Session, user_id: UUID, pin: str) -> User:
    """Verify the signer with their account signature PIN (User.validation_pin,
    set from Profile / PUT /users/me/pin) — the platform's signing credential.

    412 when no PIN is set (the dialog offers to set one), 401 when it is
    wrong — same "permitted, but not proven" reasoning as ``reauthenticate``.
    Both carry ``fields.pin`` so the message lands under the PIN input.
    """
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not user.validation_pin:
        raise HTTPException(
            status_code=http_status.HTTP_412_PRECONDITION_FAILED,
            detail={
                "code": "signature.pin_not_set",
                "message": PIN_NOT_SET_MESSAGE,
                "fields": {"pin": PIN_NOT_SET_MESSAGE},
            },
        )
    if not pin or not verify_pin(pin, user.validation_pin):
        message = "Incorrect PIN. The signature was not applied."
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "signature.reauthentication_failed",
                "message": message,
                "fields": {"pin": message},
            },
        )
    return user


def _canonical_payload(
    *,
    entity_type: str,
    entity_id: UUID,
    meaning_value: str,
    signed_meaning: str,
    signer_id: UUID,
    content_hash_value: str,
    reason: str | None,
) -> str:
    payload = {
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "meaning": meaning_value,
        "signed_meaning": signed_meaning,
        "signer_id": str(signer_id),
        "content_hash": content_hash_value,
        "reason": reason,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def sign(
    db: Session,
    *,
    signature_model: type,
    content_builders: dict[str, ContentBuilder],
    chatter_log_fn: Callable[..., Any],
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    meaning: Any,
    signed_meaning: str,
    signer_id: UUID,
    password: str | None = None,
    pin: str | None = None,
    reason: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> Any:
    """Apply a signature. Flushes; the caller commits.

    Sharing the caller's transaction is what makes "the record transitioned
    but the signature was lost" impossible.

    ``signature_image_base64`` is deliberately outside the tamper-evident
    chain (not part of ``_canonical_payload``/``content_hash``) — it's
    supplementary visual evidence of a human's deliberate act, same tier as
    ``ip_address``/``user_agent``, not the cryptographic attestation itself.
    Only passed through to the constructor when a caller actually supplies
    one, so callers whose ``signature_model`` has no such column (``qadm``,
    ``study_radar``) are completely unaffected.

    Re-authentication is by ``pin`` (the platform's signing credential —
    qadm, deviation_tracker) or ``password`` (study_radar, until its owner
    moves it over); exactly one is given, and ``reauth_method`` records which.
    """
    if (pin is None) == (password is None):
        raise ValueError("sign() needs exactly one of pin= or password=")
    if pin is not None:
        reauthenticate_pin(db, signer_id, pin)
        reauth_method = "pin"
    else:
        reauthenticate(db, signer_id, password or "")
        reauth_method = "password"

    hash_of_content = content_hash(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        content_builders=content_builders,
    )
    prev = chain_tail(
        db,
        signature_model=signature_model,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    meaning_value = meaning.value if hasattr(meaning, "value") else str(meaning)

    canonical = _canonical_payload(
        entity_type=entity_type,
        entity_id=entity_id,
        meaning_value=meaning_value,
        signed_meaning=signed_meaning,
        signer_id=signer_id,
        content_hash_value=hash_of_content,
        reason=reason,
    )
    chain_hash = hashlib.sha256(f"{prev or ''}|{canonical}".encode()).hexdigest()

    extra_fields: dict[str, Any] = {}
    if signature_image_base64 is not None:
        extra_fields["signature_image_base64"] = signature_image_base64

    signature = signature_model(
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
        signed_meaning=signed_meaning,
        signer_id=signer_id,
        reauth_method=reauth_method,
        reason=reason,
        content_hash=hash_of_content,
        prev_hash=prev,
        hash=chain_hash,
        ip_address=ip_address,
        user_agent=user_agent,
        **extra_fields,
    )
    db.add(signature)
    db.flush()

    # Also to the record's own Chatter thread, so one timeline shows the
    # signature in context. The signature row remains the legal record — it
    # carries the re-authentication and its own hash chain; this is the line
    # a reader of the history needs in order to know to go and look at it.
    chatter_log_fn(
        db,
        company_id=company_id,
        res_id=entity_id,
        actor_id=signer_id,
        body=f"Signed: {signed_meaning}\nContent hash {hash_of_content[:12]}…",
    )
    return signature


def list_signatures(
    db: Session,
    *,
    signature_model: type,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
) -> list:
    return (
        db.query(signature_model)
        .filter(
            signature_model.company_id == company_id,
            signature_model.entity_type == entity_type,
            signature_model.entity_id == entity_id,
        )
        .order_by(signature_model.signed_at.asc())
        .all()
    )


def latest_for(
    db: Session,
    *,
    signature_model: type,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    meaning: Any,
) -> Any | None:
    return (
        db.query(signature_model)
        .filter(
            signature_model.company_id == company_id,
            signature_model.entity_type == entity_type,
            signature_model.entity_id == entity_id,
            signature_model.meaning == meaning,
        )
        .order_by(signature_model.signed_at.desc())
        .first()
    )


def is_still_valid(
    db: Session, signature: Any, *, content_builders: dict[str, ContentBuilder]
) -> bool:
    """Does the record still say what was signed?

    A signature whose content hash no longer matches has not been forged —
    the record beneath it has moved. Surfacing that is the whole point of
    storing the hash; silently treating the signature as current would be
    worse than having none.
    """
    return signature.content_hash == content_hash(
        db,
        entity_type=signature.entity_type,
        entity_id=signature.entity_id,
        content_builders=content_builders,
    )


def verify_chain(
    db: Session,
    *,
    signature_model: type,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
) -> tuple[bool, str | None]:
    """Recompute the signature chain for one record, oldest first."""
    prev: str | None = None
    for signature in list_signatures(
        db,
        signature_model=signature_model,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
    ):
        meaning_value = (
            signature.meaning.value
            if hasattr(signature.meaning, "value")
            else str(signature.meaning)
        )
        canonical = _canonical_payload(
            entity_type=signature.entity_type,
            entity_id=signature.entity_id,
            meaning_value=meaning_value,
            signed_meaning=signature.signed_meaning,
            signer_id=signature.signer_id,
            content_hash_value=signature.content_hash,
            reason=signature.reason,
        )
        expected = hashlib.sha256(f"{prev or ''}|{canonical}".encode()).hexdigest()
        if signature.prev_hash != prev or signature.hash != expected:
            return False, str(signature.id)
        prev = signature.hash
    return True, None
