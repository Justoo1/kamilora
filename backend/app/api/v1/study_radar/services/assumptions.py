"""Costing assumptions: study-type defaults, and one study's own (spec 4.2).

A study's assumptions are **copied** from the defaults for its type, not
referenced. Editing the default later must not restate what a sponsor already
agreed to -- which is exactly what a shared reference would do, silently and
retroactively, to every study ever quoted.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..models import Study, StudyAssumption
from . import chatter_log
from ._scope import get_or_404, scoped

ENTITY = "sr_study_assumption"


def _log(db, *, company_id, study_id, actor_id, body) -> None:
    """Post to the study's thread, when there is a study.

    An assumption with no ``study_id`` is a study-type default -- configuration
    rather than the history of any one study -- and has no thread to belong to.
    Changes to those are visible in the configuration screen that owns them.
    """
    if study_id is None:
        return
    chatter_log.log(
        db, company_id=company_id, res_id=study_id, actor_id=actor_id, body=body
    )


ASSUMPTION_WRITABLE = frozenset({"text_body", "sequence", "study_type_id"})


def list_assumptions(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID | None = None,
    study_type_id: UUID | None = None,
    defaults_only: bool = False,
) -> list[StudyAssumption]:
    query = scoped(db, StudyAssumption, company_id)
    if defaults_only:
        query = query.filter(StudyAssumption.is_default.is_(True))
    elif study_id is not None:
        query = query.filter(StudyAssumption.study_id == study_id)
    if study_type_id is not None:
        query = query.filter(StudyAssumption.study_type_id == study_type_id)
    return query.order_by(StudyAssumption.sequence).all()


def create_assumption(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> StudyAssumption:
    payload = data.model_dump(exclude_unset=True)
    study_id = payload.get("study_id")
    is_default = payload.get("is_default", False)

    # The CHECK says the same thing, but a 422 naming the rule beats a 409
    # quoting a constraint name.
    if is_default and study_id is not None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "assumption.default_has_no_study",
                "message": (
                    "A default assumption belongs to a study type, not to a "
                    "study. Drop study_id, or clear is_default."
                ),
            },
        )
    if not is_default and study_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "assumption.needs_a_study",
                "message": (
                    "An assumption belongs to a study unless it is a study-type "
                    "default."
                ),
            },
        )
    if study_id is not None:
        get_or_404(db, Study, study_id, company_id, label="Study")

    assumption = StudyAssumption(company_id=company_id, **payload)
    db.add(assumption)
    safe_flush(db)

    _log(
        db,
        company_id=company_id,
        study_id=assumption.study_id,
        actor_id=actor_id,
        body=f"Assumption added: {assumption.text_body[:120]}",
    )
    safe_commit(db)
    db.refresh(assumption)
    return assumption


def copy_defaults_to_study(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[StudyAssumption]:
    """Give a study its study type's default assumptions.

    Idempotent by text: re-running adds only the defaults the study does not
    already carry, so a default added after quotation can be pulled in without
    duplicating the rest.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    study_type_id = study.design.type_id if study.design else None

    # A default with no study type applies to every type, matching the invoice
    # templates. The alternative -- requiring each type to be listed -- means
    # adding a study type silently stops carrying the standard assumptions, and
    # nobody notices until a quotation goes out without them.
    defaults = (
        scoped(db, StudyAssumption, company_id)
        .filter(
            StudyAssumption.is_default.is_(True),
            or_(
                StudyAssumption.study_type_id.is_(None),
                StudyAssumption.study_type_id == study_type_id,
            ),
        )
        .order_by(StudyAssumption.sequence)
        .all()
    )
    if not defaults:
        return list_assumptions(db, company_id=company_id, study_id=study_id)

    existing = {
        a.text_body
        for a in list_assumptions(db, company_id=company_id, study_id=study_id)
    }
    created: list[StudyAssumption] = []
    for default in defaults:
        if default.text_body in existing:
            continue
        copy = StudyAssumption(
            company_id=company_id,
            study_id=study_id,
            study_type_id=default.study_type_id,
            text_body=default.text_body,
            is_default=False,
            sequence=default.sequence,
        )
        db.add(copy)
        created.append(copy)

    if not created:
        return list_assumptions(db, company_id=company_id, study_id=study_id)

    safe_flush(db)
    _log(
        db,
        company_id=company_id,
        study_id=study_id,
        actor_id=actor_id,
        body=(f"{len(created)} assumption(s) copied from the study type's defaults."),
    )
    safe_commit(db)
    return list_assumptions(db, company_id=company_id, study_id=study_id)


def update_assumption(
    db: Session,
    assumption_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyAssumption:
    assumption = get_or_404(
        db, StudyAssumption, assumption_id, company_id, label="Assumption"
    )
    payload = data.model_dump(exclude_unset=True)

    rejected = set(payload) - ASSUMPTION_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "assumption.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". Whether an assumption is a default is decided when it "
                    "is created."
                ),
                "fields": sorted(rejected),
            },
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(assumption, field)
        if old != new:
            changes[field] = (old, new)
            setattr(assumption, field, new)

    if changes:
        lines = "\n".join(
            f"{field}: {chatter_log.resolve(db, assumption, field, old)} → "
            f"{chatter_log.resolve(db, assumption, field, new)}"
            for field, (old, new) in changes.items()
        )
        _log(
            db,
            company_id=company_id,
            study_id=assumption.study_id,
            actor_id=actor_id,
            body=f"Assumption updated.\n{lines}",
        )
    safe_commit(db)
    db.refresh(assumption)
    return assumption


def delete_assumption(
    db: Session, assumption_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    assumption = get_or_404(
        db, StudyAssumption, assumption_id, company_id, label="Assumption"
    )
    _log(
        db,
        company_id=company_id,
        study_id=assumption.study_id,
        actor_id=actor_id,
        body=f"Assumption deleted: {assumption.text_body[:120]}",
    )
    db.delete(assumption)
    safe_commit(db)
