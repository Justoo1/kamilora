"""Study search for the substance forms, under Substance Tracker's own `read`.

A substance carries the studies it is for, as Odoo's `study_ids` did on the
substance form. Until 2026-10-11 nothing in Kamilora could set them: the substance
page said they were "managed from the study's own Test Substances tab", and
that tab was read-only (found dry-running the Documents walkthrough, whose
Formulation Sheet prints exactly these links). The forms now pick studies
here. The shared study picker calls Study Radar's API, which a Pharmacy user
may hold no right to (supply ordering's stage 9 lesson), so this module serves
its own search, reading Study Radar one way as the rest of the module does.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.v1.study_radar.models import Study


def lookup_studies(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    ids: list[UUID] | None = None,
    limit: int = 20,
) -> list[dict]:
    """Studies matching `q` by number or title, newest number first; or, with
    `ids`, exactly those studies (archived ones too), to name the links a
    substance already has."""
    query = (
        db.query(Study)
        .filter(Study.company_id == company_id)
        .order_by(Study.study_number.desc().nullslast(), Study.title)
    )
    if ids:
        query = query.filter(Study.id.in_(ids))
    else:
        query = query.filter(Study.is_active.is_(True))
        term = (q or "").strip()
        if term:
            like = f"%{term}%"
            query = query.filter(
                or_(Study.study_number.ilike(like), Study.title.ilike(like))
            )
        query = query.limit(limit)
    rows = query.all()
    return [
        {"id": s.id, "study_number": s.study_number, "title": s.title} for s in rows
    ]
