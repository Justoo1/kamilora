"""Milestones: generation, scheduling, and marking work done.

Three legacy behaviours this replaces:

* **Generation could double up.** Nothing stopped a study being given its
  default milestones twice, because no constraint said one milestone per
  activity per study. Generation here is idempotent: it adds what is missing
  and leaves what exists.
* **The "previous statuses complete" rule was written three times** — in
  ``mark_started``, in ``mark_complete`` and in an ``@api.onchange`` — and the
  three had drifted. It lives once, in :func:`assert_previous_statuses_complete`.
* **Status was not derived at all.** The compute that would have called
  ``get_status_based_on_milestones`` was commented out, leaving the function
  dead and ``state`` maintained by hand in ``write()``. Here every path that can
  change a completion date ends in a recompute.

The date cascade and the derivation rule are pure and live in ``domain/``; this
module supplies the rows and writes the results.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush
from core.delete_guard import assert_not_referenced

from ..domain.errors import DomainError
from ..domain.scheduling import derive_window
from ..domain.status_derivation import MilestoneFact, derive_current_status
from ..models import (
    MilestoneDependency,
    MilestoneTemplate,
    MilestoneTemplateLine,
    Study,
    StudyActivity,
    StudyMilestone,
    StudyStatus,
)
from . import chatter_log
from ._scope import get_or_404, scoped

ENTITY = "sr_study_milestone"


def _label(db: Session, milestone: StudyMilestone, *, company_id: UUID) -> str:
    """How a milestone should read in the study's thread.

    By activity name, because that is what people call it. One extra query on a
    single-record write is a fair price for a history that says "Dosing" rather
    than a UUID nobody can resolve without the database in front of them.
    """
    activity = (
        scoped(db, StudyActivity, company_id)
        .filter(StudyActivity.id == milestone.activity_id)
        .first()
    )
    return f"Milestone “{activity.name}”" if activity else "Milestone"


#: Fields a caller may set directly on a milestone. The estimated dates are
#: here because a coordinator plans with them; the actual dates are not, because
#: they are evidence and go through start/complete, which enforce the ordering
#: rule and recompute the status.
MILESTONE_WRITABLE: frozenset[str] = frozenset(
    {
        "sequence",
        "is_core_milestone",
        "date_estimated_start",
        "date_estimated_completion",
        "related_milestone_id",
        "is_enforce_related_timeline",
        "user_responsible_id",
        "bill_milestone",
        "notes",
    }
)


def _domain_error(exc: DomainError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_hint,
        detail={"code": exc.code, "message": exc.message, **exc.details},
    )


def _milestones_for(db: Session, study_id: UUID, *, company_id: UUID):
    return (
        scoped(db, StudyMilestone, company_id)
        .filter(StudyMilestone.study_id == study_id)
        .order_by(StudyMilestone.sequence, StudyMilestone.id)
    )


def list_milestones(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[StudyMilestone]:
    get_or_404(db, Study, study_id, company_id, label="Study")
    return (
        _milestones_for(db, study_id, company_id=company_id)
        .options(selectinload(StudyMilestone.change_requests))
        .all()
    )


def get_milestone(
    db: Session, study_id: UUID, milestone_id: UUID, *, company_id: UUID
) -> StudyMilestone:
    milestone = get_or_404(
        db, StudyMilestone, milestone_id, company_id, label="Milestone"
    )
    if milestone.study_id != study_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": "Milestone not found on this study",
            },
        )
    return milestone


# ── Generation ────────────────────────────────────────────────────────────────


def _template_for(
    db: Session, study: Study, *, company_id: UUID, template_id: UUID | None
) -> MilestoneTemplate | None:
    """Which template to build from: the one asked for, the one on the study's
    schedule, or the default for its type — in that order."""
    if template_id is not None:
        return get_or_404(
            db, MilestoneTemplate, template_id, company_id, label="Template"
        )

    schedule = study.schedule
    if schedule is not None and schedule.milestone_template_id is not None:
        return get_or_404(
            db,
            MilestoneTemplate,
            schedule.milestone_template_id,
            company_id,
            label="Template",
        )

    design = study.design
    if design is None or design.type_id is None:
        return None
    return (
        scoped(db, MilestoneTemplate, company_id)
        .filter(
            MilestoneTemplate.study_type_id == design.type_id,
            MilestoneTemplate.is_default_for_type.is_(True),
            MilestoneTemplate.is_active.is_(True),
        )
        .first()
    )


def generate_milestones(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    template_id: UUID | None = None,
) -> list[StudyMilestone]:
    """Give a study the milestones its template calls for.

    Idempotent: activities the study already has are left alone, and the rest
    are added. That is what makes it safe to re-run after a template gains a
    line — the legacy version had no such guarantee and would fail on the
    second call, or silently duplicate if the constraint were missing.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    template = _template_for(db, study, company_id=company_id, template_id=template_id)
    if template is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.no_template",
                "message": (
                    "This study has no milestone template. Set one on the study, "
                    "mark a template as the default for its study type, or name "
                    "one in the request."
                ),
            },
        )

    lines = (
        db.query(MilestoneTemplateLine)
        .filter(MilestoneTemplateLine.template_id == template.id)
        .order_by(MilestoneTemplateLine.sequence)
        .all()
    )
    if not lines:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.empty_template",
                "message": f"Template '{template.code}' has no lines.",
            },
        )

    existing = {
        m.activity_id
        for m in _milestones_for(db, study_id, company_id=company_id).all()
    }
    activities = {
        a.id: a
        for a in scoped(db, StudyActivity, company_id)
        .filter(StudyActivity.id.in_([line.activity_id for line in lines]))
        .all()
    }

    created: list[StudyMilestone] = []
    for line in lines:
        if line.activity_id in existing:
            continue
        activity = activities.get(line.activity_id)
        if activity is None:
            continue
        milestone = StudyMilestone(
            company_id=company_id,
            study_id=study_id,
            activity_id=activity.id,
            status_id=activity.status_id,
            sequence=line.sequence,
            is_core_milestone=line.is_core_milestone or activity.is_core_milestone,
        )
        db.add(milestone)
        created.append(milestone)

    if not created:
        return list(_milestones_for(db, study_id, company_id=company_id).all())

    safe_flush(db)

    # One note for the batch. Chatter's listener sees no creates at all, and a
    # schedule generated from a template is one act -- forty near-identical
    # lines would bury it rather than record it.
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        body=(
            f"{len(created)} milestone(s) generated from template '{template.code}'."
        ),
    )

    # Remember which template built this schedule, so a later regeneration
    # picks the same one without being told.
    if study.schedule is not None and study.schedule.milestone_template_id is None:
        study.schedule.milestone_template_id = template.id

    safe_commit(db)
    return list(_milestones_for(db, study_id, company_id=company_id).all())


