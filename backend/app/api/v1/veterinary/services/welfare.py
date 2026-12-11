"""Welfare monitoring: cage-side observations and humane-endpoint scoring.

Neither existed in the addon. Both follow the shape every IACUC sick-animal
policy describes: whoever finds the animal reports it in seconds, the
veterinary team triages, and a hard stop (moribund, ≥20% weight loss, can't
reach food or water) escalates without waiting for anybody to read an inbox.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from core.db import safe_commit
from core.sorting import apply_sort
from core.validators import field_error

from ..models import (
    OPEN_CASE_STATES,
    CasePriority,
    CaseSource,
    EndpointLevel,
    ObservationStatus,
    Severity,
    VetCareType,
    VetCase,
    VetCaseAnimal,
    VetClinicalSign,
    VetEndpointScore,
    VetObservation,
    VetObservationAnimal,
    VetObservationSign,
)
from ..schemas import (
    CaseAnimal,
    CaseCreate,
    ClinicalSignResponse,
    EndpointScoreCreate,
    EndpointScoreResponse,
    EndpointWatchRow,
    NamedRef,
    ObservationCreate,
    ObservationDismiss,
    ObservationEscalate,
    ObservationResponse,
)
from . import notifications as notify
from .animals import (
    baseline_and_current,
    check_weight,
    get_animal,
    resolve_animals,
    to_options,
    weight_loss_pct,
    weight_series,
)
from .cases import RES_MODEL as CASE_RES_MODEL
from .cases import Actor, _triage_recipients, create_case, get_case
from .common import (
    get_scoped,
    invalid,
    named,
    not_future,
    now,
    search_cond,
    user_label,
    user_ref,
)

OBS_RES_MODEL = "veterinary_observation"

_SEVERITY_RANK = {Severity.mild: 0, Severity.moderate: 1, Severity.severe: 2}
_SEVERITY_PRIORITY = {
    Severity.mild: CasePriority.low,
    Severity.moderate: CasePriority.medium,
    Severity.severe: CasePriority.high,
}


def _care_type_by_code(db: Session, company_id: UUID, *codes: str) -> VetCareType:
    for code in codes:
        row = (
            db.query(VetCareType)
            .filter(
                VetCareType.company_id == company_id,
                VetCareType.code == code,
                VetCareType.active.is_(True),
            )
            .first()
        )
        if row is not None:
            return row
    row = (
        db.query(VetCareType)
        .filter(VetCareType.company_id == company_id, VetCareType.active.is_(True))
        .order_by(VetCareType.sequence)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=409, detail="No care types are configured.")
    return row


# ── Observations ─────────────────────────────────────────────────────────


def _obs_response(obs: VetObservation) -> ObservationResponse:
    signs = [link.sign for link in obs.sign_links if link.sign]
    animals = []
    for link in obs.animal_links:
        a = link.test_system
        if a is not None:
            animals.append(
                CaseAnimal(
                    id=a.id,
                    name=a.name,
                    species=a.species.name if a.species else None,
                    sex=a.sex.value if a.sex else None,
                    location=a.location.name if a.location else None,
                )
            )
    case = NamedRef(id=obs.case.id, name=obs.case.number) if obs.case else None
    return ObservationResponse(
        id=obs.id,
        observed_at=obs.observed_at,
        reported_by=user_ref(obs.reported_by),
        animals=animals,
        location=named(obs.location),
        room=named(obs.room),
        signs=[ClinicalSignResponse.model_validate(s) for s in signs],
        severity=obs.severity,
        notes=obs.notes,
        status=obs.status,
        case=case,
        resolved_by=user_ref(obs.resolved_by),
        resolved_at=obs.resolved_at,
        resolution_note=obs.resolution_note,
        has_critical_sign=any(s.is_critical for s in signs),
    )


def observation_responses(rows: list[VetObservation]) -> list[ObservationResponse]:
    return [_obs_response(r) for r in rows]


def _observation_sort_columns() -> dict:
    """Click-a-heading sort keys for the cage-side report list. Severity sorts
    by rank (mild < moderate < severe), not alphabetically."""
    from sqlalchemy import case as sa_case
    from sqlalchemy import func, select

    from api.v1.test_management.models import TestSystem

    first_animal = (
        select(func.min(func.lower(TestSystem.name)))
        .join(
            VetObservationAnimal,
            VetObservationAnimal.test_system_id == TestSystem.id,
        )
        .where(VetObservationAnimal.observation_id == VetObservation.id)
        .scalar_subquery()
    )
    return {
        "observed_at": VetObservation.observed_at,
        "severity": sa_case(
            (VetObservation.severity == Severity.severe, 2),
            (VetObservation.severity == Severity.moderate, 1),
            else_=0,
        ),
        "status": VetObservation.status,
        "animal": first_animal,
    }


def list_observations_query(
    db: Session,
    *,
    company_id: UUID,
    status: ObservationStatus | None = None,
    severity: Severity | None = None,
    animal_id: UUID | None = None,
    date_from=None,
    date_to=None,
    q: str | None = None,
    sort: str | None = None,
) -> Query:
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To date must be on or after From date.")
    query = db.query(VetObservation).filter(VetObservation.company_id == company_id)
    if status:
        query = query.filter(VetObservation.status == status)
    if severity:
        query = query.filter(VetObservation.severity == severity)
    if animal_id:
        query = query.filter(
            VetObservation.id.in_(
                db.query(VetObservationAnimal.observation_id).filter(
                    VetObservationAnimal.test_system_id == animal_id
                )
            )
        )
    if date_from:
        query = query.filter(VetObservation.observed_at >= date_from)
    if date_to:
        query = query.filter(VetObservation.observed_at <= date_to)
    if q and q.strip():
        from api.v1.test_management.models import Location, TestSystem

        by_animal = (
            db.query(VetObservationAnimal.observation_id)
            .join(TestSystem, TestSystem.id == VetObservationAnimal.test_system_id)
            .filter(search_cond(q, TestSystem.name, TestSystem.chip_id))
        )
        by_sign = (
            db.query(VetObservationSign.observation_id)
            .join(VetClinicalSign, VetClinicalSign.id == VetObservationSign.sign_id)
            .filter(search_cond(q, VetClinicalSign.name))
        )
        by_cage = db.query(Location.id).filter(search_cond(q, Location.name))
        query = query.filter(
            or_(
                search_cond(q, VetObservation.notes),
                VetObservation.id.in_(by_animal),
                VetObservation.id.in_(by_sign),
                VetObservation.location_id.in_(by_cage),
            )
        )
    return apply_sort(
        query,
        sort,
        _observation_sort_columns(),
        default=VetObservation.observed_at.desc(),
        tiebreak=VetObservation.id.desc(),
    )


def get_observation(db: Session, obs_id: UUID, *, company_id: UUID) -> VetObservation:
    return get_scoped(
        db, VetObservation, obs_id, company_id=company_id, label="Observation"
    )


def create_observation(
    db: Session,
    data: ObservationCreate,
    *,
    company_id: UUID,
    actor: Actor,
    commit_notify: bool = True,
) -> VetObservation:
    if not data.animal_ids and not data.location_id and not data.room_id:
        raise field_error("animal_ids", "Say which animal, cage or room this is about.")
    if not data.sign_ids and not (data.notes or "").strip():
        raise field_error("notes", "Pick at least one sign or describe what you saw.")
    not_future(
        db,
        data.observed_at,
        company_id=company_id,
        label="Observed at",
        field="observed_at",
    )
    animals = (
        resolve_animals(db, data.animal_ids, company_id=company_id)
        if data.animal_ids
        else []
    )
    location_id = data.location_id
    room_id = data.room_id
    if location_id:
        from api.v1.test_management.models import Location

        loc = get_scoped(db, Location, location_id, company_id=company_id, label="Cage")
        room_id = room_id or loc.room_id
    elif animals and animals[0].location is not None:
        location_id = animals[0].location_id
        room_id = room_id or animals[0].location.room_id
    if room_id:
        from api.v1.facility.models import Room

        get_scoped(db, Room, room_id, company_id=company_id, label="Room")

    signs: list[VetClinicalSign] = []
    if data.sign_ids:
        signs = (
            db.query(VetClinicalSign)
            .filter(
                VetClinicalSign.company_id == company_id,
                VetClinicalSign.id.in_(set(data.sign_ids)),
            )
            .all()
        )
        if len(signs) != len(set(data.sign_ids)):
            raise invalid("Unknown clinical sign.")

    severity = data.severity
    if severity is None:
        severity = max(
            (s.default_severity for s in signs),
            key=lambda v: _SEVERITY_RANK[v],
            default=Severity.mild,
        )
    critical = any(s.is_critical for s in signs)
    if critical:
        severity = Severity.severe

    obs = VetObservation(
        company_id=company_id,
        observed_at=data.observed_at or now(),
        reported_by_id=actor.user_id,
        location_id=location_id,
        room_id=room_id,
        severity=severity,
        notes=(data.notes or "").strip() or None,
        status=ObservationStatus.open,
    )
    db.add(obs)
    db.flush()
    for a in animals:
        obs.animal_links.append(
            VetObservationAnimal(
                company_id=company_id, test_system_id=a.id, test_system=a
            )
        )
    for s in signs:
        obs.sign_links.append(
            VetObservationSign(company_id=company_id, sign_id=s.id, sign=s)
        )
    safe_commit(db)
    db.refresh(obs)

    if not commit_notify:
        return obs

    sign_text = ", ".join(s.name for s in signs) or "see notes"
    where = ", ".join(a.name for a in animals) or (
        obs.location.name if obs.location else "a room"
    )
    recipients = _triage_recipients(db, company_id)
    notify.post_note(
        db,
        res_model=OBS_RES_MODEL,
        res_id=obs.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"{severity.value.title()} observation on {where}: {sign_text}.",
        mention_ids=recipients,
    )
    if critical and animals:
        escalate(
            db,
            obs.id,
            ObservationEscalate(priority=CasePriority.urgent),
            company_id=company_id,
            actor=actor,
            automatic=True,
        )
    elif severity == Severity.severe:
        notify.send_emails(
            db,
            company_id=company_id,
            user_ids=recipients,
            subject=f"Severe animal observation: {where}",
            build_html=lambda name: notify.render_email(
                heading=f"Severe observation: {where}",
                greeting=name,
                intro=f"{user_label(obs.reported_by) or 'A staff member'} reported a severe observation.",
                rows=[("Animal / cage", where), ("Signs", sign_text)],
                sections=[("Notes", obs.notes or "")],
            ),
        )
    db.refresh(obs)
    return obs


def escalate(
    db: Session,
    obs_id: UUID,
    data: ObservationEscalate,
    *,
    company_id: UUID,
    actor: Actor,
    automatic: bool = False,
) -> VetCase:
    obs = get_observation(db, obs_id, company_id=company_id)
    if obs.status != ObservationStatus.open:
        raise HTTPException(
            status_code=409, detail="This observation has already been triaged."
        )
    animal_ids = [link.test_system_id for link in obs.animal_links]
    if not animal_ids:
        raise invalid(
            "Add the animal(s) before escalating — a case needs at least one."
        )
    signs = [link.sign.name for link in obs.sign_links if link.sign]
    critical = any(link.sign.is_critical for link in obs.sign_links if link.sign)

    if data.care_type_id:
        care_type = get_scoped(
            db, VetCareType, data.care_type_id, company_id=company_id, label="Care type"
        )
    elif critical or obs.severity == Severity.severe:
        care_type = _care_type_by_code(db, company_id, "emergency", "checkup")
    else:
        care_type = _care_type_by_code(db, company_id, "checkup")

    priority = data.priority or (
        CasePriority.urgent if critical else _SEVERITY_PRIORITY[obs.severity]
    )
    description = data.description or "\n".join(
        part
        for part in (
            f"Reported {obs.observed_at:%d %b %Y %H:%M} UTC by {user_label(obs.reported_by) or 'staff'}.",
            f"Signs: {', '.join(signs)}." if signs else "",
            obs.notes or "",
        )
        if part
    )
    # Escalation is the vet's call (`treat`); an automatic escalation runs
    # with the reporter as requester, since they are the one who saw it.
    case = create_case(
        db,
        CaseCreate(
            care_type_id=care_type.id,
            animal_ids=animal_ids,
            description=description,
            title=f"{', '.join(signs[:3]) or 'Observation'}"[:255],
            priority=priority,
            assigned_to_id=data.assigned_to_id,
            room_id=obs.room_id,
            submit=True,
        ),
        company_id=company_id,
        actor=Actor(obs.reported_by_id or actor.user_id, actor.perms)
        if automatic
        else actor,
        source=CaseSource.observation,
    )
    obs.status = ObservationStatus.escalated
    obs.case_id = case.id
    obs.resolved_by_id = actor.user_id
    obs.resolved_at = now()
    obs.resolution_note = (
        "Escalated automatically — critical sign." if automatic else None
    )
    safe_commit(db)
    notify.post_note(
        db,
        res_model=OBS_RES_MODEL,
        res_id=obs.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"Escalated to case {case.number}.",
    )
    return case


def dismiss(
    db: Session,
    obs_id: UUID,
    data: ObservationDismiss,
    *,
    company_id: UUID,
    actor: Actor,
) -> VetObservation:
    obs = get_observation(db, obs_id, company_id=company_id)
    if obs.status != ObservationStatus.open:
        raise HTTPException(
            status_code=409, detail="This observation has already been triaged."
        )
    obs.status = ObservationStatus.no_action
    obs.resolved_by_id = actor.user_id
    obs.resolved_at = now()
    obs.resolution_note = (data.note or "").strip() or None
    safe_commit(db)
    db.refresh(obs)
    return obs


# ── Humane endpoints ─────────────────────────────────────────────────────


def _weight_loss_score(pct: Decimal | None, settings) -> int:
    if pct is None or pct <= 0:
        return 0
    if pct >= settings.weight_loss_critical_pct:
        return 3
    if pct >= settings.weight_loss_warn_pct:
        return 2
    if pct >= settings.weight_loss_warn_pct / 2:
        return 1
    return 0


def score_response(
    row: VetEndpointScore,
    escalated: VetCase | None = None,
    study_director: NamedRef | None = None,
) -> EndpointScoreResponse:
    return EndpointScoreResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        case_id=row.case_id,
        scored_at=row.scored_at,
        scored_by=user_ref(row.scored_by),
        appearance=row.appearance,
        behaviour=row.behaviour,
        hydration=row.hydration,
        respiration=row.respiration,
        body_condition=row.body_condition,
        weight_loss=row.weight_loss,
        baseline_weight_grams=row.baseline_weight_grams,
        current_weight_grams=row.current_weight_grams,
        weight_loss_pct=row.weight_loss_pct,
        moribund=row.moribund,
        cannot_reach_food_water=row.cannot_reach_food_water,
        total=row.total,
        level=row.level,
        notes=row.notes,
        escalated_case=(
            NamedRef(id=escalated.id, name=escalated.number) if escalated else None
        ),
        study_director_alerted=study_director,
    )


def list_scores(
    db: Session, animal_id: UUID, *, company_id: UUID, limit: int = 60
) -> list[EndpointScoreResponse]:
    get_animal(db, animal_id, company_id=company_id)
    rows = (
        db.query(VetEndpointScore)
        .filter(
            VetEndpointScore.company_id == company_id,
            VetEndpointScore.test_system_id == animal_id,
        )
        .order_by(VetEndpointScore.scored_at.desc())
        .limit(limit)
        .all()
    )
    return [score_response(r) for r in reversed(rows)]


def create_score(
    db: Session, data: EndpointScoreCreate, *, company_id: UUID, actor: Actor
) -> EndpointScoreResponse:
    from .config import get_settings

    animal = get_animal(db, data.test_system_id, company_id=company_id)
    settings = get_settings(db, company_id=company_id)
    case = None
    if data.case_id:
        case = get_case(db, data.case_id, company_id=company_id, actor=actor)
        if data.test_system_id not in {
            link.test_system_id for link in case.animal_links
        }:
            raise invalid("That animal is not on this case.")

    not_future(
        db, data.scored_at, company_id=company_id, label="Scored at", field="scored_at"
    )
    scored_at = data.scored_at or now()
    check_weight(
        db,
        animal,
        data.current_weight_grams,
        company_id=company_id,
        confirmed=data.confirm_weight,
        field="current_weight_grams",
    )
    if data.current_weight_grams is not None:
        # The weighing is colony data — it goes in the colony record.
        from api.v1.test_management.models import WeightUnit
        from api.v1.test_management.schemas import WeightCreate
        from api.v1.test_management.services import create_weight

        create_weight(
            db,
            animal.id,
            WeightCreate(
                value=data.current_weight_grams,
                unit=WeightUnit.grams,
                weighed_on=scored_at.date(),
                comment="Recorded on humane-endpoint score",
            ),
            company_id=company_id,
            user_id=actor.user_id,
        )

    series = weight_series(db, animal.id, company_id=company_id)
    baseline, current = baseline_and_current(series)
    loss = weight_loss_pct(baseline, current)
    weight_score = _weight_loss_score(loss, settings)

    total = (
        data.appearance
        + data.behaviour
        + data.hydration
        + data.respiration
        + data.body_condition
        + weight_score
    )
    hard_stop = (
        data.moribund
        or data.cannot_reach_food_water
        or (loss is not None and loss >= settings.weight_loss_critical_pct)
    )
    if hard_stop or total >= settings.endpoint_critical_score:
        level = EndpointLevel.critical
    elif total >= settings.endpoint_warn_score or (
        loss is not None and loss >= settings.weight_loss_warn_pct
    ):
        level = EndpointLevel.warn
    else:
        level = EndpointLevel.normal

    row = VetEndpointScore(
        company_id=company_id,
        test_system_id=animal.id,
        case_id=case.id if case else None,
        scored_at=scored_at,
        scored_by_id=actor.user_id,
        appearance=data.appearance,
        behaviour=data.behaviour,
        hydration=data.hydration,
        respiration=data.respiration,
        body_condition=data.body_condition,
        weight_loss=weight_score,
        baseline_weight_grams=baseline,
        current_weight_grams=current,
        weight_loss_pct=loss,
        moribund=data.moribund,
        cannot_reach_food_water=data.cannot_reach_food_water,
        total=total,
        level=level,
        notes=(data.notes or "").strip() or None,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)

    escalated = None
    director = None
    if level == EndpointLevel.critical:
        escalated, director = _escalate_endpoint(
            db, row, animal, case, company_id=company_id, actor=actor
        )
    elif level == EndpointLevel.warn and case is not None:
        notify.post_note(
            db,
            res_model=CASE_RES_MODEL,
            res_id=case.id,
            company_id=company_id,
            actor_id=actor.user_id,
            body=f"Endpoint score {total} for {animal.name} — above the watch threshold.",
            mention_ids=[case.assigned_to_id] if case.assigned_to_id else [],
        )
    return score_response(row, escalated, director)


def _open_case_for(db: Session, animal_id: UUID, company_id: UUID) -> VetCase | None:
    return (
        db.query(VetCase)
        .join(VetCaseAnimal, VetCaseAnimal.case_id == VetCase.id)
        .filter(
            VetCase.company_id == company_id,
            VetCaseAnimal.test_system_id == animal_id,
            VetCase.state.in_(OPEN_CASE_STATES),
        )
        .order_by(VetCase.created_at.desc())
        .first()
    )


def _escalate_endpoint(
    db: Session,
    row: VetEndpointScore,
    animal,
    case: VetCase | None,
    *,
    company_id: UUID,
    actor: Actor,
) -> tuple[VetCase, NamedRef | None]:
    """A critical score never waits for someone to notice: it raises (or
    re-prioritises) an urgent case and tells the vets and — when the animal is
    on a study that has one — the Study Director straight away. Returns the
    case and the Study Director who was told, so the screen names only the
    people actually alerted."""
    from api.v1.users.models import User

    from .animals import active_studies

    reasons = []
    if row.moribund:
        reasons.append("moribund")
    if row.cannot_reach_food_water:
        reasons.append("unable to reach food or water")
    if row.weight_loss_pct is not None and row.weight_loss == 3:
        reasons.append(f"{row.weight_loss_pct}% weight loss")
    reasons.append(f"score {row.total}")
    why = ", ".join(reasons)

    target = case or _open_case_for(db, animal.id, company_id)
    if target is None:
        care_type = _care_type_by_code(db, company_id, "emergency", "checkup")
        target = create_case(
            db,
            CaseCreate(
                care_type_id=care_type.id,
                animal_ids=[animal.id],
                title=f"Humane endpoint reached — {animal.name}",
                description=f"Critical humane-endpoint score recorded {row.scored_at:%d %b %Y %H:%M} UTC: {why}.",
                priority=CasePriority.urgent,
                submit=True,
            ),
            company_id=company_id,
            actor=actor,
            source=CaseSource.endpoint_alert,
        )
    elif target.priority != CasePriority.urgent:
        target.priority = CasePriority.urgent
        safe_commit(db)
    row.case_id = row.case_id or target.id
    safe_commit(db)

    recipients = list(_triage_recipients(db, company_id))
    study = active_studies(db, [animal.id], company_id=company_id).get(animal.id)
    director = None
    if study is not None and study.study_director_id:
        recipients.append(study.study_director_id)
        director = user_ref(
            db.query(User).filter(User.id == study.study_director_id).first()
        )
    if target.assigned_to_id:
        recipients.append(target.assigned_to_id)
    notify.post_note(
        db,
        res_model=CASE_RES_MODEL,
        res_id=target.id,
        company_id=company_id,
        actor_id=actor.user_id,
        body=f"CRITICAL humane endpoint for {animal.name}: {why}. Veterinary review required now.",
        mention_ids=recipients,
    )
    notify.send_emails(
        db,
        company_id=company_id,
        user_ids=recipients,
        subject=f"CRITICAL humane endpoint: {animal.name} ({target.number})",
        build_html=lambda name: notify.render_email(
            heading=f"Critical humane endpoint: {animal.name}",
            greeting=name,
            intro="An animal has reached a humane-endpoint threshold and needs veterinary review now.",
            rows=[
                ("Animal", animal.name),
                ("Case", target.number),
                ("Total score", str(row.total)),
                (
                    "Weight loss",
                    f"{row.weight_loss_pct}%"
                    if row.weight_loss_pct is not None
                    else "—",
                ),
                ("Scored by", user_label(row.scored_by) or "—"),
            ],
            sections=[("Why", why), ("Notes", row.notes or "")],
            link=notify.case_url(target.id),
        ),
    )
    return target, director


def endpoint_watch(
    db: Session, *, company_id: UUID, days: int = 14, q: str | None = None
) -> list[EndpointWatchRow]:
    """Animals whose latest score (in the window) is warn or critical."""
    from datetime import timedelta

    since = now() - timedelta(days=days)
    rows = (
        db.query(VetEndpointScore)
        .filter(
            VetEndpointScore.company_id == company_id,
            VetEndpointScore.scored_at >= since,
        )
        .order_by(VetEndpointScore.test_system_id, VetEndpointScore.scored_at.desc())
        .all()
    )
    latest: dict[UUID, VetEndpointScore] = {}
    for r in rows:
        latest.setdefault(r.test_system_id, r)
    flagged = [r for r in latest.values() if r.level != EndpointLevel.normal]
    if not flagged:
        return []
    from api.v1.test_management.models import TestSystem

    animals = {
        a.id: a
        for a in db.query(TestSystem).filter(
            TestSystem.id.in_([r.test_system_id for r in flagged])
        )
    }
    options = {
        o.id: o for o in to_options(db, list(animals.values()), company_id=company_id)
    }
    out = [
        EndpointWatchRow(animal=options[r.test_system_id], latest=score_response(r))
        for r in flagged
        if r.test_system_id in options
    ]
    term = (q or "").strip().casefold()
    if term:
        # Already in memory: a literal substring test, so `%`/`_` mean
        # themselves here too (CB-15).
        out = [
            w
            for w in out
            if any(
                term in (value or "").casefold()
                for value in (w.animal.name, w.animal.chip_id, w.animal.location)
            )
        ]
    return sorted(
        out, key=lambda w: (w.latest.level != EndpointLevel.critical, -w.latest.total)
    )
