"""Provantis Program Setup: what in-life work runs, how often, on whom.

Two things the legacy module could not do:

* **Validate a frequency.** Values were shared ``Float`` records whose meaning
  depended on the line's frequency type, and the rule was a help string. Here
  ``domain/pps.py`` enforces it, and the values belong to their line.
* **Say who confirmed the programme.** ``is_pps_sc_confirmed`` was a boolean set
  by ``write({...: True})`` — no signer, no time, no signature. Confirmation now
  re-authenticates and records all three (21 CFR Part 11).

The resourcing estimate is the other addition. ``time_required_per_animal``
existed in the legacy model and nothing ever read it; here it answers "how many
technician-minutes a week does this study need", which is why anyone records it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush

from ..domain.errors import DomainError
from ..domain.pps import (
    FrequencyMode,
    minutes_per_occurrence,
    occurrences_per_week,
    validate_frequencies,
)
from ..domain.state_machine import SignatureMeaning
from ..models import (
    AnimalGroup,
    PpsLine,
    PpsLineAnimalGroup,
    PpsLineFrequency,
    PpsLineTimeSlot,
    PpsProgram,
    PpsProgramSpeciesTime,
    Study,
)
from . import chatter_log, esignature
from ._scope import get_or_404, scoped

ENTITY = "sr_pps_line"

SCHEDULE_ENTITY = "sr_study_schedule"

#: The confirmations, and what signing one attests to.
CONFIRMATION_ROLES = {
    "sc": (
        SignatureMeaning.pps_sc_confirmation,
        "is_pps_sc_confirmed",
        "pps_sc_confirmed_by_id",
        "pps_sc_confirmed_at",
    ),
    "sd": (
        SignatureMeaning.pps_sd_confirmation,
        "is_pps_sd_confirmed",
        "pps_sd_confirmed_by_id",
        "pps_sd_confirmed_at",
    ),
}


def _as_http(exc: DomainError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_hint,
        detail={"code": exc.code, "message": exc.message, **exc.details},
    )


# ── Programmes (configuration) ────────────────────────────────────────────────


def list_programs(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[PpsProgram]:
    query = scoped(db, PpsProgram, company_id).options(
        selectinload(PpsProgram.species_times)
    )
    if not include_inactive:
        query = query.filter(PpsProgram.is_active.is_(True))
    return query.order_by(PpsProgram.name).all()


def create_program(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> PpsProgram:
    payload = data.model_dump(exclude_unset=True)
    species_times = payload.pop("species_times", []) or []

    program = PpsProgram(company_id=company_id, **payload)
    for entry in species_times:
        program.species_times.append(
            PpsProgramSpeciesTime(
                company_id=company_id,
                species_id=entry["species_id"],
                minutes_per_animal=entry["minutes_per_animal"],
            )
        )
    db.add(program)
    safe_flush(db)

    # A PPS programme is configuration shared across studies, not the history
    # of any one of them, so there is no thread for it to belong to.
    safe_commit(db)
    db.refresh(program)
    return program


def update_program(
    db: Session, program_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> PpsProgram:
    program = get_or_404(db, PpsProgram, program_id, company_id, label="PPS programme")
    payload = data.model_dump(exclude_unset=True)
    species_times = payload.pop("species_times", None)

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(program, field)
        if old != new:
            changes[field] = (old, new)
            setattr(program, field, new)

    if species_times is not None:
        program.species_times.clear()
        db.flush()
        for entry in species_times:
            program.species_times.append(
                PpsProgramSpeciesTime(
                    company_id=company_id,
                    species_id=entry["species_id"],
                    minutes_per_animal=entry["minutes_per_animal"],
                )
            )

    safe_commit(db)
    db.refresh(program)
    return program


def delete_program(
    db: Session, program_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Delete a programme, or refuse if studies are scheduled against it.

    The FK is RESTRICT on purpose: a line has to keep saying which programme it
    runs, and a study's in-life schedule is not something to lose to a tidy-up.
    """
    program = get_or_404(db, PpsProgram, program_id, company_id, label="PPS programme")
    in_use = (
        scoped(db, PpsLine, company_id).filter(PpsLine.program_id == program.id).count()
    )
    if in_use:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "pps_program.in_use",
                "message": (
                    f"{in_use} study line(s) run this programme. Deactivate it "
                    "instead, so their schedules still read."
                ),
                "in_use": in_use,
            },
        )

    db.delete(program)
    safe_commit(db)


# ── Lines (per study) ─────────────────────────────────────────────────────────


def _line_query(db: Session, company_id: UUID):
    return scoped(db, PpsLine, company_id).options(
        selectinload(PpsLine.frequencies),
        selectinload(PpsLine.time_slots),
        selectinload(PpsLine.animal_groups),
    )


