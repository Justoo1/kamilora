"""The study form's Client and Sponsor choices, served under Study Radar's
own ``read`` right.

The form asked Partners for every customer, and someone who opens studies but
holds no Partners right (a Study Technician, say) got 403, leaving Client and
Sponsor blank (Nii, 2026-10-17: "fix the read only access error"). Read one
way from ``partners``; only the id and the name leave here, the same pattern
as Documents' and Supply's own pickers.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from api.v1.partners.models import Partner


def partner_options(
    db: Session, *, company_id: UUID, include: list[UUID]
) -> list[dict]:
    """Active customers by name, plus the partners named in ``include`` (a
    study's own client and sponsor), so a study always shows its own even
    when that partner is archived or not a customer."""
    wanted = and_(Partner.is_customer.is_(True), Partner.is_active.is_(True))
    if include:
        wanted = or_(wanted, Partner.id.in_(include))
    rows = (
        db.query(Partner.id, Partner.name)
        .filter(Partner.company_id == company_id, wanted)
        .order_by(Partner.name, Partner.id)
        .all()
    )
    return [{"id": row.id, "name": row.name} for row in rows]
