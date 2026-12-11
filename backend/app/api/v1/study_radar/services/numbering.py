"""Study number generation (spec 5.2).

The format is ``SCYY-NNNS``: study code, site, two-digit year, then a counter
and the species digit. ``domain/numbering.py`` composes the string; this module
supplies the parts and draws the counter.

The legacy generator is the bug this replaces. Past 999 it wrote
``number_next_actual = 2`` and returned the literal string ``"001"``, so the
next number it handed out collided with one already issued — and no unique
constraint existed to catch it. Three things prevent that here:

* the counter comes from the platform's ``no_gap`` sequence, drawn under a row
  lock, so concurrent draws cannot return the same number;
* the sequence is year-scoped, so the reset that used to be done by hand
  happens as a consequence of the date rather than as a branch someone wrote;
* ``sr_study.study_number`` carries a unique index, so a number that somehow
  duplicated would be refused by the database rather than stored.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services

from ..domain.errors import DomainError
from ..domain.numbering import format_study_number
from ..models import ReferenceValue, Study, StudyDesign
from . import chatter_log

#: The sequence code seeded in ``sequences/seed.py``.
SEQUENCE_CODE = "sr_study"

#: The design fields a number is built from, and the label to complain with.
REQUIRED_PARTS: tuple[tuple[str, str], ...] = (
    ("study_code_id", "study code"),
    ("site_id", "site"),
    ("species_id", "species"),
)


def missing_parts(design: StudyDesign | None) -> list[str]:
    """Which of study code, site and species are still unset.

    Returned as a list rather than a bool so the UI can say precisely what is
    missing — the legacy system had a whole computed field
    (``reason_for_blank_study_number``) doing this by string concatenation.
    """
    if design is None:
        return [label for _, label in REQUIRED_PARTS]
    return [label for field, label in REQUIRED_PARTS if getattr(design, field) is None]


def _number_value(db: Session, value_id: UUID, label: str) -> int:
    """The single digit a reference value contributes to a study number."""
    value = db.query(ReferenceValue).filter(ReferenceValue.id == value_id).first()
    if value is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "study_number.unknown_part",
                "message": f"the selected {label} no longer exists",
            },
        )
    raw = (value.extra or {}).get("number_value")
    if raw is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "study_number.part_has_no_number",
                "message": (
                    f"the {label} '{value.code}' has no number_value configured, "
                    "so it cannot appear in a study number"
                ),
            },
        )
    return int(raw)


def generate_study_number(
    db: Session,
    study: Study,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
    draw_date: date | None = None,
    reason: str | None = None,
) -> str:
    """Assign ``study.study_number``, or return the one already assigned.

    Idempotent: a study that already has a number keeps it. Re-issuing would
    orphan every document, sample and invoice that quotes the old one.
    """
    if study.study_number:
        return study.study_number

    design = study.design
    missing = missing_parts(design)
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "study_number.incomplete",
                "message": (
                    "a study number needs " + ", ".join(missing) + " to be set first"
                ),
                "missing": missing,
            },
        )

    when = draw_date or date.today()
    draw = sequence_services.next_by_code(db, company_id, SEQUENCE_CODE, draw_date=when)
    if draw is None:
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "study_number.sequence_missing",
                "message": (
                    f"no '{SEQUENCE_CODE}' sequence is configured for this company"
                ),
            },
        )

    try:
        number = format_study_number(
            study_code_number=_number_value(db, design.study_code_id, "study code"),
            site_number=_number_value(db, design.site_id, "site"),
            species_number=_number_value(db, design.species_id, "species"),
            year=when.year,
            counter=draw.number,
        )
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    study.study_number = number

    # A regulated field, so the reason that justified it is recorded with it.
    # The unique index is the backstop: if this number somehow duplicated, the
    # commit fails as a 409 through safe_commit rather than storing it.
    #
    # Explicit rather than left to `Study.__chatter_track__`, because the
    # listener would post the number without the reason beside it.
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        body=(
            f"Study number assigned: {number}\nReason: "
            + (reason or "Study number generated on reaching Won.")
        ),
    )
    db.flush()
    return number