def recalculate_dates(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    start_from: date_type | None = None,
    holidays: frozenset[date_type] = frozenset(),
) -> list[StudyMilestone]:
    """Cascade estimated dates down the template chain.

    Walks the template's ``previous_activity_id`` links, giving each milestone a
    window ``offset`` business days after its predecessor's estimated
    completion, lasting ``duration`` business days. Milestones already started
    are left alone: their dates are evidence of what happened, not a plan to be
    recomputed.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    schedule = study.schedule
    template_id = schedule.milestone_template_id if schedule else None
    if template_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.no_template",
                "message": (
                    "Dates are cascaded from a template's offsets. Generate the "
                    "milestones first, or set a template on the study."
                ),
            },
        )

    lines = {
        line.activity_id: line
        for line in db.query(MilestoneTemplateLine)
        .filter(MilestoneTemplateLine.template_id == template_id)
        .all()
    }
    milestones = _milestones_for(db, study_id, company_id=company_id).all()
    by_activity = {m.activity_id: m for m in milestones}

    anchor = (
        start_from
        or (schedule.date_estimated_initiated if schedule else None)
        or date_type.today()
    )

    changes: list[tuple[StudyMilestone, tuple, tuple]] = []
    # Template lines are ordered, so a predecessor is always placed before the
    # milestone that depends on it.
    for milestone in sorted(milestones, key=lambda m: m.sequence):
        line = lines.get(milestone.activity_id)
        if line is None:
            continue
        if milestone.date_actual_start is not None:
            # Under way. Its dates record what happened.
            continue

        previous_completion = anchor
        if line.previous_activity_id is not None:
            predecessor = by_activity.get(line.previous_activity_id)
            if predecessor is not None and predecessor.date_estimated_completion:
                previous_completion = predecessor.date_estimated_completion

        try:
            start, completion = derive_window(
                previous_completion=previous_completion,
                offset_days_from_previous=line.offset_days_from_previous,
                duration_days=line.duration_days,
                holidays=holidays,
            )
        except DomainError as exc:
            raise _domain_error(exc) from exc

        before = (milestone.date_estimated_start, milestone.date_estimated_completion)
        if before != (start, completion):
            milestone.date_estimated_start = start
            milestone.date_estimated_completion = completion
            milestone.version += 1
            changes.append((milestone, before, (start, completion)))

    if changes:
        # A cascade moves many rows at once; the batch is the event worth
        # recording, with the detail underneath it.
        lines = "\n".join(
            f"· {_label(db, milestone, company_id=company_id)}: "
            f"{chatter_log.render(before[0])} → {chatter_log.render(after[0])}"
            for milestone, before, after in changes
        )
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study_id,
            actor_id=actor_id,
            body=f"{len(changes)} milestone date(s) recalculated.\n{lines}",
        )
        safe_commit(db)

    return list(_milestones_for(db, study_id, company_id=company_id).all())


# ── Status derivation (spec 5.1) ──────────────────────────────────────────────


def derive_status_id(db: Session, study_id: UUID, *, company_id: UUID) -> UUID | None:
    """What status this study's milestones say it is in."""
    rows = (
        db.query(
            StudyMilestone.id,
            StudyMilestone.status_id,
            StudyMilestone.sequence,
            StudyMilestone.date_actual_completion,
        )
        .filter(
            StudyMilestone.study_id == study_id,
            StudyMilestone.company_id == company_id,
        )
        .all()
    )
    return derive_current_status(
        [
            MilestoneFact(
                milestone_id=row.id,
                status_id=row.status_id,
                sequence=row.sequence,
                date_actual_completion=row.date_actual_completion,
            )
            for row in rows
        ]
    )


def recompute_status(
    db: Session, study: Study, *, company_id: UUID, actor_id: UUID | None = None
) -> StudyStatus | None:
    """Re-derive and store the study's status, then let ``state`` follow it.

    Called from every path that can change a completion date. The legacy
    system's own ``mark_started``/``mark_complete`` set both
    ``status_id`` *and* ``state`` (from ``status.state_association``)
    directly, with nothing gating either — no signature, no reason, no
    precondition. This matches that: ``state`` is kept in lockstep with
    whatever ``status_id`` derives to, unconditionally, the same as it would
    be if it were itself a computed field. The only guard is that a
    terminal study (``completed``/``cancelled``) never gets silently reopened
    by a milestone change — that was never a real legacy behaviour to match,
    just a data-integrity floor.

    Also audits percent complete and recognised/invoiced revenue around the
    whole call, not just the ``if`` branch below: the Experimental stage's
    prorated slice can move with nothing but an estimated date edit, with
    ``status_id`` never changing at all.
    """
    from . import financials as financials_service

    before_revenue = financials_service.get_study_revenue(
        db, study.id, company_id=company_id
    )

    derived = derive_status_id(db, study.id, company_id=company_id)
    if derived != study.status_id:
        old = study.status_id
        study.status_id = derived
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=(
                f"Status: {chatter_log.resolve(db, study, 'status_id', old)} → "
                f"{chatter_log.resolve(db, study, 'status_id', derived)}"
                "\nDerived from milestone completion."
            ),
        )
        db.flush()

        # The finance queue follows the work. Imported here rather than at
        # module scope because `invoice_schedule` imports nothing from this
        # module today, and a top-level import would make that a cycle the
        # moment it does.
        from . import invoice_schedule

        invoice_schedule.recompute_queue(
            db, study, company_id=company_id, actor_id=actor_id
        )

    _sync_state_to_status(db, study, company_id=company_id, actor_id=actor_id)

    after_revenue = financials_service.get_study_revenue(
        db, study.id, company_id=company_id
    )
    financials_service.log_revenue_change(
        db,
        study,
        company_id=company_id,
        actor_id=actor_id,
        before=before_revenue,
        after=after_revenue,
    )
    return study.status


def _sync_state_to_status(
    db: Session, study: Study, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Move ``state`` to whatever the current ``status_id`` points at.

    Runs even when ``status_id`` itself did not just change in this call —
    ``state`` can be behind for any number of reasons (a status's
    ``state_association`` was edited in config, this is the first recompute to
    run since the feature shipped) and this is what lets it catch up.
    """
    from ..domain.state_machine import TERMINAL_STATES, StudyState

    if study.state in TERMINAL_STATES or study.status_id is None:
        return

    status = db.get(StudyStatus, study.status_id)
    if status is None or not status.state_association:
        return

    try:
        target = StudyState(status.state_association)
    except ValueError:
        return  # pragma: no cover — config data only a bad migration produces

    if target == study.state or target in TERMINAL_STATES:
        return

    old = study.state
    study.state = target
    study.version += 1
    db.flush()
    # `state` is in `Study.__chatter_track__`, so the listener has already
    # posted the move itself; this note is what says it happened on its own
    # rather than from someone clicking a button.
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        body=(
            f"Moved {chatter_log.render(old)} → {chatter_log.render(target)}.\n"
            f"Derived from status {chatter_log.render(status.name)}."
        ),
    )


# ── Sequencing rules ──────────────────────────────────────────────────────────


def assert_previous_statuses_complete(
    db: Session, milestone: StudyMilestone, *, company_id: UUID, force: bool = False
) -> None:
    """Refuse work on a milestone whose predecessors are still open.

    The legacy rule, written once instead of three times. ``force`` exists
    because out-of-order work genuinely happens — a sample ships early, an
    instrument frees up — and the legacy system's answer was an exception with
    no way past it, so people edited the dates directly and the guard achieved
    nothing.
    """
    if force:
        return

    this_status = (
        db.query(StudyStatus).filter(StudyStatus.id == milestone.status_id).first()
    )
    if this_status is None:
        return

    open_before = (
        db.query(StudyMilestone.id)
        .join(StudyStatus, StudyMilestone.status_id == StudyStatus.id)
        .filter(
            StudyMilestone.study_id == milestone.study_id,
            StudyMilestone.company_id == company_id,
            StudyStatus.sequence < this_status.sequence,
            StudyMilestone.date_actual_completion.is_(None),
        )
        .count()
    )
    if open_before:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "milestone.previous_statuses_incomplete",
                "message": (
                    f"{open_before} milestone(s) in earlier statuses are still "
                    "open. Complete them first."
                ),
                "open_before": open_before,
            },
        )


def assert_study_has_value(study: Study) -> None:
    """Refuse to record milestone progress against a study worth nothing.

    A milestone's start/completion dates are what revenue recognition reads
    to decide how much of the study has been earned (``services/financials.py``).
    Recording progress while ``base_study_value`` is still $0.00 — won but
    never priced, or priced and then zeroed out — would let that computation
    walk forward against nothing, the exact gap completing a milestone is
    supposed to measure. Not overridable by ``force``: that flag exists for
    out-of-order *sequencing*, a scheduling concern, not for a study's price.
    """
    financials = study.financials
    base_value = Decimal(financials.base_study_value) if financials else Decimal(0)
    if base_value == 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.study_has_no_value",
                "message": (
                    "This study's base value is $0.00. Set a base value before "
                    "recording milestone start or completion dates."
                ),
            },
        )


def assert_study_has_number(study: Study) -> None:
    """Refuse to record milestone progress against a study with no study number.

    ``study_number`` is only assigned once a study reaches Won
    (``services/numbering.py``); a study without one isn't a confirmed piece
    of work yet, so there's nothing for a recorded start/completion date to
    attach to — and no number to show on the audit trail entry it would
    create. Not overridable by ``force``: that flag exists for out-of-order
    *sequencing*, a scheduling concern, not for whether the study is real yet.
    """
    if not study.study_number:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.study_has_no_number",
                "message": (
                    "This study doesn't have a study number yet. It must reach "
                    "Won before milestone start or completion dates can be recorded."
                ),
            },
        )


# ── Recording work ────────────────────────────────────────────────────────────


def mark_started(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    on: date_type | None = None,
    reason: str | None = None,
    force: bool = False,
) -> StudyMilestone:
    """Record that work began. A reason is welcome but not required.

    Also lets ``state`` catch up (see ``recompute_status``) — starting a
    milestone rarely moves it on its own (the hops it may unlock are gated on
    *completion*, not start), but a study whose ``state`` fell behind for some
    other reason gets a chance to correct here too, the same as on completion.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)
    assert_previous_statuses_complete(db, milestone, company_id=company_id, force=force)
    assert_study_has_number(study)
    assert_study_has_value(study)

    when = on or date_type.today()
    chatter_log.assert_reason_for(ENTITY, ["date_actual_start"], reason)

    old = milestone.date_actual_start
    milestone.date_actual_start = when
    milestone.version += 1
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study_id,
        changes={"date_actual_start": (old, when)},
        actor_id=actor_id,
        what=_label(db, milestone, company_id=company_id),
        reason=reason,
    )
    recompute_status(db, study, company_id=company_id, actor_id=actor_id)
    safe_commit(db)
    db.refresh(milestone)
    return milestone


def mark_complete(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    on: date_type | None = None,
    reason: str | None = None,
    force: bool = False,
) -> StudyMilestone:
    """Record that work finished, and re-derive the study's status.

    Completing a milestone is the event that moves a study through its statuses
    and therefore its recognised revenue, which is why the recompute is part of
    this call rather than something a caller has to remember.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)
    assert_previous_statuses_complete(db, milestone, company_id=company_id, force=force)
    assert_study_has_number(study)
    assert_study_has_value(study)

    when = on or date_type.today()
    if milestone.date_actual_start is not None and when < milestone.date_actual_start:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.completed_before_started",
                "message": (
                    f"Completion ({when}) cannot precede the actual start "
                    f"({milestone.date_actual_start})."
                ),
            },
        )

    chatter_log.assert_reason_for(ENTITY, ["date_actual_completion"], reason)

    changes = {"date_actual_completion": (milestone.date_actual_completion, when)}
    milestone.date_actual_completion = when
    if milestone.date_actual_start is None:
        # Completing something never marked started is ordinary for one-day
        # activities; record the start rather than leaving a gap the audit
        # trail cannot explain.
        changes["date_actual_start"] = (None, when)
        milestone.date_actual_start = when
    milestone.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        changes=changes,
        actor_id=actor_id,
        what=_label(db, milestone, company_id=company_id),
        reason=reason,
    )
    recompute_status(db, study, company_id=company_id, actor_id=actor_id)
    safe_commit(db)
    db.refresh(milestone)
    return milestone


def reopen(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> StudyMilestone:
    """Clear a completion recorded in error, and re-derive the status.

    Regulated, so the reason is required rather than optional — an actual date
    that appears and then disappears is exactly what an inspector asks about.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)
    if milestone.date_actual_completion is None:
        return milestone

    old = milestone.date_actual_completion
    milestone.date_actual_completion = None
    milestone.version += 1
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study.id,
        changes={"date_actual_completion": (old, None)},
        actor_id=actor_id,
        what=_label(db, milestone, company_id=company_id),
        reason=reason,
    )
    recompute_status(db, study, company_id=company_id, actor_id=actor_id)
    safe_commit(db)
    db.refresh(milestone)
    return milestone


# ── Editing ───────────────────────────────────────────────────────────────────


def update_milestone(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyMilestone:
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    reason = payload.pop("reason", None)

    if expected_version is not None and milestone.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "milestone.version_conflict",
                "message": (
                    "This milestone was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": milestone.version,
            },
        )

    rejected = set(payload) - MILESTONE_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "milestone.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". Actual dates go through start/complete."
                ),
                "fields": sorted(rejected),
            },
        )

    if payload.get("related_milestone_id") is not None:
        get_milestone(
            db, study_id, payload["related_milestone_id"], company_id=company_id
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(milestone, field)
        if old != new:
            changes[field] = (old, new)
            setattr(milestone, field, new)

    if "related_milestone_id" in changes:
        # Another milestone, not a reference row -- it has no `name`/`label`
        # column for the generic FK resolver to find, so it is named the same
        # way `add_dependency` names one: by its activity.
        def _related_label(milestone_id: UUID | None) -> str | None:
            if milestone_id is None:
                return None
            related = (
                scoped(db, StudyMilestone, company_id)
                .filter(StudyMilestone.id == milestone_id)
                .first()
            )
            return _label(db, related, company_id=company_id) if related else None

        old_id, new_id = changes["related_milestone_id"]
        changes["related_milestone_id"] = (
            _related_label(old_id) or old_id,
            _related_label(new_id) or new_id,
        )

    if changes:
        milestone.version += 1
    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=study_id,
        changes=changes,
        actor_id=actor_id,
        what=_label(db, milestone, company_id=company_id),
        reason=reason,
        obj=milestone,
    )
    safe_commit(db)
    db.refresh(milestone)
    return milestone


def delete_milestone(
    db: Session,
    study_id: UUID,
    milestone_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> None:
    """Delete a milestone. Held behind its own verb (legacy "Can Delete
    Milestone"), and refused once work has been recorded against it."""
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    milestone = get_milestone(db, study_id, milestone_id, company_id=company_id)

    if milestone.date_actual_start or milestone.date_actual_completion:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "milestone.has_actuals",
                "message": (
                    "Work has been recorded against this milestone. Correct the "
                    "dates rather than deleting the record of them."
                ),
            },
        )

    # Dependency edges and date-change-request history are real records, not
    # this milestone's own composition — CASCADE would otherwise destroy them
    # silently.
    assert_not_referenced(
        db,
        "sr_study_milestone",
        milestone.id,
        label="This milestone",
        include_cascade=(
            "sr_milestone_dependency",
            "sr_milestone_date_change_request",
        ),
    )

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        what=_label(db, milestone, company_id=company_id),
        reason=reason,
    )
    db.delete(milestone)
    recompute_status(db, study, company_id=company_id, actor_id=actor_id)
    safe_commit(db)


# ── Dependencies ──────────────────────────────────────────────────────────────


def list_dependencies(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[MilestoneDependency]:
    ids = [m.id for m in _milestones_for(db, study_id, company_id=company_id).all()]
    if not ids:
        return []
    return (
        scoped(db, MilestoneDependency, company_id)
        .filter(MilestoneDependency.successor_id.in_(ids))
        .all()
    )


def _would_cycle(
    db: Session, *, company_id: UUID, predecessor_id: UUID, successor_id: UUID
) -> bool:
    """Would this link let the graph reach the predecessor from the successor?

    The database catches a one-step cycle; longer ones need the whole graph, so
    they are caught here. A cycle would make the date cascade non-terminating.
    """
    edges: dict[UUID, list[UUID]] = {}
    for dependency in scoped(db, MilestoneDependency, company_id).all():
        edges.setdefault(dependency.predecessor_id, []).append(dependency.successor_id)

    seen: set[UUID] = set()
    stack = [successor_id]
    while stack:
        node = stack.pop()
        if node == predecessor_id:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(edges.get(node, ()))
    return False


def add_dependency(
    db: Session, study_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> MilestoneDependency:
    predecessor = get_milestone(
        db, study_id, data.predecessor_id, company_id=company_id
    )
    successor = get_milestone(db, study_id, data.successor_id, company_id=company_id)

    if _would_cycle(
        db,
        company_id=company_id,
        predecessor_id=predecessor.id,
        successor_id=successor.id,
    ):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "milestone.dependency_cycle",
                "message": (
                    "That link would make the schedule circular, and the date "
                    "cascade would never settle."
                ),
            },
        )

    dependency = MilestoneDependency(
        company_id=company_id,
        predecessor_id=predecessor.id,
        successor_id=successor.id,
        relation_type=data.relation_type,
        lag_days=data.lag_days,
    )
    db.add(dependency)
    safe_flush(db)
    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        body=(
            "Dependency added: "
            f"{_label(db, predecessor, company_id=company_id)} → "
            f"{_label(db, successor, company_id=company_id)}"
        ),
    )
    safe_commit(db)
    db.refresh(dependency)
    return dependency


def delete_dependency(
    db: Session,
    study_id: UUID,
    dependency_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    dependency = get_or_404(
        db, MilestoneDependency, dependency_id, company_id, label="Dependency"
    )
    # Confirm it belongs to this study before removing it.
    get_milestone(db, study_id, dependency.successor_id, company_id=company_id)

    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study_id,
        actor_id=actor_id,
        body=(
            "Dependency removed: "
            f"{_label(db, dependency.predecessor, company_id=company_id)} → "
            f"{_label(db, dependency.successor, company_id=company_id)}"
        ),
    )
    db.delete(dependency)
    safe_commit(db)


# ── Feeds ─────────────────────────────────────────────────────────────────────


def calendar_feed(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    study_id: UUID | None = None,
    user_responsible_id: UUID | None = None,
) -> list[StudyMilestone]:
    """Milestones in a date window, across studies.

    Spec 6 asks for a milestone calendar both per study and cross-study; the
    same query serves both, filtered.
    """
    query = scoped(db, StudyMilestone, company_id)
    if study_id is not None:
        query = query.filter(StudyMilestone.study_id == study_id)
    if user_responsible_id is not None:
        query = query.filter(StudyMilestone.user_responsible_id == user_responsible_id)
    if date_from is not None:
        query = query.filter(
            (StudyMilestone.date_estimated_completion >= date_from)
            | (StudyMilestone.date_actual_completion >= date_from)
        )
    if date_to is not None:
        query = query.filter(
            (StudyMilestone.date_estimated_start <= date_to)
            | (StudyMilestone.date_actual_start <= date_to)
        )
    return query.order_by(
        StudyMilestone.date_estimated_start, StudyMilestone.sequence
    ).all()
