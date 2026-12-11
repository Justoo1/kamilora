"""New Planning (Alf, 2026-12-01): planning starts from a Study Radar study,
and the reservation is made for it.

The planner's records all belong to a reservation, so starting a plan makes a
Draft reservation at once, filled from the study: sponsor, study number, study
type (in-life), Study Director, Coordinator, Lead Technician and species. Its
dates, housing rooms and animal numbers are placeholders flagged
``dates_from_plan``: every time the plan is applied they are set from it
(``follow_plan``), so nobody types them in.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import company_today, field_error

from ..models import (
    FacilityReservation,
    FacilityReservationLineOccupancy,
    ReservationState,
    StudyType,
)
from .design import _note

# Routes as the design reader names them -> the reservation's route counts.
ROUTE_COLUMN = {
    "sc": "route_sc_count",
    "iv_bolus": "route_iv_count",
    "iv_infusion": "route_iv_count",
    "gavage": "route_po_count",
    "tablet": "route_po_count",
    "capsule": "route_po_count",
}


def start_planning(
    db: Session, *, company_id: UUID, user_id: UUID, study_id: UUID
) -> dict[str, Any]:
    """The reservation a new plan for ``study_id`` lives on: a Draft one made
    by New Planning and never applied is opened again, else a new one."""
    from api.v1.study_radar.models import Study

    from ..services import (
        _next_reservation_no,
        _study_species_by_study_id,
        _user_names_by_id,
    )
    from .apply import latest_applied

    study = (
        db.query(Study)
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        raise field_error("study_id", "Choose a study from Projects.")
    sponsor = study.sponsor_id or study.client_id
    if sponsor is None:
        raise field_error(
            "study_id",
            "This study has no sponsor or client in Projects. Add one there first.",
        )
    for r in (
        db.query(FacilityReservation)
        .filter(
            FacilityReservation.company_id == company_id,
            FacilityReservation.study_reference_id == study.id,
            FacilityReservation.dates_from_plan.is_(True),
            FacilityReservation.state == ReservationState.draft,
            FacilityReservation.is_active.is_(True),
        )
        .order_by(FacilityReservation.created_at.desc())
    ):
        if latest_applied(db, r.id) is None:
            return {
                "reservation_id": r.id,
                "reservation_no": r.reservation_no,
                "new": False,
            }

    names = _user_names_by_id(
        db,
        {
            u
            for u in (
                study.study_director_id,
                study.study_coordinator_id,
                study.lead_technician_id,
            )
            if u
        },
    )
    species = _study_species_by_study_id(
        db, company_id=company_id, study_ids={study.id}
    ).get(study.id, {})
    today = company_today(db, company_id)
    reservation = FacilityReservation(
        company_id=company_id,
        reservation_no=_next_reservation_no(db, company_id),
        partner_id=sponsor,
        checkin_date=today,
        checkout_date=today,
        no_of_test_systems=max(1, int(getattr(study, "species_count", 0) or 1)),
        species_id=species.get("species_id"),
        state=ReservationState.draft,
        study_reference_id=study.id,
        is_study_related=True,
        study_number=study.study_number,
        study_type=StudyType.in_life,
        study_director=names.get(study.study_director_id)
        if study.study_director_id
        else None,
        coordinator=names.get(study.study_coordinator_id)
        if study.study_coordinator_id
        else None,
        lead_technician=names.get(study.lead_technician_id)
        if study.lead_technician_id
        else None,
        dates_from_plan=True,
        is_active=True,
    )
    db.add(reservation)
    db.flush()
    _note(
        db,
        reservation,
        user_id,
        f"**Made by New Planning** for study {study.study_number or study.title}. "
        "Its dates, housing rooms and number of test systems are set from the plan "
        "when it is applied.",
    )
    safe_commit(db)
    return {
        "reservation_id": reservation.id,
        "reservation_no": reservation.reservation_no,
        "new": True,
    }


def animals_by_group(model: dict[str, Any]) -> dict[int, int]:
    total: dict[int, int] = {int(g["number"]): 0 for g in model.get("groups", [])}
    for c in model.get("cohorts", []):
        for g, n in (c.get("counts") or {}).items():
            total[int(g)] = (
                total.get(int(g), 0) + int(n.get("M", 0) or 0) + int(n.get("F", 0) or 0)
            )
    return total


def follow_plan(
    db: Session,
    reservation: FacilityReservation,
    *,
    model: dict[str, Any],
    arrive: date,
    last: date,
    housing_rooms: list[str],
    species_id: str | None,
    user_id: UUID,
) -> list[str]:
    """Set a New Planning reservation's dates, test systems, routes, species
    and housing rooms from the plan being applied. Returns what changed, for
    the reservation's note. Does not commit."""
    from ..services import _replace_reservation_rooms, _seed_line_occupancy

    changed: list[str] = []
    by_group = animals_by_group(model)
    sp = (model.get("stated") or {}).get("spares") or {}
    spares = int(sp.get("total") or 0) or 2 * int(sp.get("per_sex") or 0)
    animals = max(1, sum(by_group.values()) + spares)
    routes = dict.fromkeys(set(ROUTE_COLUMN.values()), 0)
    for g in model.get("groups", []):
        col = ROUTE_COLUMN.get((g.get("method") or "").lower())
        if col:
            routes[col] += by_group.get(int(g["number"]), 0)

    if (reservation.checkin_date, reservation.checkout_date) != (arrive, last):
        changed.append(f"dates {arrive:%d %b %Y} to {last:%d %b %Y}")
    reservation.checkin_date, reservation.checkout_date = arrive, last
    if reservation.no_of_test_systems != animals:
        changed.append(f"{animals} test systems")
    reservation.no_of_test_systems = animals
    for col, n in routes.items():
        setattr(reservation, col, n)
    if species_id and str(reservation.species_id or "") != species_id:
        reservation.species_id = UUID(species_id)
        changed.append("species")

    if not reservation.lines and housing_rooms:
        _replace_reservation_rooms(
            db,
            reservation,
            room_ids=[UUID(r) for r in housing_rooms],
            company_id=reservation.company_id,
        )
        changed.append(
            f"{len(housing_rooms)} housing room{'s' if len(housing_rooms) != 1 else ''}"
        )
    else:
        # The rooms already booked stay; their dates follow the plan.
        for line in reservation.lines:
            if (line.check_in, line.check_out) == (arrive, last):
                continue
            line.check_in, line.check_out = arrive, last
            db.query(FacilityReservationLineOccupancy).filter(
                FacilityReservationLineOccupancy.reservation_line_id == line.id
            ).delete(synchronize_session=False)
            db.flush()
            _seed_line_occupancy(db, line, count=animals)
    return changed