def list_lines(db: Session, study_id: UUID, *, company_id: UUID) -> list[PpsLine]:
    return (
        _line_query(db, company_id)
        .filter(PpsLine.study_id == study_id)
        .order_by(PpsLine.sequence)
        .all()
    )


def get_line(db: Session, line_id: UUID, *, company_id: UUID) -> PpsLine:
    line = _line_query(db, company_id).filter(PpsLine.id == line_id).first()
    if line is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "PPS line not found"},
        )
    return line


def _apply_children(
    db: Session,
    line: PpsLine,
    *,
    company_id: UUID,
    mode: FrequencyMode,
    frequencies: list[int],
    time_slot_ids: list[UUID],
    animal_group_ids: list[UUID],
) -> None:
    """Replace a line's frequencies, slots and groups, validating as it goes."""
    try:
        normalised = validate_frequencies(mode, frequencies)
    except DomainError as exc:
        raise _as_http(exc) from exc

    if not time_slot_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.time_slot_required",
                "message": (
                    "A line needs at least one time slot -- a frequency with no "
                    "time of day cannot be rostered."
                ),
            },
        )
    if not animal_group_ids:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.animal_group_required",
                "message": (
                    "A line needs at least one animal group -- otherwise there "
                    "is nothing for it to be performed on."
                ),
            },
        )

    # Groups have to be on this study. Scheduling another study's animals is the
    # kind of error a foreign key alone would not catch.
    valid_groups = {
        row_id
        for (row_id,) in db.query(AnimalGroup.id).filter(
            AnimalGroup.id.in_(animal_group_ids),
            AnimalGroup.study_id == line.study_id,
            AnimalGroup.company_id == company_id,
        )
    }
    stray = sorted(str(g) for g in set(animal_group_ids) - valid_groups)
    if stray:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.animal_group_not_on_study",
                "message": "These animal groups belong to a different study.",
                "animal_group_ids": stray,
            },
        )

    line.frequencies.clear()
    line.time_slots.clear()
    line.animal_groups.clear()
    db.flush()

    for value in normalised:
        line.frequencies.append(PpsLineFrequency(company_id=company_id, value=value))
    for slot_id in dict.fromkeys(time_slot_ids):
        line.time_slots.append(
            PpsLineTimeSlot(company_id=company_id, time_slot_id=slot_id)
        )
    for group_id in dict.fromkeys(animal_group_ids):
        line.animal_groups.append(
            PpsLineAnimalGroup(company_id=company_id, animal_group_id=group_id)
        )


def _assert_not_confirmed(study: Study) -> None:
    """Refuse changes to a programme somebody has already signed for.

    A confirmed PPS is an attested statement of what will be done. Editing it
    afterwards without clearing the confirmations would leave a signature
    against work nobody agreed to.
    """
    schedule = study.schedule
    if schedule is None:
        return
    if schedule.is_pps_sc_confirmed or schedule.is_pps_sd_confirmed:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "pps.already_confirmed",
                "message": (
                    "This programme has been confirmed. Withdraw the "
                    "confirmation first -- editing it underneath a signature "
                    "would leave somebody attesting to work they never saw."
                ),
            },
        )


def create_line(
    db: Session, study_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> PpsLine:
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    _assert_not_confirmed(study)

    line = PpsLine(
        company_id=company_id,
        study_id=study.id,
        program_id=data.program_id,
        frequency_mode=data.frequency_mode,
        sequence=data.sequence,
        notes=data.notes,
    )
    db.add(line)
    # `safe_flush`, not `db.flush`: a second line for the same programme trips
    # `uq_sr_pps_line_study_program`, and the caller deserves a 409 rather than
    # an unhandled IntegrityError.
    safe_flush(db)

    _apply_children(
        db,
        line,
        company_id=company_id,
        mode=data.frequency_mode,
        frequencies=list(data.frequencies),
        time_slot_ids=list(data.time_slot_ids),
        animal_group_ids=list(data.animal_group_ids),
    )
    safe_flush(db)

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=line.study_id,
        actor_id=actor_id,
        what=f"PPS line ({data.frequency_mode.value} {sorted(data.frequencies)})",
    )
    safe_commit(db)
    return get_line(db, line.id, company_id=company_id)


