"""Analytics, CSV export, and the per-animal clinical history (timeline + PDF).

Replaces the addon's pivot/graph "Task Analysis" views with figures a
facility actually reports on: SLA compliance, time to start and to complete,
outcomes, the commonest signs and drugs, dose compliance.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.validators import field_error

from ..models import (
    OPEN_CASE_STATES,
    CaseOutcome,
    CaseState,
    DoseStatus,
    EndpointLevel,
    ObservationStatus,
    VetCareType,
    VetCase,
    VetCaseAnimal,
    VetClinicalSign,
    VetEndpointScore,
    VetExamNote,
    VetObservation,
    VetObservationAnimal,
    VetObservationSign,
    VetTreatmentDose,
    VetTreatmentPlan,
)
from ..schemas import AnimalHistory, CountByKey, ReportSummary, TimelineEntry
from .animals import summary as animal_summary
from .cases import PRIORITY_LABEL, Actor, visible_query
from .common import company_today, user_label
from .welfare import score_response

STATE_LABEL = {
    CaseState.draft: "Draft",
    CaseState.submitted: "Submitted",
    CaseState.in_progress: "In Progress",
    CaseState.completed: "Completed",
    CaseState.cancelled: "Cancelled",
}


OUTCOME_LABEL = {
    CaseOutcome.resolved: "Resolved",
    CaseOutcome.ongoing: "Ongoing / chronic",
    CaseOutcome.euthanized: "Euthanized",
    CaseOutcome.died: "Died",
    CaseOutcome.transferred: "Transferred",
}

ENDPOINT_LABEL = {
    EndpointLevel.normal: "Normal",
    EndpointLevel.warn: "Watch",
    EndpointLevel.critical: "Critical",
}


def _window(
    db: Session, company_id: UUID, date_from: date | None, date_to: date | None
) -> tuple[date, date]:
    """The report period: default the last 90 days to today (company time);
    a "to" before the "from" is refused, not silently swapped (CB-01)."""
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To date must be on or after From date.")
    date_to = date_to or company_today(db, company_id)
    date_from = date_from or (date_to - timedelta(days=89))
    return date_from, date_to


def summary(
    db: Session,
    *,
    company_id: UUID,
    actor: Actor,
    date_from: date | None,
    date_to: date | None,
) -> ReportSummary:
    date_from, date_to = _window(db, company_id, date_from, date_to)
    cases = (
        visible_query(db, company_id=company_id, actor=actor)
        .filter(VetCase.request_date >= date_from, VetCase.request_date <= date_to)
        .all()
    )
    total = len(cases)
    completed = [c for c in cases if c.state == CaseState.completed]
    open_cases = [c for c in cases if c.state in OPEN_CASE_STATES]

    def hours(a: datetime | None, b: datetime | None) -> float | None:
        if a is None or b is None:
            return None
        return max((b - a).total_seconds() / 3600, 0)

    to_start = [
        h
        for c in cases
        if (h := hours(c.submitted_at or c.created_at, c.started_at)) is not None
    ]
    to_complete = [
        h
        for c in completed
        if (h := hours(c.submitted_at or c.created_at, c.completed_at)) is not None
    ]
    with_due = [c for c in completed if c.due_at and c.completed_at]
    sla_met = (
        round(
            100
            * sum(1 for c in with_due if c.completed_at <= c.due_at)
            / len(with_due),
            1,
        )
        if with_due
        else None
    )

    def counts(pairs) -> list[CountByKey]:
        agg: dict[str, list] = {}
        for key, label in pairs:
            entry = agg.setdefault(key, [label, 0])
            entry[1] += 1
        return sorted(
            (CountByKey(key=k, label=v[0], count=v[1]) for k, v in agg.items()),
            key=lambda r: -r.count,
        )

    by_state = counts((c.state.value, STATE_LABEL[c.state]) for c in cases)
    by_care_type = counts((c.care_type.code, c.care_type.name) for c in cases)
    by_assignee = counts(
        (
            str(c.assigned_to_id) if c.assigned_to_id else "unassigned",
            user_label(c.assigned_to) or "Unassigned",
        )
        for c in cases
    )
    by_outcome = counts(
        (c.outcome.value, OUTCOME_LABEL[c.outcome]) for c in completed if c.outcome
    )

    months: dict[str, dict] = {}
    for c in cases:
        key = c.request_date.strftime("%Y-%m")
        row = months.setdefault(key, {"month": key, "opened": 0, "completed": 0})
        row["opened"] += 1
        if c.state == CaseState.completed:
            row["completed"] += 1
    by_month = [months[k] for k in sorted(months)]

    start_dt = datetime.combine(date_from, time.min, tzinfo=UTC)
    end_dt = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)

    sign_rows = (
        db.query(
            VetClinicalSign.id, VetClinicalSign.name, func.count(VetObservationSign.id)
        )
        .join(VetObservationSign, VetObservationSign.sign_id == VetClinicalSign.id)
        .join(VetObservation, VetObservation.id == VetObservationSign.observation_id)
        .filter(
            VetObservation.company_id == company_id,
            VetObservation.observed_at >= start_dt,
            VetObservation.observed_at < end_dt,
        )
        .group_by(VetClinicalSign.id, VetClinicalSign.name)
        .order_by(func.count(VetObservationSign.id).desc())
        .limit(10)
        .all()
    )
    drug_rows = (
        db.query(
            func.lower(VetTreatmentPlan.drug_name),
            func.min(VetTreatmentPlan.drug_name),
            func.count(),
        )
        .filter(
            VetTreatmentPlan.company_id == company_id,
            VetTreatmentPlan.start_date >= date_from,
            VetTreatmentPlan.start_date <= date_to,
        )
        .group_by(func.lower(VetTreatmentPlan.drug_name))
        .order_by(func.count().desc())
        .limit(10)
        .all()
    )
    dose_counts = dict(
        db.query(VetTreatmentDose.status, func.count(VetTreatmentDose.id))
        .filter(
            VetTreatmentDose.company_id == company_id,
            VetTreatmentDose.due_at >= start_dt,
            VetTreatmentDose.due_at < end_dt,
            VetTreatmentDose.status != DoseStatus.due,
        )
        .group_by(VetTreatmentDose.status)
        .all()
    )
    decided = sum(dose_counts.values())
    dose_compliance = (
        round(100 * dose_counts.get(DoseStatus.given, 0) / decided, 1)
        if decided
        else None
    )
    obs_counts = dict(
        db.query(VetObservation.status, func.count(VetObservation.id))
        .filter(
            VetObservation.company_id == company_id,
            VetObservation.observed_at >= start_dt,
            VetObservation.observed_at < end_dt,
        )
        .group_by(VetObservation.status)
        .all()
    )

    return ReportSummary(
        date_from=date_from,
        date_to=date_to,
        total_cases=total,
        completed_cases=len(completed),
        open_cases=len(open_cases),
        sla_met_pct=sla_met,
        median_hours_to_start=round(median(to_start), 1) if to_start else None,
        median_hours_to_complete=round(median(to_complete), 1) if to_complete else None,
        by_state=by_state,
        by_care_type=by_care_type,
        by_assignee=by_assignee,
        by_outcome=by_outcome,
        by_month=by_month,
        top_signs=[CountByKey(key=str(i), label=n, count=c) for i, n, c in sign_rows],
        top_drugs=[CountByKey(key=k, label=n, count=c) for k, n, c in drug_rows],
        dose_compliance_pct=dose_compliance,
        observations=sum(obs_counts.values()),
        escalated_observations=int(obs_counts.get(ObservationStatus.escalated, 0)),
    )


def cases_csv(
    db: Session,
    *,
    company_id: UUID,
    actor: Actor,
    date_from: date | None,
    date_to: date | None,
) -> str:
    date_from, date_to = _window(db, company_id, date_from, date_to)
    rows = (
        visible_query(db, company_id=company_id, actor=actor)
        .filter(VetCase.request_date >= date_from, VetCase.request_date <= date_to)
        .order_by(VetCase.request_date, VetCase.number)
        .all()
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "Number",
            "Title",
            "Animals",
            "Care Type",
            "Priority",
            "Status",
            "Request Date",
            "Due",
            "Requested By",
            "Assigned To",
            "Started",
            "Completed",
            "Outcome",
            "Diagnosis",
            "Description",
        ]
    )
    for c in rows:
        writer.writerow(
            [
                c.number,
                c.title or "",
                "; ".join(
                    link.test_system.name for link in c.animal_links if link.test_system
                ),
                c.care_type.name,
                PRIORITY_LABEL[c.priority],
                STATE_LABEL[c.state],
                c.request_date.isoformat(),
                c.due_at.isoformat() if c.due_at else "",
                user_label(c.requested_by) or "",
                user_label(c.assigned_to) or "",
                c.started_at.isoformat() if c.started_at else "",
                c.completed_at.isoformat() if c.completed_at else "",
                OUTCOME_LABEL[c.outcome] if c.outcome else "",
                c.diagnosis or "",
                c.description,
            ]
        )
    return out.getvalue()


# ── Clinical history ─────────────────────────────────────────────────────


def _fmt_g(grams) -> str:
    g = float(grams)
    return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.1f} g"


def history(
    db: Session, animal_id: UUID, *, company_id: UUID, actor: Actor
) -> AnimalHistory:
    from api.v1.test_management.models import VeterinaryTreatment, Weight

    animal = animal_summary(db, animal_id, company_id=company_id)
    entries: list[TimelineEntry] = []

    case_ids = [
        cid
        for (cid,) in db.query(VetCaseAnimal.case_id).filter(
            VetCaseAnimal.company_id == company_id,
            VetCaseAnimal.test_system_id == animal_id,
        )
    ]
    cases = (
        visible_query(db, company_id=company_id, actor=actor)
        .filter(VetCase.id.in_(case_ids))
        .all()
        if case_ids
        else []
    )
    visible_ids = {c.id for c in cases}
    for c in cases:
        opened_at = (
            c.submitted_at
            or c.created_at
            or datetime.combine(c.request_date, time.min, tzinfo=UTC)
        )
        entries.append(
            TimelineEntry(
                at=opened_at,
                kind="case_opened",
                title=f"{c.number} opened — {c.care_type.name}",
                detail=c.title or c.description,
                actor=user_label(c.requested_by),
                case_id=c.id,
                level=c.priority.value,
            )
        )
        if c.completed_at:
            outcome = OUTCOME_LABEL[c.outcome] if c.outcome else "Completed"
            entries.append(
                TimelineEntry(
                    at=c.completed_at,
                    kind="case_closed",
                    title=f"{c.number} closed — {outcome}",
                    detail=" ".join(p for p in (c.diagnosis, c.completion_notes) if p)
                    or None,
                    actor=user_label(c.completed_by),
                    case_id=c.id,
                )
            )

    notes = (
        db.query(VetExamNote)
        .filter(
            VetExamNote.company_id == company_id,
            VetExamNote.test_system_id == animal_id,
            VetExamNote.case_id.in_(visible_ids or [None]),
            VetExamNote.signed_at.isnot(None),
        )
        .all()
    )
    for n in notes:
        vitals = []
        if n.temperature_c is not None:
            vitals.append(f"T {n.temperature_c}°C")
        if n.heart_rate:
            vitals.append(f"HR {n.heart_rate}")
        if n.respiratory_rate:
            vitals.append(f"RR {n.respiratory_rate}")
        detail = " · ".join(
            p
            for p in (
                " ".join(vitals) or None,
                n.assessment,
                n.plan and f"Plan: {n.plan}",
            )
            if p
        )
        entries.append(
            TimelineEntry(
                at=n.exam_at,
                kind="exam",
                title="Exam note" + (" (amendment)" if n.amends_id else ""),
                detail=detail or n.subjective or n.objective,
                actor=user_label(n.signed_by),
                case_id=n.case_id,
            )
        )

    plans = (
        db.query(VetTreatmentPlan)
        .filter(
            VetTreatmentPlan.company_id == company_id,
            VetTreatmentPlan.test_system_id == animal_id,
        )
        .all()
    )
    mirrored = {p.mirror_treatment_id for p in plans if p.mirror_treatment_id}
    for p in plans:
        dose = (
            f" {p.dose.normalize():f} {p.dose_unit or ''}".rstrip()
            if p.dose is not None
            else ""
        )
        entries.append(
            TimelineEntry(
                at=datetime.combine(p.start_date, time(8, 0), tzinfo=UTC),
                kind="treatment",
                title=f"Started {p.drug_name}{dose} {p.route.value.upper()} {p.frequency.value.upper()}",
                detail=p.instructions,
                actor=user_label(p.prescribed_by),
                case_id=p.case_id,
            )
        )
        if p.discontinued_at:
            entries.append(
                TimelineEntry(
                    at=p.discontinued_at,
                    kind="treatment_stopped",
                    title=f"Discontinued {p.drug_name}",
                    detail=p.discontinued_reason,
                    case_id=p.case_id,
                )
            )

    # Treatments recorded straight on the colony record (or imported from
    # Odoo) belong in the history too — except the ones a plan above wrote.
    for t in (
        db.query(VeterinaryTreatment)
        .filter(
            VeterinaryTreatment.company_id == company_id,
            VeterinaryTreatment.test_system_id == animal_id,
        )
        .all()
    ):
        if t.id in mirrored:
            continue
        entries.append(
            TimelineEntry(
                at=datetime.combine(t.treated_on, time(8, 0), tzinfo=UTC),
                kind="treatment",
                title=f"Treatment: {t.prescribed or 'unspecified'}",
                detail=" · ".join(p for p in (t.frequency, t.reason, t.comment) if p)
                or None,
                actor=user_label(t.treated_by),
            )
        )

    obs_rows = (
        db.query(VetObservation)
        .join(
            VetObservationAnimal,
            VetObservationAnimal.observation_id == VetObservation.id,
        )
        .filter(
            VetObservation.company_id == company_id,
            VetObservationAnimal.test_system_id == animal_id,
        )
        .all()
    )
    for o in obs_rows:
        signs = ", ".join(link.sign.name for link in o.sign_links if link.sign)
        entries.append(
            TimelineEntry(
                at=o.observed_at,
                kind="observation",
                title=f"{o.severity.value.title()} observation"
                + (f": {signs}" if signs else ""),
                detail=o.notes,
                actor=user_label(o.reported_by),
                case_id=o.case_id,
                level=o.severity.value,
            )
        )

    for w in (
        db.query(Weight)
        .filter(Weight.company_id == company_id, Weight.test_system_id == animal_id)
        .order_by(Weight.weighed_on.desc())
        .limit(60)
        .all()
    ):
        bcs = f" · BCS {w.bcs_score}" if w.bcs_score is not None else ""
        entries.append(
            TimelineEntry(
                at=datetime.combine(w.weighed_on, time(7, 0), tzinfo=UTC),
                kind="weight",
                title=f"Weighed {_fmt_g(w.grams)}{bcs}",
                actor=user_label(w.recorded_by),
            )
        )

    scores = (
        db.query(VetEndpointScore)
        .filter(
            VetEndpointScore.company_id == company_id,
            VetEndpointScore.test_system_id == animal_id,
        )
        .order_by(VetEndpointScore.scored_at)
        .all()
    )
    for s in scores:
        entries.append(
            TimelineEntry(
                at=s.scored_at,
                kind="endpoint",
                title=f"Endpoint score {s.total} ({ENDPOINT_LABEL[s.level]})",
                detail=s.notes,
                actor=user_label(s.scored_by),
                case_id=s.case_id,
                level=s.level.value,
            )
        )

    # The animal's health records, from body temperature to dental.
    from .record_timeline import record_entries

    entries.extend(record_entries(db, animal_id, company_id=company_id, actor=actor))

    entries.sort(key=lambda e: e.at, reverse=True)
    return AnimalHistory(
        animal=animal,
        timeline=entries,
        endpoint_scores=[score_response(s) for s in scores[-60:]],
    )


def history_pdf_context(
    db: Session, animal_id: UUID, *, company_id: UUID, actor: Actor
) -> dict:
    from api.v1.test_management.report_contexts import _company_ctx

    data = history(db, animal_id, company_id=company_id, actor=actor)
    a = data.animal
    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": f"Clinical History — {a.name}",
            "subtitle": " · ".join(
                p for p in (a.species, a.sex, a.location, a.room) if p
            ),
            "print_date": datetime.now().strftime("%Y-%m-%d"),
        },
        "animal": a,
        "timeline": data.timeline,
        "care_types": {
            ct.code: ct.name
            for ct in db.query(VetCareType).filter(VetCareType.company_id == company_id)
        },
    }
