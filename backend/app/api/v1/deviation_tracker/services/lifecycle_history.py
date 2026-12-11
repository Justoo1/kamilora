"""Writer for ``dvt_lifecycle_history`` — the immutable compliance ledger.

Every state transition across Deviation Tracker's entities appends one row
here, in the same transaction as the transition itself. See
``models.py::DeviationTrackerLifecycleHistory`` for why this exists alongside
Chatter rather than instead of it.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from ..models import DeviationTrackerLifecycleAction, DeviationTrackerLifecycleHistory


def record(
    db: Session,
    *,
    company_id: UUID,
    entity_type: str,
    entity_id: UUID,
    action: DeviationTrackerLifecycleAction,
    to_state: str,
    from_state: str | None = None,
    reason: str | None = None,
    signature_id: UUID | None = None,
    actor_id: UUID | None = None,
) -> DeviationTrackerLifecycleHistory:
    row = DeviationTrackerLifecycleHistory(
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
