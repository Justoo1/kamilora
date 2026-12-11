"""Animal groups — the dosing groups on a study."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.delete_guard import assert_not_referenced

from ..models import AnimalGroup, ReferenceDomain, ReferenceValue, Study
from . import chatter_log
from ._scope import get_or_404, scoped

ENTITY = "sr_animal_group"


def list_groups(db: Session, study_id: UUID, *, company_id: UUID) -> list[AnimalGroup]:
    get_or_404(db, Study, study_id, company_id, label="Study")
    return (
        scoped(db, AnimalGroup, company_id)
        .filter(AnimalGroup.study_id == study_id)
        .order_by(AnimalGroup.sequence, AnimalGroup.name)
        .all()
    )


def _validate_species(
    db: Session, *, company_id: UUID, species_id: UUID | None
) -> None:
    if species_id is None:
        return
    value = get_or_404(db, ReferenceValue, species_id, company_id, label="Species")
    if value.domain != ReferenceDomain.species.value:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "animal_group.not_a_species",
                "message": (
                    f"species_id must reference a 'species' value, got '{value.domain}'"
                ),
            },
        )


def create_group(
    db: Session, study_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> AnimalGroup:
    get_or_404(db, Study, study_id, company_id, label="Study")
    payload = data.model_dump(exclude_unset=True)
    _validate_species(db, company_id=company_id, species_id=payload.get("species_id"))

    group = AnimalGroup(company_id=company_id, study_id=study_id, **payload)
    db.add(group)
    safe_flush(db)
    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        what=f"Animal group “{group.name}”",
    )
    safe_commit(db)
    db.refresh(group)
    return group


def create_groups_in_bulk(
    db: Session, study_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> list[AnimalGroup]:
    """Create N identically-sized groups at once.

    The legacy system had a wizard for exactly this, because a design of "four
    groups of ten" is typed far more often than four distinct groups are.
    Numbering continues from the highest existing group rather than restarting,
    so adding a recovery group to an existing design does not collide.
    """
    get_or_404(db, Study, study_id, company_id, label="Study")
    _validate_species(db, company_id=company_id, species_id=data.species_id)

    existing = list_groups(db, study_id, company_id=company_id)
    taken = {group.name for group in existing}
    next_sequence = max((group.sequence for group in existing), default=0) + 10

    created: list[AnimalGroup] = []
    index = 1

    for offset in range(data.count):
        # Skip names already in use, so a second run tops the design up instead
        # of failing on the unique constraint half way through.
        while f"{data.name_prefix} {index}" in taken:
            index += 1
        name = f"{data.name_prefix} {index}"
        taken.add(name)

        group = AnimalGroup(
            company_id=company_id,
            study_id=study_id,
            name=name,
            species_id=data.species_id,
            male_count=data.male_count,
            female_count=data.female_count,
            sequence=next_sequence + offset * 10,
        )
        db.add(group)
        created.append(group)
        index += 1

    safe_flush(db)
    # One note for the batch: the act was "lay out the groups", not twenty
    # separate decisions.
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        body=(
            f"{len(created)} animal group(s) created: "
            + ", ".join(group.name for group in created)
        ),
    )
    safe_commit(db)
    for group in created:
        db.refresh(group)
    return created


def update_group(
    db: Session,
    study_id: UUID,
    group_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> AnimalGroup:
    group = get_or_404(db, AnimalGroup, group_id, company_id, label="Animal group")
    if group.study_id != study_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Animal group not found on this study",
            },
        )

    payload = data.model_dump(exclude_unset=True)
    if "species_id" in payload:
        _validate_species(db, company_id=company_id, species_id=payload["species_id"])

    changes: dict[str, tuple[object, object]] = {}
    for field, new in payload.items():
        old = getattr(group, field)
        if old != new:
            changes[field] = (old, new)
            setattr(group, field, new)

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study_id,
        changes=changes,
        actor_id=actor_id,
        what=f"Animal group “{group.name}”",
        obj=group,
    )
    safe_commit(db)
    db.refresh(group)
    return group


def delete_group(
    db: Session,
    study_id: UUID,
    group_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    group = get_or_404(db, AnimalGroup, group_id, company_id, label="Animal group")
    if group.study_id != study_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Animal group not found on this study",
            },
        )
    # PpsLineAnimalGroup is CASCADE but is a real dosing/observation-schedule
    # association, not this group's own composition.
    assert_not_referenced(
        db,
        ENTITY,
        group.id,
        label="This animal group",
        include_cascade=("sr_pps_line_animal_group",),
    )

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        what=f"Animal group “{group.name}”",
    )
    db.delete(group)
    safe_commit(db)
