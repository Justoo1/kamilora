"""21 CFR Part 11 electronic signatures for QADM — thin adapter over core/esignature.py.

Same algorithm as ``study_radar``'s (extracted so both share it), bound to
QADM's own ``qadm_signature`` table and ``QadmSignatureMeaning`` vocabulary.
See ``models.py::QadmSignature`` for why the table is not literally shared
with ``sr_signature``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

import core.esignature as _es

from ..domain.state_machine import QadmSignatureMeaning
from ..models import QadmSignature
from . import chatter_log

DEFAULT_MEANINGS: dict[QadmSignatureMeaning, str] = {
    QadmSignatureMeaning.finding_disposition_closure: (
        "I have reviewed this finding and confirm its disposition and closure."
    ),
    QadmSignatureMeaning.audit_completion: (
        "I approve this audit as complete and its findings as accurately "
        "recorded and dispositioned."
    ),
    QadmSignatureMeaning.report_production_sd_approval: (
        "As Study Director, I approve this report for final production completion."
    ),
    QadmSignatureMeaning.capa_closure: (
        "I confirm this CAPA's corrective/preventive actions have been "
        "implemented, verified effective, and I approve its closure."
    ),
    QadmSignatureMeaning.deviation_disposition: (
        "I approve this deviation's/non-conformance's investigation findings "
        "and disposition."
    ),
}

#: entity_type -> a function producing the state a signature fixes. A
#: signature should survive an unrelated edit but must not survive a change
#: to what was actually signed for.
_CONTENT_BUILDERS: dict[str, Callable[[Session, UUID], dict[str, Any]]] = {}


def register_content_builder(
    entity_type: str, builder: Callable[[Session, UUID], dict[str, Any]]
) -> None:
    """``builder`` returns what the record's own signature fixes; the
    record's pinned documents (name, version, SHA-256) are added to it here,
    once for every QADM record, and only when it has any — a record signed
    before documents could be linked keeps its exact content."""
    from ..document_links import signed_documents

    def with_documents(db: Session, entity_id: UUID) -> dict[str, Any]:
        return {
            **builder(db, entity_id),
            **signed_documents(db, entity_type, entity_id),
        }

    _CONTENT_BUILDERS[entity_type] = with_documents


def sign(
    db: Session,
    *,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    meaning: QadmSignatureMeaning,
    signer_id: UUID,
    pin: str,
    reason: str | None = None,
    signed_meaning: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> QadmSignature:
    """Apply a signature. Flushes; the caller commits."""

    def _log(db: Session, **kwargs: Any) -> None:
        chatter_log.log(db, res_model=entity_type, **kwargs)

    # The record's documents are pinned at their current versions (and put
    # on legal hold, design §7) *before* the content is fixed, because the
    # signature covers pinned links only: a document linked later (a reopened
    # record, the attachment migration) never changes what was signed. A
    # failed signature (wrong PIN) raises inside ``_es.sign`` and nothing
    # commits, so the pins go with it.
    from ..document_links import on_signed

    on_signed(
        db,
        company_id=company_id,
        res_model=entity_type,
        res_id=entity_id,
        actor_id=signer_id,
    )
    signature = _es.sign(
        db,
        signature_model=QadmSignature,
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
    return signature


def list_signatures(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> list[QadmSignature]:
    return _es.list_signatures(
        db,
        signature_model=QadmSignature,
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
    meaning: QadmSignatureMeaning,
) -> QadmSignature | None:
    return _es.latest_for(
        db,
        signature_model=QadmSignature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
    )


def is_still_valid(db: Session, signature: QadmSignature) -> bool:
    return _es.is_still_valid(db, signature, content_builders=_CONTENT_BUILDERS)


def verify_chain(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> tuple[bool, str | None]:
    return _es.verify_chain(
        db,
        signature_model=QadmSignature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )
