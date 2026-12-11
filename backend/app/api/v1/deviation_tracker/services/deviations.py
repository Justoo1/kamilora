"""Deviation/NCR: creation, plain-field CRUD (ERP-603), the signed
review/author-sign/final-sign lifecycle (ERP-607), and severity-driven SLA
due-date computation (ERP-611).

Mirrors ``qadm.services.deviations`` in shape (same reason to co-locate
``capa_required``'s derivation next to ``recurrence_flag``'s), but is a
standalone implementation — see the module-level note in
``domain/state_machine.py`` for why.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.facility.models import Room
from api.v1.sequences import services as sequence_services
from api.v1.study_radar.models import Study
from api.v1.users.models import User
from core.context import current_actor_id
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import (
    FieldValueError,
    check_date_order,
    check_not_future,
    company_today,
    field_error,
)

from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    DEVIATION_TERMINAL_STATES,
    DeviationRecordType,
    DeviationSecondaryClassification,
    DeviationSeverity,
    DeviationState,
    DeviationTransitionContext,
    validate_deviation_transition,
)
from ..domain.validators import (
    ALL_SECONDARY_FIELDS,
    FieldRuleError,
    check_secondary_classification_fields,
)
from ..models import (
    Deviation,
    DeviationCategory,
    DeviationResponsible,
    DeviationTrackerLifecycleAction,
    GlpSubsection,
)
from . import audit, chatter_log, esignature, lifecycle_history

ENTITY_TYPE = "dvt_deviation"

#: Every one of these is a client-supplied foreign key the service previously
#: trusted outright — a generic ``setattr`` would happily link a Deviation to
#: another tenant's study/room/category/user with no error, only becoming
#: visible later as a confusing cross-tenant reference (or, for the user
#: fields, a real leak: the escalation sweep notifies whoever is listed in
#: ``reported_by_id``/``DeviationResponsible``, so a cross-tenant id there
#: means a stranger in another company gets notified about this one's data).
#: ``(model, label)`` — the model is queried by ``id`` *and* ``company_id``
#: together, so a wrong-tenant id is indistinguishable from a nonexistent one.
_COMPANY_SCOPED_REF_FIELDS: dict[str, tuple[type, str]] = {
    "study_id": (Study, "study"),
    "room_id": (Room, "room"),
    "category_id": (DeviationCategory, "category"),
    "glp_subsection_id": (GlpSubsection, "GLP subsection"),
    "reported_by_id": (User, "reported-by user"),
    "study_contributor_id": (User, "study contributor"),
    "study_director_id": (User, "study director"),
    "responsible_party_id": (User, "responsible party"),
    "assigned_to_id": (User, "assigned-to user"),
}


def _study_director_of(db: Session, study_id: UUID | None) -> UUID | None:
    """The study's own Study Director (Study Radar), as legacy filled it."""
    if study_id is None:
        return None
    return db.query(Study.study_director_id).filter(Study.id == study_id).scalar()


def _study_number_of(db: Session, study_id: UUID) -> str | None:
    return db.query(Study.study_number).filter(Study.id == study_id).scalar()


def _fills_study_director(secondary: DeviationSecondaryClassification | None) -> bool:
    """Legacy filled the SD from the study except on a method deviation,
    whose Study Director may be an external one, typed by hand."""
    return secondary is not DeviationSecondaryClassification.method


def _validate_company_scoped_refs(
    db: Session, *, company_id: UUID, fields: dict
) -> None:
    for field_name, (model, ref_label) in _COMPANY_SCOPED_REF_FIELDS.items():
        value = fields.get(field_name)
        if value is None:
            continue
        exists = (
            db.query(model.id)
            .filter(model.id == value, model.company_id == company_id)
            .first()
        )
        if exists is None:
            message = f"No {ref_label} with that id exists in this company."
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "reference.not_found",
                    "message": message,
                    "field": field_name,
                    "fields": {field_name: message},
                },
            )


#: Severity-tiered SLA (ERP-611) — critical=1d/major=3d/minor=7d/none=14d,
#: the one numeric convention this module keeps from the legacy module,
#: validated against market research as an industry-standard tiering rather
#: than one author's invention (see docs/JIRA_DEVIATION_TRACKER_SPRINTS.md).
_SLA_DAYS_BY_SEVERITY: dict[DeviationSeverity, int] = {
    DeviationSeverity.critical: 1,
    DeviationSeverity.major: 3,
    DeviationSeverity.minor: 7,
    DeviationSeverity.none: 14,
}

#: Severity tiers that make a linked CAPA mandatory (ERP-611) — drives the
#: frontend's "convert to CAPA" warning banner, not an endpoint of its own.
_CAPA_REQUIRED_SEVERITIES = frozenset(
    {DeviationSeverity.critical, DeviationSeverity.major}
)


def _compute_sla_due_date(severity: DeviationSeverity, reference_date: date) -> date:
    return reference_date + timedelta(days=_SLA_DAYS_BY_SEVERITY[severity])


#: One sequence per record type — independent no-gap series (DEV-/NCR-), so a
#: run of NCRs never leaves gaps in the deviation series an inspector would
#: ask about. Codes registered in ``api/v1/sequences/seed.py``.
_SEQUENCE_CODE_BY_RECORD_TYPE = {
    DeviationRecordType.deviation: "dvt_deviation",
    DeviationRecordType.non_conformance: "dvt_ncr",
}


def get_deviation(db: Session, deviation_id: UUID, *, company_id: UUID) -> Deviation:
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise HTTPException(status_code=404, detail="Deviation not found")
    return deviation


#: Column-heading sort keys for ``GET /deviations`` (``?sort=key`` / ``-key``).
#: Enum columns sort in their declared order — severity none→critical and
#: state draft→cancelled, i.e. workflow order rather than alphabetical.
DEVIATION_SORT_COLUMNS = {
    "deviation_number": func.lower(Deviation.deviation_number),
    "record_type": Deviation.record_type,
    "severity": Deviation.severity,
    "functional_area": Deviation.functional_area,
    "department_impacted": Deviation.department_impacted,
    "state": Deviation.state,
    "due_date": Deviation.due_date,
    "date_of_occurrence": Deviation.date_of_occurrence,
    "created_at": Deviation.created_at,
}


def list_deviations(
    db: Session,
    *,
    company_id: UUID,
    state: DeviationState | None = None,
    severity: str | None = None,
    functional_area: str | None = None,
    department_impacted: str | None = None,
    category_id: UUID | None = None,
    include_inactive: bool = False,
    active_only: bool = False,
    overdue_only: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[Deviation]:
    """``active_only``/``overdue_only`` mirror ``services/dashboard.py``'s own
    ``active_deviations``/``overdue_deviations`` definitions exactly, so a
    dashboard stat card's link shows precisely the records the count
    represents, not a superset. ``date_from``/``date_to`` filter on
    ``func.date(created_at)`` (not a bare datetime comparison), same
    same-day-row fix already applied in ``services/analytics.py``."""
    query = db.query(Deviation).filter(Deviation.company_id == company_id)
    if state is not None:
        query = query.filter(Deviation.state == state)
    if severity is not None:
        query = query.filter(Deviation.severity == severity)
    if functional_area is not None:
        query = query.filter(Deviation.functional_area == functional_area)
    if department_impacted is not None:
        query = query.filter(Deviation.department_impacted == department_impacted)
    if category_id is not None:
        query = query.filter(Deviation.category_id == category_id)
    if not include_inactive:
        query = query.filter(Deviation.is_active.is_(True))
    if active_only:
        query = query.filter(Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES)))
    if overdue_only:
        today = company_today(db, company_id)
        query = query.filter(
            Deviation.due_date.isnot(None),
            Deviation.due_date < today,
            Deviation.state.notin_(list(DEVIATION_TERMINAL_STATES)),
        )
    if date_from is not None:
        query = query.filter(func.date(Deviation.created_at) >= date_from)
    if date_to is not None:
        query = query.filter(func.date(Deviation.created_at) <= date_to)
    match = ilike_any(
        q,
        Deviation.deviation_number,
        Deviation.description,
        Deviation.protocol_deviation_number,
        Deviation.facility_deviation_number,
        Deviation.study_number,
    )
    if match is not None:
        query = query.filter(match)
    query = apply_sort(
        query,
        sort,
        DEVIATION_SORT_COLUMNS,
        default=Deviation.created_at.desc(),
        tiebreak=Deviation.id,
    )
    return query.all()


# ── Lifecycle guards (CB-27) ──────────────────────────────────────────────


def _locked_reason(deviation: Deviation) -> str | None:
    """Why this deviation is read-only, or None when it can still change.
    A completed or cancelled record is final; an archived one must be
    unarchived first. Enforced here, not only by hiding buttons."""
    if deviation.is_active is False:
        return "This deviation is archived. Unarchive it before making changes."
    if deviation.state in DEVIATION_TERMINAL_STATES:
        return (
            f"This deviation is {label(deviation.state)} and can no longer be changed."
        )
    return None


def ensure_editable(deviation: Deviation) -> None:
    reason = _locked_reason(deviation)
    if reason is not None:
        raise HTTPException(
            status_code=409, detail={"code": "deviation.locked", "message": reason}
        )


def _raise_field(exc: FieldValueError | FieldRuleError) -> None:
    raise field_error(exc.field, str(exc)) from exc


def _check_dates(
    db: Session,
    *,
    company_id: UUID,
    date_of_occurrence: date | None,
    date_initiated: date | None,
    changed: set[str] | None = None,
) -> None:
    """Date of Occurrence ≤ Date Initiated, and neither in the future in the
    company's time zone (CB-01/CB-02, DEV-BUG-04). ``changed`` limits the
    past-only check to fields actually being written, so an old record
    whose stored value predates this rule can still be edited elsewhere."""
    today = company_today(db, company_id)
    for field, value, field_label in (
        ("date_of_occurrence", date_of_occurrence, "Date of Occurrence"),
        ("date_initiated", date_initiated, "Date Initiated"),
    ):
        if changed is None or field in changed:
            check_not_future(value, today=today, label=field_label, field=field)
    try:
        check_date_order(
            date_of_occurrence,
            date_initiated,
            start_label="Date of Occurrence",
            end_label="Date Initiated",
            end_field="date_initiated",
        )
    except FieldValueError as exc:
        if changed is not None and not changed & {
            "date_of_occurrence",
            "date_initiated",
        }:
            return
        # Put the message under whichever of the two the user just changed.
        field = (
            "date_of_occurrence"
            if changed is not None and "date_initiated" not in changed
            else exc.field
        )
        message = (
            "Date of Occurrence must be on or before Date Initiated."
            if field == "date_of_occurrence"
            else str(exc)
        )
        raise field_error(field, message) from exc


def _draw_deviation_number(
    db: Session, company_id: UUID, record_type: DeviationRecordType
) -> str:
    sequence_code = _SEQUENCE_CODE_BY_RECORD_TYPE[record_type]
    draw = sequence_services.next_by_code(db, company_id, sequence_code)
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail=f"No '{sequence_code}' sequence configured for this company",
        )
    return draw.formatted


