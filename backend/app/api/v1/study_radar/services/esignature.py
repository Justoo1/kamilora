"""21 CFR Part 11 electronic signatures (spec 9.1) — study_radar adapter.

The actual algorithm (re-authentication, content hashing, chain hashing) now
lives in ``core/esignature.py``, shared with ``qadm``. This module is the
thin, study_radar-specific binding: it owns the ``sr_signature`` table, the
``SignatureMeaning`` vocabulary, and the per-entity content builders, and
just calls into the shared implementation. Behavior is unchanged — same
table, same hash chain, same public functions — this is a pure extraction.

Every signature also posts to the study's Chatter thread, so one history
shows signatures in the context of the changes around them rather than as a
separate system to cross-reference.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

import core.esignature as _es

from ..domain.state_machine import SignatureMeaning
from ..models import Signature
from . import chatter_log

#: The attestation shown to the signer and stored with the signature. Wording
#: is deliberately in the first person and specific to the act: "I approve" is
#: what the regulation expects a signature to mean, and a generic "confirmed"
#: would tell an inspector nothing.
DEFAULT_MEANINGS: dict[SignatureMeaning, str] = {
    SignatureMeaning.study_director_assignment: (
        "I accept appointment as Study Director for this study and the "
        "responsibilities that carries under GLP."
    ),
    SignatureMeaning.protocol_issue: (
        "I approve this protocol for issue and confirm the study may begin."
    ),
    SignatureMeaning.report_approval: (
        "I approve this report as final and authorise its release to the sponsor."
    ),
    SignatureMeaning.pps_sc_confirmation: (
        "As Study Coordinator, I confirm the Provantis program setup for this study."
    ),
    SignatureMeaning.pps_sd_confirmation: (
        "As Study Director, I confirm the Provantis program setup for this study."
    ),
}

#: entity_type -> a function producing the state a signature fixes.
#:
#: Registered per entity rather than hashing the whole row: a signature should
#: survive an unrelated edit (someone fixing a typo in the title) but must not
#: survive a change to what was actually signed for.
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
    meaning: SignatureMeaning,
    signer_id: UUID,
    password: str,
    reason: str | None = None,
    signed_meaning: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Signature:
    """Apply a signature. Flushes; the caller commits."""
    return _es.sign(
        db,
        signature_model=Signature,
        content_builders=_CONTENT_BUILDERS,
        chatter_log_fn=chatter_log.log,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
        signed_meaning=signed_meaning or DEFAULT_MEANINGS[meaning],
        signer_id=signer_id,
        password=password,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )


#: Entity types that hang off a study and share its id. A PPS confirmation is
#: filed against the schedule so that its content hash covers the programme
#: rather than the study header -- but "show me this study's signatures" is the
#: first question of an inspection walkthrough, and it has to return all of
#: them.
STUDY_SCOPED_ENTITIES = ("sr_study", "sr_study_schedule")


def list_for_study(db: Session, *, company_id: UUID, study_id: UUID) -> list[Signature]:
    """Every signature on a study, whichever satellite it was filed against."""
    return (
        db.query(Signature)
        .filter(
            Signature.company_id == company_id,
            Signature.entity_type.in_(STUDY_SCOPED_ENTITIES),
            Signature.entity_id == study_id,
        )
        .order_by(Signature.signed_at.asc())
        .all()
    )


def list_signatures(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> list[Signature]:
    return _es.list_signatures(
        db,
        signature_model=Signature,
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
    meaning: SignatureMeaning,
) -> Signature | None:
    return _es.latest_for(
        db,
        signature_model=Signature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        meaning=meaning,
    )


def is_still_valid(db: Session, signature: Signature) -> bool:
    """Does the record still say what was signed?"""
    return _es.is_still_valid(db, signature, content_builders=_CONTENT_BUILDERS)


def verify_chain(
    db: Session, *, company_id: UUID, entity_type: str, entity_id: UUID
) -> tuple[bool, str | None]:
    """Recompute the signature chain for one record, oldest first."""
    return _es.verify_chain(
        db,
        signature_model=Signature,
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )
