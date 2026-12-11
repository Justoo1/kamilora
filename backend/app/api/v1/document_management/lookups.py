"""The Exports page's two pickers — studies and deviations — served by this
module under its own `read` right.

A Document Management User (the pharmacy, say) needs no Study Radar role, and the
person exporting a deviation report need not hold a Deviation Tracker role.
The shared pickers call those apps' APIs directly and refuse such users
(supply_ordering's stage 9 finding, 2026-10-08). These read the other
modules' models one way and return only what the picker shows.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.v1.deviation_tracker.models import Deviation
from api.v1.study_radar.models import Study

from .contexts.deviation import discriminator_for
from .domain import contract


def lookup_studies(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 20
) -> list[dict]:
    query = db.query(Study).filter(
        Study.company_id == company_id, Study.is_active.is_(True)
    )
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(Study.study_number.ilike(like), Study.title.ilike(like))
        )
    rows = (
        query.order_by(Study.study_number.desc().nullslast(), Study.title)
        .limit(limit)
        .all()
    )
    return [
        {"id": s.id, "study_number": s.study_number, "title": s.title} for s in rows
    ]


def lookup_deviations(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 20
) -> list[dict]:
    query = db.query(Deviation).filter(
        Deviation.company_id == company_id, Deviation.is_active.is_(True)
    )
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Deviation.deviation_number.ilike(like),
                Deviation.description.ilike(like),
            )
        )
    rows = query.order_by(Deviation.created_at.desc()).limit(limit).all()
    out = []
    for d in rows:
        discriminator = discriminator_for(d)
        spec = contract.get_discriminator(discriminator) if discriminator else None
        out.append(
            {
                "id": d.id,
                "deviation_number": d.deviation_number,
                "state": d.state.value,
                "classification": d.classification.value if d.classification else None,
                "secondary_classification": d.secondary_classification.value
                if d.secondary_classification
                else None,
                "discriminator": discriminator,
                "label": spec.label if spec else None,
            }
        )
    return out