def create_deviation(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    record_type: DeviationRecordType,
    description: str,
    **fields,
) -> Deviation:
    _validate_company_scoped_refs(db, company_id=company_id, fields=fields)

    severity = fields.get("severity", DeviationSeverity.none)
    today = company_today(db, company_id)
    fields.setdefault("due_date", _compute_sla_due_date(severity, today))
    fields.setdefault("capa_required", severity in _CAPA_REQUIRED_SEVERITIES)
    #: Legacy defaults "date initiated" to today but lets it be backdated —
    #: only fill it in when the caller didn't supply one.
    if fields.get("date_initiated") is None:
        fields["date_initiated"] = today
    if fields.get("assigned_to_id") is None:
        fields["assigned_to_id"] = actor_id
    if fields.get("study_id") is not None:
        fields["study_number"] = _study_number_of(db, fields["study_id"])
    if fields.get("study_director_id") is None and _fills_study_director(
        fields.get("secondary_classification")
    ):
        fields["study_director_id"] = _study_director_of(db, fields.get("study_id"))
    _check_dates(
        db,
        company_id=company_id,
        date_of_occurrence=fields.get("date_of_occurrence"),
        date_initiated=fields["date_initiated"],
    )

    deviation = Deviation(
        company_id=company_id,
        deviation_number=_draw_deviation_number(db, company_id, record_type),
        record_type=record_type,
        description=description,
        state=DeviationState.draft,
        **fields,
    )
    db.add(deviation)
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=deviation.id,
        actor_id=actor_id,
        what=f"{label(record_type)} {deviation.deviation_number}",
    )
    safe_commit(db)
    return deviation


def update_deviation(
    db: Session, deviation_id: UUID, *, company_id: UUID, **fields
) -> Deviation:
    """``fields`` is expected to already be
    ``DeviationUpdate.model_dump(exclude_unset=True)`` from the controller, so
    an explicit ``null`` is honored rather than skipped."""
    deviation = get_deviation(db, deviation_id, company_id=company_id)

    #: A completed/cancelled/archived record is read-only (CB-27, DEV-BUG-06)
    #: — archiving/unarchiving itself is the one change still allowed.
    if set(fields) - {"is_active"}:
        ensure_editable(deviation)

    _validate_company_scoped_refs(db, company_id=company_id, fields=fields)

    #: Re-check the *resulting* record, not just this payload's diff — a PATCH
    #: that only sends ``sop_number`` must still be validated against whatever
    #: ``secondary_classification`` ends up being on the row (existing or
    #: incoming), so a two-step "create draft, fill in classification later"
    #: flow can't bypass the rule just because the fields arrived separately.
    resulting = {
        "secondary_classification": fields.get(
            "secondary_classification", deviation.secondary_classification
        ),
        **{f: fields.get(f, getattr(deviation, f)) for f in ALL_SECONDARY_FIELDS},
    }
    try:
        check_secondary_classification_fields(resulting)
    except FieldRuleError as exc:
        _raise_field(exc)

    if {"date_of_occurrence", "date_initiated"} & set(fields):
        _check_dates(
            db,
            company_id=company_id,
            date_of_occurrence=fields.get(
                "date_of_occurrence", deviation.date_of_occurrence
            ),
            date_initiated=fields.get("date_initiated", deviation.date_initiated),
            changed=set(fields),
        )

    #: A linked study's own number is the deviation's; one typed for a study
    #: not in Kamilora yet stays until a study is linked.
    #: Taking the study off takes its number too, or the nightly link would
    #: put it straight back.
    resulting_study = fields.get("study_id", deviation.study_id)
    if "study_id" in fields and fields["study_id"] != deviation.study_id:
        if resulting_study is not None:
            fields["study_number"] = _study_number_of(db, resulting_study)
        elif "study_number" not in fields:
            fields["study_number"] = None
    elif "study_number" in fields and resulting_study is not None:
        del fields["study_number"]

    #: A new study brings its Study Director, unless one is chosen in the
    #: same change or the deviation is against a method.
    if (
        "study_id" in fields
        and fields["study_id"] != deviation.study_id
        and "study_director_id" not in fields
        and _fills_study_director(
            fields.get("secondary_classification", deviation.secondary_classification)
        )
    ):
        fields["study_director_id"] = _study_director_of(db, fields["study_id"])

    #: SLA due-date + capa_required recompute (ERP-611) — only while the
    #: record hasn't yet left draft/in_progress. Don't silently move a due
    #: date on a record already past review; the severity value itself can
    #: still change at any state, only this recompute is skipped.
    severity = fields.get("severity", "__unset__")
    if (
        severity != "__unset__"
        and severity != deviation.severity
        and deviation.state in (DeviationState.draft, DeviationState.in_progress)
    ):
        fields["due_date"] = _compute_sla_due_date(
            severity, deviation.created_at.date()
        )
        fields["capa_required"] = severity in _CAPA_REQUIRED_SEVERITIES

    before = audit.snapshot(deviation, audit.DEVIATION_LABELLED_FIELDS)
    recurrence_of_id = fields.get("recurrence_of_id", "__unset__")
    for key, value in fields.items():
        setattr(deviation, key, value)
    if recurrence_of_id != "__unset__":
        deviation.recurrence_flag = recurrence_of_id is not None
    audit.record_changes(
        db,
        obj=deviation,
        res_model=ENTITY_TYPE,
        before=before,
        fields=audit.DEVIATION_LABELLED_FIELDS,
    )
    safe_commit(db)
    return deviation


def list_responsible_users(
    db: Session, deviation_id: UUID, *, company_id: UUID
) -> list[UUID]:
    """The ``individuals_responsible`` set (legacy's many2many) — also the
    escalation sweep's recipient list, falling back to ``reported_by_id``
    when empty (see ``tasks.py::_deviation_recipients``)."""
    get_deviation(db, deviation_id, company_id=company_id)  # 404s if missing
    rows = (
        db.query(DeviationResponsible)
        .filter(DeviationResponsible.deviation_id == deviation_id)
        .all()
    )
    return [row.user_id for row in rows if row.user_id is not None]


def set_responsible_users(
    db: Session, deviation_id: UUID, *, company_id: UUID, user_ids: list[UUID]
) -> list[UUID]:
    """Full-set replace — delete rows not in ``user_ids``, insert the rest,
    respecting ``uq_dvt_deviation_responsible``."""
    ensure_editable(get_deviation(db, deviation_id, company_id=company_id))

    if user_ids:
        found = {
            row.id
            for row in db.query(User.id).filter(
                User.id.in_(user_ids), User.company_id == company_id
            )
        }
        unknown = set(user_ids) - found
        if unknown:
            message = "One or more selected users don't belong to this company."
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "reference.not_found",
                    "message": message,
                    "field": "user_ids",
                    "fields": {"user_ids": message},
                },
            )

    existing = (
        db.query(DeviationResponsible)
        .filter(DeviationResponsible.deviation_id == deviation_id)
        .all()
    )
    existing_ids = {row.user_id for row in existing}
    wanted_ids = set(user_ids)
    _log_responsible_change(
        db,
        deviation_id,
        company_id=company_id,
        added=wanted_ids - existing_ids,
        removed=existing_ids - wanted_ids,
    )

    for row in existing:
        if row.user_id not in wanted_ids:
            db.delete(row)
    for user_id in wanted_ids - existing_ids:
        db.add(
            DeviationResponsible(
                company_id=company_id,
                deviation_id=deviation_id,
                user_id=user_id,
            )
        )
    safe_commit(db)
    return list(wanted_ids)


def _log_responsible_change(
    db: Session,
    deviation_id: UUID,
    *,
    company_id: UUID,
    added: set,
    removed: set,
) -> None:
    """Who answers for a deviation is a GLP fact Odoo tracked; here it is a
    child-row set, which Chatter's column tracking cannot see."""
    if not added and not removed:
        return
    names: dict[object, str] = {
        u.id: str((u.profile.full_name if u.profile else None) or u.email)
        for u in db.query(User).filter(User.id.in_(added | removed))
    }

    def _list(ids: set) -> str:
        return ", ".join(sorted(names.get(i, str(i)) for i in ids))

    parts = []
    if added:
        parts.append(f"added {_list(added)}")
    if removed:
        parts.append(f"removed {_list(removed)}")
    chatter_log.log(
        db,
        company_id=company_id,
        res_model="dvt_deviation",
        res_id=deviation_id,
        actor_id=current_actor_id.get(),
        body="Individuals responsible: " + "; ".join(parts) + ".",
    )


def _signed_deviation_content(db: Session, deviation_id: UUID) -> dict:
    deviation = db.query(Deviation).filter(Deviation.id == deviation_id).one()
    return {
        "deviation_number": deviation.deviation_number,
        "record_type": deviation.record_type.value,
        "description": deviation.description,
        "investigation_summary": deviation.investigation_summary,
        "root_cause_summary": deviation.root_cause_summary,
        "severity": deviation.severity.value,
        "disposition_outcome": (
            deviation.disposition_outcome.value
            if deviation.disposition_outcome
            else None
        ),
        "disposition_reason": deviation.disposition_reason,
        "capa_id": str(deviation.capa_id) if deviation.capa_id else None,
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_deviation_content)


def _build_context(
    deviation: Deviation, *, actor_id: UUID | None
) -> DeviationTransitionContext:
    return DeviationTransitionContext(
        investigation_summary_set=bool((deviation.investigation_summary or "").strip()),
        is_author=actor_id is not None and actor_id == deviation.reported_by_id,
        disposition_outcome_set=deviation.disposition_outcome is not None,
        capa_linked=deviation.capa_id is not None,
        capa_required=deviation.capa_required,
    )


def transition_deviation(
    db: Session,
    deviation_id: UUID,
    *,
    company_id: UUID,
    target: DeviationState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> Deviation:
    deviation = get_deviation(db, deviation_id, company_id=company_id)
    source = deviation.state
    if deviation.is_active is False:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "deviation.locked",
                "message": "This deviation is archived. Unarchive it before "
                "moving it through the workflow.",
            },
        )

    context = _build_context(deviation, actor_id=actor_id)
    try:
        transition = validate_deviation_transition(
            source, target, context, held_permissions
        )
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message, **exc.details},
        ) from exc

    reason = (reason or "").strip() or None
    if transition.requires_reason and reason is None:
        message = f"A reason is required to move this deviation to {label(target)}."
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": message,
                "fields": {"reason": message},
            },
        )

    deviation.state = target
    if target is DeviationState.cancelled:
        deviation.cancelled_reason = reason
    if target is DeviationState.completed:
        deviation.closed_at = datetime.now(UTC)
        deviation.date_completed = company_today(db, deviation.company_id)
    db.flush()

    signature_id = None
    if transition.required_signature is not None:
        if not pin:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.pin_required",
                    "message": "Enter your signature PIN to sign.",
                    "fields": {"pin": "PIN is required."},
                },
            )
        if not signature_image_base64:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.image_required",
                    "message": "This action requires a drawn or typed signature.",
                },
            )
        signature = esignature.sign(
            db,
            company_id=company_id,
            entity_type=ENTITY_TYPE,
            entity_id=deviation.id,
            meaning=transition.required_signature,
            signer_id=actor_id,
            pin=pin,
            reason=reason,
            ip_address=ip_address,
            user_agent=user_agent,
            signature_image_base64=signature_image_base64,
        )
        signature_id = signature.id

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=deviation.id,
        action=(
            DeviationTrackerLifecycleAction.closure
            if target is DeviationState.completed
            else DeviationTrackerLifecycleAction.cancel
            if target is DeviationState.cancelled
            else DeviationTrackerLifecycleAction.transition
        ),
        from_state=source.value,
        to_state=target.value,
        reason=reason,
        signature_id=signature_id,
        actor_id=actor_id,
    )
    chatter_log.log_transition(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=deviation.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return deviation