def update_line(
    db: Session, line_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> PpsLine:
    line = get_line(db, line_id, company_id=company_id)
    study = get_or_404(db, Study, line.study_id, company_id, label="Study")
    _assert_not_confirmed(study)

    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    if expected_version is not None and line.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "pps.version_conflict",
                "message": (
                    "This line was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": line.version,
            },
        )

    frequencies = payload.pop("frequencies", None)
    time_slot_ids = payload.pop("time_slot_ids", None)
    animal_group_ids = payload.pop("animal_group_ids", None)

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(line, field)
        if old != new:
            changes[field] = (old, new)
            setattr(line, field, new)

    # Any of the three touched means all three are re-validated together: the
    # frequency rule depends on the mode, so validating one without the other
    # is how a weekly line ends up with day 9 after a mode change.
    if (
        frequencies is not None
        or time_slot_ids is not None
        or animal_group_ids is not None
    ):
        _apply_children(
            db,
            line,
            company_id=company_id,
            mode=line.frequency_mode,
            frequencies=(
                list(frequencies)
                if frequencies is not None
                else [f.value for f in line.frequencies]
            ),
            time_slot_ids=(
                list(time_slot_ids)
                if time_slot_ids is not None
                else [s.time_slot_id for s in line.time_slots]
            ),
            animal_group_ids=(
                list(animal_group_ids)
                if animal_group_ids is not None
                else [g.animal_group_id for g in line.animal_groups]
            ),
        )
        changes.setdefault("frequencies", (None, "replaced"))

    if changes:
        line.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=line.study_id,
        changes=changes,
        actor_id=actor_id,
        what="PPS line",
    )
    safe_commit(db)
    return get_line(db, line.id, company_id=company_id)


def delete_line(
    db: Session, line_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    line = get_line(db, line_id, company_id=company_id)
    study = get_or_404(db, Study, line.study_id, company_id, label="Study")
    _assert_not_confirmed(study)

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=line.study_id,
        actor_id=actor_id,
        what="PPS line",
    )
    db.delete(line)
    safe_commit(db)


# ── Resourcing ────────────────────────────────────────────────────────────────


def workload(db: Session, study_id: UUID, *, company_id: UUID) -> dict:
    """Technician-minutes per week for a study's in-life programme.

    The reason ``minutes_per_animal`` is recorded at all. The legacy model
    carried the field and computed nothing from it, so a study's staffing cost
    was somebody's estimate on a whiteboard.

    Lines pinned to specific study days contribute 0 to the weekly figure and
    are counted separately -- they do not repeat weekly, and folding them in
    would put a made-up number into a staffing decision.
    """
    lines = list_lines(db, study_id, company_id=company_id)
    if not lines:
        return {
            "study_id": study_id,
            "minutes_per_week": Decimal("0.00"),
            "lines": [],
            "study_day_lines": 0,
        }

    programs = {
        p.id: p
        for p in scoped(db, PpsProgram, company_id)
        .options(selectinload(PpsProgram.species_times))
        .filter(PpsProgram.id.in_([line.program_id for line in lines]))
        .all()
    }
    groups = {
        g.id: g
        for g in scoped(db, AnimalGroup, company_id).filter(
            AnimalGroup.study_id == study_id
        )
    }

    total = Decimal("0.00")
    breakdown = []
    study_day_lines = 0
    for line in lines:
        program = programs.get(line.program_id)
        animals = sum(
            (groups[link.animal_group_id].male_count or 0)
            + (groups[link.animal_group_id].female_count or 0)
            for link in line.animal_groups
            if link.animal_group_id in groups
        )
        # Per-species minutes, matched to the groups this line covers. Falls back
        # to the largest configured time when a group's species has none, rather
        # than to zero: an unknown cost is not a free one.
        species_ids = {
            groups[link.animal_group_id].species_id
            for link in line.animal_groups
            if link.animal_group_id in groups
        }
        candidates = [
            Decimal(st.minutes_per_animal)
            for st in (program.species_times if program else [])
            if st.species_id in species_ids
        ] or [
            Decimal(st.minutes_per_animal)
            for st in (program.species_times if program else [])
        ]
        minutes_each = max(candidates) if candidates else Decimal("0")

        per_pass = Decimal(str(minutes_per_occurrence(float(minutes_each), animals)))
        slots = max(len(line.time_slots), 1)
        weekly_occurrences = occurrences_per_week(
            line.frequency_mode, [f.value for f in line.frequencies]
        )
        line_minutes = per_pass * slots * weekly_occurrences
        if weekly_occurrences == 0:
            study_day_lines += 1

        total += line_minutes
        breakdown.append(
            {
                "line_id": line.id,
                "program_id": line.program_id,
                "program_name": program.name if program else None,
                "frequency_mode": line.frequency_mode,
                "animal_count": animals,
                "minutes_per_animal": minutes_each,
                "occurrences_per_week": weekly_occurrences,
                "minutes_per_week": line_minutes,
            }
        )

    return {
        "study_id": study_id,
        "minutes_per_week": total,
        "lines": breakdown,
        "study_day_lines": study_day_lines,
    }


