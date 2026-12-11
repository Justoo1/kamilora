"""Linking an existing Substance Tracker register row onto a study.

Spec: a study must not spawn its own substance — "Book in a substance" used to
open Substance Tracker's own Register form with this study pre-picked, letting
a Study Coordinator create a brand-new row (and its own number, barcode, chain
of custody) for what is usually the SAME physical test article another study
already booked in last month. A substance is one-to-many to study (one test
article, several studies drawing against it) — `st_substance_study_link`
already models that many-to-many correctly; what was missing was a way to
*pick* an existing row from the study's own side instead of only adding
studies from the substance's own Register/edit form.

This module is Study Radar's one deliberate crossing into Substance Tracker's
own tables — the same shape as `sales_bridge.py`'s crossing into `sales`.
`CLAUDE.md`'s "substance_tracker depends on study_radar, one way" note is
revised by this file: the dependency is now two-way, and that is this file's
entire purpose, not an accident. Everything else about a substance (receiving
it, weighing it, its chain of custody) stays governed entirely by Substance
Tracker's own permissions; this module only ever adds or removes one row in
the `st_substance_study_link` join table.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from api.v1.substance_tracker.models import (
    Substance,
    SubstanceStudyLink,
    SubstanceUsage,
)
from api.v1.substance_tracker.services.substances import (
    list_substances as _list_substances,
)
from core.db import safe_commit

from ..models import Study
from ._scope import get_or_404, scoped


def list_study_substances(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[tuple[Substance, Decimal]]:
    """Substances already booked in for this study, in register order, paired
    with how much of each this study itself has drawn.

    That amount is this study's own slice of the ledger — usages recorded
    with THIS study's id, summed — not the substance's register-wide total,
    which a substance linked to several studies would otherwise mix together.
    An open checkout (no `ending_weight` yet) contributes nothing until it
    closes, matching `SubstanceUsage.amount_removed`'s own rule.
    """
    get_or_404(db, Study, study_id, company_id, label="Study")
    substances = _list_substances(db, company_id=company_id, study_id=study_id)
    if not substances:
        return []

    usage_totals = (
        db.query(
            SubstanceUsage.substance_id,
            func.sum(SubstanceUsage.starting_weight - SubstanceUsage.ending_weight),
        )
        .filter(
            SubstanceUsage.company_id == company_id,
            SubstanceUsage.study_id == study_id,
            SubstanceUsage.substance_id.in_([s.id for s in substances]),
            SubstanceUsage.ending_weight.isnot(None),
        )
        .group_by(SubstanceUsage.substance_id)
        .all()
    )
    used_by_substance: dict[UUID, Decimal] = {
        substance_id: total for substance_id, total in usage_totals
    }
    return [
        (substance, used_by_substance.get(substance.id, Decimal(0)))
        for substance in substances
    ]


def search_linkable_substances(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    q: str | None = None,
    limit: int = 20,
) -> list[Substance]:
    """Substances this study could still be booked onto — the register minus
    whatever it already has, so a picked result is never a no-op link."""
    get_or_404(db, Study, study_id, company_id, label="Study")
    already_linked = {
        s.id for s in _list_substances(db, company_id=company_id, study_id=study_id)
    }
    results = _list_substances(db, company_id=company_id, q=q)
    return [s for s in results if s.id not in already_linked][:limit]


def _substance_with_links(
    db: Session, substance_id: UUID, *, company_id: UUID
) -> Substance:
    substance = (
        scoped(db, Substance, company_id)
        .options(selectinload(Substance.study_links))
        .filter(Substance.id == substance_id)
        .first()
    )
    if substance is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Substance not found"},
        )
    return substance


def link_substance(
    db: Session, study_id: UUID, substance_id: UUID, *, company_id: UUID
) -> Substance:
    """Book an existing substance onto this study. Idempotent — booking one
    already linked just confirms the existing link rather than erroring, since
    two coordinators clicking the same pick a moment apart is routine, not a
    conflict worth surfacing."""
    get_or_404(db, Study, study_id, company_id, label="Study")
    substance = _substance_with_links(db, substance_id, company_id=company_id)

    already_linked = any(link.study_id == study_id for link in substance.study_links)
    if not already_linked:
        substance.study_links.append(
            SubstanceStudyLink(company_id=company_id, study_id=study_id)
        )
        safe_commit(db)
        db.refresh(substance)
    return substance


def unlink_substance(
    db: Session, study_id: UUID, substance_id: UUID, *, company_id: UUID
) -> None:
    link = (
        scoped(db, SubstanceStudyLink, company_id)
        .filter(
            SubstanceStudyLink.study_id == study_id,
            SubstanceStudyLink.substance_id == substance_id,
        )
        .first()
    )
    if link is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "This substance isn't booked onto this study",
            },
        )
    db.delete(link)
    safe_commit(db)
