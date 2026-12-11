"""Link deviations to studies that reached Study Radar after them.

A deviation raised against a study Kamilora does not have yet keeps the study's
number (``Deviation.study_number``, typed on the form or brought over by the
Odoo import). Once Study Radar holds a study with that number, this links the
two: the study, and its Study Director where the deviation has none and is not
a method deviation (the same rule as choosing the study by hand). Each link is
written to the deviation's history.

Runs nightly (``tasks.py::link_pending_studies``) and on demand
(``scripts/deviation_tracker/link_studies.py``, ``make prod-dvt-link-studies``).
Study Radar knows nothing of this: the dependency stays one way.

A completed deviation is linked too. The link completes a reference the record
already made by number; it changes nothing a signature covers.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.study_radar.models import Study

from ..domain.state_machine import DeviationSecondaryClassification
from ..models import Deviation
from . import chatter_log

ENTITY_TYPE = "dvt_deviation"


@dataclass
class StudyLink:
    deviation_number: str
    study_number: str
    study_director_filled: bool


def pending(db: Session, *, company_id: UUID | None = None) -> list[Deviation]:
    """Deviations naming a study by number with no study linked."""
    query = db.query(Deviation).filter(
        Deviation.study_id.is_(None),
        Deviation.study_number.isnot(None),
        func.trim(Deviation.study_number) != "",
    )
    if company_id is not None:
        query = query.filter(Deviation.company_id == company_id)
    return query.order_by(Deviation.deviation_number).all()


def link_pending_studies(
    db: Session, *, company_id: UUID | None = None
) -> list[StudyLink]:
    """Link every pending deviation whose study is now in Study Radar
    (matched by number, case and surrounding spaces ignored, within its own
    company). Flushes; the caller commits — or rolls back, for a dry run."""
    linked: list[StudyLink] = []
    for deviation in pending(db, company_id=company_id):
        number = deviation.study_number.strip()
        study = (
            db.query(Study)
            .filter(
                Study.company_id == deviation.company_id,
                func.lower(func.trim(Study.study_number)) == number.lower(),
            )
            .first()
        )
        if study is None:
            continue
        deviation.study_id = study.id
        deviation.study_number = study.study_number
        fill_director = (
            deviation.study_director_id is None
            and study.study_director_id is not None
            and deviation.secondary_classification
            is not DeviationSecondaryClassification.method
        )
        if fill_director:
            deviation.study_director_id = study.study_director_id
        chatter_log.log(
            db,
            company_id=deviation.company_id,
            res_model=ENTITY_TYPE,
            res_id=deviation.id,
            body=(
                f"Study {study.study_number} linked: it is now in Projects, "
                "and this deviation named it by number."
                + (" Study Director filled from the study." if fill_director else "")
            ),
            is_system=True,
        )
        linked.append(
            StudyLink(deviation.deviation_number, study.study_number, fill_director)
        )
    db.flush()
    return linked
