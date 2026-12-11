"""Writer for ``qadm_lifecycle_history`` — the immutable compliance ledger.

Every state transition across QADM's entities appends one row here, in the
same transaction as the transition itself. See ``models.py::QadmLifecycleHistory``
for why this exists alongside Chatter rather than instead of it.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from ..models import LifecycleAction, QadmLifecycleHistory


def record(
    db: Session,
    *,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    action: LifecycleAction,
    to_state: str,
    from_state: str | None = None,
    reason: str | None = None,
    signature_id: UUID | None = None,
    actor_id: UUID | None = None,
) -> QadmLifecycleHistory:
    row = QadmLifecycleHistory(
        company_id=company_id,
        entity_type=entity_type,
        entity_id=entity_id,
        from_state=from_state,
        to_state=to_state,
        action=action,
        reason=reason,
        signature_id=signature_id,
        actor_id=actor_id,
    )
    db.add(row)
    db.flush()
    return row
