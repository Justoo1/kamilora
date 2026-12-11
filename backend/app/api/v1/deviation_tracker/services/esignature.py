"""21 CFR Part 11 electronic signatures for Deviation Tracker — thin adapter
over ``core/esignature.py``.

Same algorithm as ``qadm``'s own adapter (both call into the shared
hash-chaining engine), bound to this module's own ``dvt_signature`` table and
``DeviationTrackerSignatureMeaning`` vocabulary — not shared with ``qadm``,
per the standalone-module decision record.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

import core.esignature as _es

from ..domain.state_machine import DeviationTrackerSignatureMeaning
from ..models import DeviationTrackerSignature
from . import chatter_log

DEFAULT_MEANINGS: dict[DeviationTrackerSignatureMeaning, str] = {
    DeviationTrackerSignatureMeaning.deviation_review: (
        "I have reviewed this deviation's investigation and acknowledge its findings."
    ),
    DeviationTrackerSignatureMeaning.deviation_author_sign: (
        "As the reporting author, I attest that this record accurately "
        "reflects the deviation as I observed and investigated it."
    ),
    DeviationTrackerSignatureMeaning.deviation_final_sign: (
        "I approve this deviation's disposition and closure."
    ),
    DeviationTrackerSignatureMeaning.capa_verification: (
        "I confirm this CAPA's corrective/preventive actions have been "
        "implemented and verified effective."
    ),
    DeviationTrackerSignatureMeaning.capa_closure: ("I approve this CAPA's closure."),
}

#: entity_type -> a function producing the state a signature fixes. A
#: signature should survive an unrelated edit but must not survive a change
#: to what was actually signed for.
_CONTENT_BUILDERS: dict[str, Callable[[Session, UUID], dict[str, Any]]] = {}


def register_content_builder(
    entity_type: str, builder: Callable[[Session, UUID], dict[str, Any]]
) -> None:
    _CONTENT_BUILDERS[entity_type] = builder


def sign(
    db: Session,
    *,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    meaning: DeviationTrackerSignatureMeaning,
    signer_id: UUID,
    pin: str,
    reason: str | None = None,
    signed_meaning: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> DeviationTrackerSignature:
    """Apply a signature. Flushes; the caller commits."""

    def _log(db: Session, **kwargs: Any) -> None:
        chatter_log.log(db, res_model=entity_type, **kwargs)

    return _es.sign(
        db,
        signature_model=DeviationTrackerSignature,
        content_builders=_CONTENT_BUILDERS,
        chatter_log_fn=_log,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
        signed_meaning=signed_meaning or DEFAULT_MEANINGS[meaning],
        signer_id=signer_id,
        pin=pin,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
        signature_image_base64=signature_image_base64,
    )


def list_signatures(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> list[DeviationTrackerSignature]:
    return _es.list_signatures(
        db,
        signature_model=DeviationTrackerSignature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )


def latest_for(
    db: Session,
    *,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    meaning: DeviationTrackerSignatureMeaning,
) -> DeviationTrackerSignature | None:
    return _es.latest_for(
        db,
        signature_model=DeviationTrackerSignature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
    )


def is_still_valid(db: Session, signature: DeviationTrackerSignature) -> bool:
    return _es.is_still_valid(db, signature, content_builders=_CONTENT_BUILDERS)


def verify_chain(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> tuple[bool, str | None]:
    return _es.verify_chain(
        db,
        signature_model=DeviationTrackerSignature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )
