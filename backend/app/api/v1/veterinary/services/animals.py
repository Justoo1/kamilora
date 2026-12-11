"""Animals, as the veterinary module sees them.

Reads test_management's own tables; never writes them except through that
module's services (weights in `clinical.py`, treatment mirrors in
`treatments.py`). Vet staff do not need test_management permissions to pick an
animal — this projection is gated on veterinary `read` instead.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..models import (
    OPEN_CASE_STATES,
    EndpointLevel,
    PlanStatus,
    VetCase,
    VetCaseAnimal,
    VetEndpointScore,
    VetTreatmentPlan,
)
from ..schemas import AnimalOption, AnimalSummary, NamedRef, WeightPoint
from .common import get_scoped, ilike_any, study_ref, today, user_ref

#: The baseline an endpoint compares against is the animal's peak weight over
#: this window — "≥20% loss" in every humane-endpoint policy is loss from a
#: healthy reference, and the peak of the recent past is the closest thing the
#: colony record holds to one.
BASELINE_WINDOW_DAYS = 60


def _models():
    from api.v1.test_management.models import (
        Location,
        StudyAssignment,
        TestSystem,
        Weight,
    )

    return TestSystem, Location, StudyAssignment, Weight


def get_animal(db: Session, animal_id: UUID, *, company_id: UUID):
    TestSystem, *_ = _models()
    return get_scoped(db, TestSystem, animal_id, company_id=company_id, label="Animal")


def resolve_animals(db: Session, animal_ids: list[UUID], *, company_id: UUID) -> list:
    """In the caller's order, de-duplicated; any id from another tenant is a
    404 rather than a silent drop."""
    TestSystem, *_ = _models()
    unique = list(dict.fromkeys(animal_ids))
    rows = (
        db.query(TestSystem)
        .filter(TestSystem.id.in_(unique), TestSystem.company_id == company_id)
        .all()
    )
    by_id = {r.id: r for r in rows}
    missing = [i for i in unique if i not in by_id]
    if missing:
        from .common import not_found

        raise not_found("Animal")
    return [by_id[i] for i in unique]


def active_studies(db: Session, animal_ids: list[UUID], *, company_id: UUID) -> dict:
    """The study each animal is on today: an assignment not yet closed (or
    closing today or later), latest-initiated wins."""
    _, _, StudyAssignment, _ = _models()
    if not animal_ids:
        return {}
    on = today()
    rows = (
        db.query(StudyAssignment)
        .filter(
            StudyAssignment.company_id == company_id,
            StudyAssignment.test_system_id.in_(animal_ids),
            StudyAssignment.study_reference_id.isnot(None),
            or_(StudyAssignment.closed_on.is_(None), StudyAssignment.closed_on >= on),
            or_(
                StudyAssignment.initiated_on.is_(None),
                StudyAssignment.initiated_on <= on,
            ),
        )
        .order_by(StudyAssignment.initiated_on.desc().nulls_last())
        .all()
    )
    out: dict = {}
    for row in rows:
        out.setdefault(row.test_system_id, row.study)
    return out


def _rooms_by_id(db: Session, room_ids) -> dict:
    from api.v1.facility.models import Room

    ids = {r for r in room_ids if r}
    if not ids:
        return {}
    return {r.id: r for r in db.query(Room).filter(Room.id.in_(ids)).all()}


def to_options(db: Session, animals: list, *, company_id: UUID) -> list[AnimalOption]:
    studies = active_studies(db, [a.id for a in animals], company_id=company_id)
    rooms = _rooms_by_id(db, [a.location.room_id for a in animals if a.location])
    out = []
    for a in animals:
        room = rooms.get(a.location.room_id) if a.location else None
        out.append(
            AnimalOption(
                id=a.id,
                name=a.name,
                chip_id=a.chip_id,
                species=a.species.name if a.species else None,
                sex=a.sex.value if a.sex else None,
                location=a.location.name if a.location else None,
                room_id=room.id if room else None,
                room=room.name if room else None,
                study=study_ref(studies.get(a.id)),
                is_active=bool(a.is_active) and a.date_of_death is None,
            )
        )
    return out


def animal_options(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    room_id: UUID | None = None,
    location_id: UUID | None = None,
    ids: list[UUID] | None = None,
    limit: int = 30,
) -> list[AnimalOption]:
    TestSystem, Location, _, _ = _models()
    query = db.query(TestSystem).filter(TestSystem.company_id == company_id)
    if ids:
        query = query.filter(TestSystem.id.in_(ids))
    else:
        query = query.filter(
            TestSystem.is_active.is_(True), TestSystem.date_of_death.is_(None)
        )
    match = ilike_any(q, TestSystem.name, TestSystem.chip_id)
    if match is not None:
        query = query.filter(match)
    if location_id:
        query = query.filter(TestSystem.location_id == location_id)
    if room_id:
        query = query.join(Location, TestSystem.location_id == Location.id).filter(
            Location.room_id == room_id
        )
    rows = query.order_by(TestSystem.name).limit(limit).all()
    return to_options(db, rows, company_id=company_id)


def location_options(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[NamedRef]:
    _, Location, _, _ = _models()
    query = db.query(Location).filter(
        Location.company_id == company_id, Location.is_active.is_(True)
    )
    match = ilike_any(q, Location.name)
    if match is not None:
        query = query.filter(match)
    return [
        NamedRef(id=r.id, name=r.name) for r in query.order_by(Location.name).limit(50)
    ]


def animals_in_room(db: Session, room_id: UUID, *, company_id: UUID) -> list:
    TestSystem, Location, _, _ = _models()
    return (
        db.query(TestSystem)
        .join(Location, TestSystem.location_id == Location.id)
        .filter(
            TestSystem.company_id == company_id,
            TestSystem.is_active.is_(True),
            TestSystem.date_of_death.is_(None),
            Location.room_id == room_id,
        )
        .order_by(Location.name, TestSystem.name)
        .all()
    )


def animal_source(animal) -> str | None:
    """The addon's `animal_owner`. It tested `born_in_house` on the *task*
    (`hasattr(record, 'born_in_house')`), which never has one, so every
    in-house animal showed its vendor — or nothing. Read off the animal."""
    if animal is None:
        return None
    if animal.born_in_house:
        return "Born in house"
    return animal.vendor.name if animal.vendor else None


def weight_series(db: Session, animal_id: UUID, *, company_id: UUID, limit: int = 30):
    *_, Weight = _models()
    rows = (
        db.query(Weight)
        .filter(Weight.company_id == company_id, Weight.test_system_id == animal_id)
        .order_by(Weight.weighed_on.desc(), Weight.created_at.desc())
        .limit(limit)
        .all()
    )
    return list(reversed(rows))


#: A weight this far (either way) from the animal's last one is far more often
#: a slip — a missed decimal point, kilograms typed as grams — than a real
#: change, and once signed it lands in the colony record and drives
#: weight-loss scoring. It is not refused (a sick animal can lose a lot), only
#: saved once the person confirms it.
WEIGHT_CHANGE_CONFIRM_PCT = Decimal(50)
#: An animal with no weight of its own is compared with the lightest and
#: heaviest weights recorded for its species, with this much room either way.
SPECIES_RANGE_FACTOR = Decimal(2)

WEIGHT_CONFIRM_CODE = "weight_needs_confirmation"


def _grams(value) -> str:
    return f"{Decimal(value).normalize():,f} g"


def weight_doubt(
    db: Session, animal, grams: Decimal, *, company_id: UUID
) -> str | None:
    """Why `grams` looks implausible for this animal, or None when it doesn't."""
    TestSystem, *_, Weight = _models()
    grams = Decimal(grams)
    last = (
        db.query(Weight)
        .filter(Weight.company_id == company_id, Weight.test_system_id == animal.id)
        .order_by(Weight.weighed_on.desc(), Weight.created_at.desc())
        .first()
    )
    if last is not None and last.grams:
        previous = Decimal(last.grams)
        change = (grams - previous) / previous * 100
        if abs(change) <= WEIGHT_CHANGE_CONFIRM_PCT:
            return None
        direction = "more" if change > 0 else "less"
        return (
            f"{_grams(grams)} is {abs(change):,.0f}% {direction} than "
            f"{animal.name}'s last weight ({_grams(previous)}). Check the value, "
            "or confirm it is right."
        )
    if animal.species_id is None:
        return None
    low, high = (
        db.query(func.min(Weight.grams), func.max(Weight.grams))
        .join(TestSystem, TestSystem.id == Weight.test_system_id)
        .filter(
            Weight.company_id == company_id,
            TestSystem.species_id == animal.species_id,
            Weight.test_system_id != animal.id,
        )
        .one()
    )
    if low is None or high is None:
        return None
    if (
        Decimal(low) / SPECIES_RANGE_FACTOR
        <= grams
        <= Decimal(high) * SPECIES_RANGE_FACTOR
    ):
        return None
    species = animal.species.name if animal.species else "this species"
    return (
        f"{_grams(grams)} is outside the weights recorded for {species} "
        f"({_grams(low)} to {_grams(high)}). Check the value, or confirm it is right."
    )


def check_weight(
    db: Session,
    animal,
    grams: Decimal | None,
    *,
    company_id: UUID,
    confirmed: bool,
    field: str = "weight_grams",
) -> None:
    """Refuse an implausible weight until the person confirms it. The error
    carries `WEIGHT_CONFIRM_CODE` so the form can offer "save it anyway"."""
    if grams is None or confirmed:
        return
    doubt = weight_doubt(db, animal, grams, company_id=company_id)
    if doubt:
        raise HTTPException(
            status_code=422,
            detail={
                "message": doubt,
                "code": WEIGHT_CONFIRM_CODE,
                "fields": {field: doubt},
            },
        )


def baseline_and_current(series) -> tuple[Decimal | None, Decimal | None]:
    if not series:
        return None, None
    current = Decimal(series[-1].grams)
    cutoff = series[-1].weighed_on - timedelta(days=BASELINE_WINDOW_DAYS)
    window = [Decimal(w.grams) for w in series if w.weighed_on >= cutoff]
    return (max(window) if window else current), current


def weight_loss_pct(
    baseline: Decimal | None, current: Decimal | None
) -> Decimal | None:
    if not baseline or current is None:
        return None
    return ((baseline - current) / baseline * 100).quantize(Decimal("0.01"))


def weight_level(loss_pct: Decimal | None, settings) -> EndpointLevel:
    if loss_pct is None:
        return EndpointLevel.normal
    if loss_pct >= settings.weight_loss_critical_pct:
        return EndpointLevel.critical
    if loss_pct >= settings.weight_loss_warn_pct:
        return EndpointLevel.warn
    return EndpointLevel.normal


def summary(db: Session, animal_id: UUID, *, company_id: UUID) -> AnimalSummary:
    from .config import get_settings

    animal = get_animal(db, animal_id, company_id=company_id)
    option = to_options(db, [animal], company_id=company_id)[0]
    settings = get_settings(db, company_id=company_id)

    series = weight_series(db, animal_id, company_id=company_id)
    baseline, current = baseline_and_current(series)
    loss = weight_loss_pct(baseline, current)
    latest_bcs = next(
        (w.bcs_score for w in reversed(series) if w.bcs_score is not None), None
    )

    latest_score = (
        db.query(VetEndpointScore)
        .filter(
            VetEndpointScore.company_id == company_id,
            VetEndpointScore.test_system_id == animal_id,
        )
        .order_by(VetEndpointScore.scored_at.desc())
        .first()
    )
    open_cases = (
        db.query(VetCase.id)
        .join(VetCaseAnimal, VetCaseAnimal.case_id == VetCase.id)
        .filter(
            VetCase.company_id == company_id,
            VetCaseAnimal.test_system_id == animal_id,
            VetCase.state.in_(OPEN_CASE_STATES),
        )
        .count()
    )
    active_plans = (
        db.query(VetTreatmentPlan.id)
        .filter(
            VetTreatmentPlan.company_id == company_id,
            VetTreatmentPlan.test_system_id == animal_id,
            VetTreatmentPlan.status == PlanStatus.active,
        )
        .count()
    )

    study = active_studies(db, [animal_id], company_id=company_id).get(animal_id)
    director = None
    if study is not None and study.study_director_id:
        from api.v1.users.models import User

        director = user_ref(
            db.query(User).filter(User.id == study.study_director_id).first()
        )

    age_days = (
        (date.today() - animal.date_of_birth).days if animal.date_of_birth else None
    )
    return AnimalSummary(
        **option.model_dump(),
        strain=animal.strain.name if animal.strain else None,
        date_of_birth=animal.date_of_birth,
        age_days=age_days,
        source=animal_source(animal),
        study_director=director,
        weights=[
            WeightPoint(weighed_on=w.weighed_on, grams=w.grams, bcs_score=w.bcs_score)
            for w in series
        ],
        current_weight_grams=current,
        baseline_weight_grams=baseline,
        weight_change_pct=(-loss if loss is not None else None),
        weight_alert=weight_level(loss, settings),
        latest_bcs=latest_bcs,
        endpoint_level=latest_score.level if latest_score else None,
        endpoint_total=latest_score.total if latest_score else None,
        open_case_count=open_cases,
        active_treatment_count=active_plans,
    )