# ── Confirmation (21 CFR Part 11) ─────────────────────────────────────────────


def confirm(
    db: Session,
    study_id: UUID,
    role: str,
    data,
    *,
    company_id: UUID,
    actor_id: UUID,
    request,
) -> Study:
    """Confirm a study's programme as Study Coordinator or Study Director.

    Re-authenticates and writes an electronic signature. The legacy equivalent
    was ``write({'is_pps_sc_confirmed': True})`` — a boolean with no signer, no
    time and no attestation, which records that somebody agreed without
    recording who or when.
    """
    if role not in CONFIRMATION_ROLES:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.unknown_role",
                "message": f"Confirmation role must be one of {sorted(CONFIRMATION_ROLES)}.",
            },
        )

    meaning, flag, by_field, at_field = CONFIRMATION_ROLES[role]
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    schedule = study.schedule
    if schedule is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.no_schedule",
                "message": "This study has no schedule row to confirm against.",
            },
        )

    if not list_lines(db, study_id, company_id=company_id):
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.nothing_to_confirm",
                "message": (
                    "This study has no programme lines. Confirming an empty "
                    "programme would be attesting to nothing."
                ),
            },
        )

    if getattr(schedule, flag):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "pps.already_confirmed_by_role",
                "message": f"The {role.upper()} confirmation is already recorded.",
            },
        )

    # The signature re-authenticates; it is what makes this a confirmation
    # rather than a checkbox. Shares this transaction, so "confirmed but the
    # signature was lost" cannot happen.
    esignature.sign(
        db,
        company_id=company_id,
        entity_type=SCHEDULE_ENTITY,
        entity_id=study.id,
        meaning=meaning,
        signer_id=actor_id,
        password=data.password,
        reason=data.reason,
        ip_address=request.client.host if request and request.client else None,
        user_agent=request.headers.get("user-agent") if request else None,
    )

    setattr(schedule, flag, True)
    setattr(schedule, by_field, actor_id)
    setattr(schedule, at_field, datetime.now(UTC))

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        changes={flag: (False, True)},
        actor_id=actor_id,
        what="PPS confirmation",
        reason=data.reason,
    )
    safe_commit(db)
    db.refresh(study)
    return study


def withdraw_confirmation(
    db: Session,
    study_id: UUID,
    role: str,
    *,
    company_id: UUID,
    actor_id: UUID,
    reason: str,
) -> Study:
    """Clear a confirmation so the programme can be changed.

    Kept as an explicit, reasoned act rather than something an edit does
    silently: the signature stays on file, and the audit trail has to explain
    why what was attested to is being reopened.
    """
    if role not in CONFIRMATION_ROLES:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "pps.unknown_role",
                "message": f"Confirmation role must be one of {sorted(CONFIRMATION_ROLES)}.",
            },
        )

    _, flag, by_field, at_field = CONFIRMATION_ROLES[role]
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    schedule = study.schedule
    if schedule is None or not getattr(schedule, flag):
        return study

    setattr(schedule, flag, False)
    setattr(schedule, by_field, None)
    setattr(schedule, at_field, None)

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        changes={flag: (True, False)},
        actor_id=actor_id,
        what="PPS confirmation withdrawn",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(study)
    return study


def _signed_pps_content(db: Session, study_id: UUID) -> dict[str, Any]:
    """What a PPS confirmation fixes in place (spec 9.1).

    The programme itself -- which programmes run, how often, at what times of
    day, on which groups. Narrow on purpose: renaming the study must not
    invalidate the Study Director's confirmation, but changing a dosing
    frequency must.

    Without this the signature would hash nothing, which is why
    ``esignature`` refuses to sign an entity with no registered builder rather
    than quietly producing an unverifiable record.
    """
    lines = (
        db.query(PpsLine)
        .options(
            selectinload(PpsLine.frequencies),
            selectinload(PpsLine.time_slots),
            selectinload(PpsLine.animal_groups),
        )
        .filter(PpsLine.study_id == study_id)
        .order_by(PpsLine.sequence, PpsLine.id)
        .all()
    )
    return {
        "study_id": str(study_id),
        "lines": [
            {
                "program_id": str(line.program_id),
                "frequency_mode": line.frequency_mode.value,
                "frequencies": sorted(f.value for f in line.frequencies),
                "time_slot_ids": sorted(str(s.time_slot_id) for s in line.time_slots),
                "animal_group_ids": sorted(
                    str(g.animal_group_id) for g in line.animal_groups
                ),
            }
            for line in lines
        ],
    }


esignature.register_content_builder(SCHEDULE_ENTITY, _signed_pps_content)
