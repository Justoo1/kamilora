"""The study aggregate: create, read, list and update.

Spec 9.4 splits the legacy ~110-column ``study`` into five tables; this module
is what makes them behave as one record for API callers. Three rules it
enforces on every write:

* **``state`` is never written here.** Only ``services/transitions.py`` moves a
  study through its lifecycle, validated against the transition table. A field
  update that tries to set ``state`` is refused.
* **Optimistic locking** (spec 9.7). Several roles edit one study at once; a
  stale ``version`` is a 409 rather than a silent overwrite.
* **Every change is audited before the commit**, and a regulated field without
  a reason is refused (spec 9.1).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush
from core.delete_guard import assert_not_referenced, is_referenced

from ..domain.state_machine import StudyState
from ..domain.status_derivation import MilestoneFact, derive_current_status
from ..models import (
    Study,
    StudyContributor,
    StudyDesign,
    StudyFinancials,
    StudyIntegration,
    StudyInvoiceSchedule,
    StudySchedule,
    StudyStatus,
)
from ..schemas import FacilityReservationSummary
from . import chatter_log, esignature, numbering, sales_bridge
from ._scope import get_or_404, scoped

ENTITY = "sr_study"

#: The 1:1 satellites, by table name, as they should read in the study's thread.
#: Spec 9.4 split the legacy 110-column study across these; a reader of the
#: history should see one study, not five tables.
SATELLITE_LABELS = {
    "sr_study_design": "Design",
    "sr_study_schedule": "Schedule",
    "sr_study_financials": "Financials",
}

#: Fields a PATCH may set on the study row itself. ``state`` is absent on
#: purpose — see the module docstring — and so are ``version``, ``study_number``
#: and the derived ``status_id``, each of which has its own guarded path.
STUDY_WRITABLE: frozenset[str] = frozenset(
    {
        "title",
        "sale_order_id",
        "sponsor_id",
        "client_id",
        "salesperson_id",
        "study_director_id",
        "external_study_director",
        "study_coordinator_id",
        "lead_technician_id",
        "agency_id",
        "wip_status_id",
        "is_glp",
        "is_active",
    }
)


def _base_query(db: Session, company_id: UUID):
    return scoped(db, Study, company_id).options(
        selectinload(Study.design),
        selectinload(Study.schedule),
        selectinload(Study.financials),
        selectinload(Study.integration),
        selectinload(Study.contributors),
    )


def get_study(db: Session, study_id: UUID, *, company_id: UUID) -> Study:
    study = _base_query(db, company_id).filter(Study.id == study_id).first()
    if study is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Study not found"},
        )
    return study


#: Sortable columns for `list_studies`, keyed by the frontend's field name. A
#: `sort` value of `"-title"` means descending; an unrecognized key falls
#: back to the default (`created_at`), matching `chem_inventory`'s own
#: convention (`chem_inventory/services.py::CHEMICAL_SORT_COLUMNS`). Plain
#: columns only — status/sponsor/director/coordinator are FK ids, not names,
#: so sorting by them would need an explicit join; skipped for now.
STUDY_SORT_COLUMNS = {
    "study_number": Study.study_number,
    "title": Study.title,
    "state": Study.state,
    "is_glp": Study.is_glp,
    "created_at": Study.created_at,
}


def list_studies(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: StudyState | None = None,
    status_id: UUID | None = None,
    study_director_id: UUID | None = None,
    study_coordinator_id: UUID | None = None,
    sponsor_id: UUID | None = None,
    is_glp: bool | None = None,
    include_archived: bool = False,
    include_inactive: bool = False,
    sort: str | None = None,
) -> list[Study]:
    """Filtered study list.

    Archived studies are excluded by default. The legacy list showed everything
    and left users to filter, which is why the Master Study Schedule needed a
    separate "archived only" report — most of the time nobody wants the
    finished ones.
    """
    query = _base_query(db, company_id)

    if not include_inactive:
        query = query.filter(Study.is_active.is_(True))
    if not include_archived and state is None:
        query = query.filter(Study.state != StudyState.completed)
    if state is not None:
        query = query.filter(Study.state == state)
    if status_id is not None:
        query = query.filter(Study.status_id == status_id)
    if study_director_id is not None:
        query = query.filter(Study.study_director_id == study_director_id)
    if study_coordinator_id is not None:
        query = query.filter(Study.study_coordinator_id == study_coordinator_id)
    if sponsor_id is not None:
        query = query.filter(Study.sponsor_id == sponsor_id)
    if is_glp is not None:
        query = query.filter(Study.is_glp.is_(is_glp))
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(Study.title.ilike(needle), Study.study_number.ilike(needle))
        )

    if sort:
        key = sort.lstrip("-")
        column = STUDY_SORT_COLUMNS.get(key, Study.created_at)
        direction = column.desc() if sort.startswith("-") else column.asc()
        # `Study.id` is the deterministic tie-breaker: without one, two rows
        # sharing a sort value can swap positions across a page boundary,
        # duplicating or hiding a row.
        query = query.order_by(direction.nulls_last(), Study.id)
    else:
        query = query.order_by(Study.created_at.desc())

    return query.all()


def apply_sale_order(
    db: Session,
    study: Study,
    sale_order_id: UUID,
    *,
    company_id: UUID,
    explicit_client_id: UUID | None = None,
) -> dict[str, tuple]:
    """Take the client and the agreed value from a confirmed sale order.

    A study originates from an order, and both of those come from it rather than
    being typed in twice. The legacy model made the client a computed stored
    field for exactly this reason: a study and its order could otherwise name
    different customers, and nothing would notice.

    The derivation is a **default, not a lock**. An explicit client supplied in
    the same request wins, and every derived field stays editable afterwards
    through the ordinary PATCH. Work is placed through an agent or a parent
    company often enough that refusing the edit would mean the system could not
    describe an arrangement the business routinely has -- and a rule with no
    override is one people work around by not attaching the order at all, which
    loses the link entirely.

    Returns the changes for the audit trail; the caller commits.
    """
    facts = sales_bridge.read_confirmed_order(db, sale_order_id, company_id=company_id)
    # An explicit client wins over the order's. Both are recorded as a change,
    # so a divergence is visible in the trail rather than silent.
    client_id = explicit_client_id or facts.partner_id

    changes: dict[str, tuple] = {}

    if study.sale_order_id != facts.order_id:
        changes["sale_order_id"] = (study.sale_order_id, facts.order_id)
        study.sale_order_id = facts.order_id
    if study.client_id != client_id:
        changes["client_id"] = (study.client_id, client_id)
        study.client_id = client_id
    # The sponsor is usually the client and is separately editable afterwards --
    # the two differ when work is placed through an agent. Defaulted, not forced.
    if study.sponsor_id is None:
        changes["sponsor_id"] = (None, client_id)
        study.sponsor_id = client_id

    # The agreed value, likewise: taken from the order, and still settable by
    # hand afterwards through `financials.base_study_value` or a resync.
    financials = study.financials
    if financials is not None:
        old_base = Decimal(financials.base_study_value or 0)
        if old_base != facts.amount_total:
            old_total = Decimal(financials.study_value or 0)
            financials.base_study_value = facts.amount_total
            financials.study_value = facts.amount_total + Decimal(
                financials.change_order_value or 0
            )
            changes["base_study_value"] = (old_base, facts.amount_total)
            changes["study_value"] = (old_total, financials.study_value)
        if financials.currency != facts.currency:
            financials.currency = facts.currency

    return changes


def create_study(
    db: Session,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> Study:
    """Create a study and its four satellite rows in one transaction.

    The satellites are created eagerly rather than lazily: every read path
    assumes they exist, and a study whose design row appeared only on first edit
    would make ``study.design.species_id`` an intermittent ``AttributeError``.
    """
    payload = data.model_dump(exclude_unset=True)
    design_data = payload.pop("design", None) or {}
    schedule_data = payload.pop("schedule", None) or {}
    financials_data = payload.pop("financials", None) or {}

    sale_order_id = payload.pop("sale_order_id", None)
    explicit_client_id = payload.pop("client_id", None)

    study = Study(company_id=company_id, **payload)
    study.design = StudyDesign(company_id=company_id, **design_data)
    study.schedule = StudySchedule(company_id=company_id, **schedule_data)
    study.financials = StudyFinancials(company_id=company_id, **financials_data)
    study.integration = StudyIntegration(company_id=company_id)

    if sale_order_id is not None:
        # The client and the agreed value come from the order, so they are
        # derived before the row is written rather than patched in afterwards.
        apply_sale_order(
            db,
            study,
            sale_order_id,
            company_id=company_id,
            explicit_client_id=explicit_client_id,
        )
    elif explicit_client_id is not None:
        study.client_id = explicit_client_id

    db.add(study)
    safe_flush(db)

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        what=f"Study “{study.title}”",
    )
    safe_commit(db)
    db.refresh(study)
    return study


def _assert_version(study: Study, expected: int | None) -> None:
    """Refuse a write built on a version the caller has not seen (spec 9.7).

    ``expected is None`` means the caller opted out, which the bulk paths need;
    interactive edits always send it.
    """
    if expected is None:
        return
    if study.version != expected:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.version_conflict",
                "message": (
                    "This study was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected,
                "current_version": study.version,
            },
        )


def _apply(target: Any, payload: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Set fields, returning ``{field: (old, new)}`` for the audit trail.

    Values are read before assignment because SQLAlchemy has no "previous\nvalue" once the attribute is set, and the audit log needs both sides.
    """
    changes: dict[str, tuple[Any, Any]] = {}
    for field, new in payload.items():
        old = getattr(target, field)
        if old != new:
            changes[field] = (old, new)
            setattr(target, field, new)
    return changes


def _recompute_study_value(study: Study, changes: dict[str, tuple[Any, Any]]) -> None:
    """Keep the total in step with its parts, and record the move."""
    financials = study.financials
    if financials is None:
        return
    old_total = financials.study_value
    new_total = (financials.base_study_value or Decimal(0)) + (
        financials.change_order_value or Decimal(0)
    )
    if old_total == new_total:
        return
    financials.study_value = new_total
    changes["study_value"] = (old_total, new_total)


def update_study(
    db: Session,
    study_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str | None = None,
    expected_version: int | None = None,
) -> Study:
    """Patch the aggregate. Only fields the caller actually sent are touched."""
    study = get_study(db, study_id, company_id=company_id)
    _assert_version(study, expected_version)

    payload = data.model_dump(exclude_unset=True)
    design_data = payload.pop("design", None)
    schedule_data = payload.pop("schedule", None)
    financials_data = payload.pop("financials", None)
    # Request metadata, not columns: they travel in the body for convenience but
    # describe the request rather than the record.
    payload.pop("reason", None)
    payload.pop("expected_version", None)

    # Changing the order re-derives the client and the agreed value, the same
    # way attaching one does. Popped before the writable check so the derived
    # fields are not also set by hand in the same request.
    #
    # Membership, not truthiness: the payload is built with
    # `exclude_unset=True`, so "not sent" and "sent as null" are different
    # requests and only the second one detaches.
    derived: dict[str, tuple] = {}
    if "sale_order_id" in payload:
        sale_order_id = payload.pop("sale_order_id")
        if sale_order_id is None:
            # Detaching. The wrong order gets attached -- two studies quoted
            # together, a renumbered quotation -- and a link that can only ever
            # be replaced, never removed, leaves the mistake on the record.
            #
            # The client and the agreed value stay behind: they are the facts as
            # last agreed, and finance may already have invoiced against them.
            # Clearing them as a side effect of unlinking would destroy numbers
            # nobody asked to touch. Both remain editable in their own right.
            if study.sale_order_id is not None:
                derived["sale_order_id"] = (study.sale_order_id, None)
                study.sale_order_id = None
        elif sale_order_id != study.sale_order_id:
            derived = apply_sale_order(
                db,
                study,
                sale_order_id,
                company_id=company_id,
                explicit_client_id=payload.get("client_id"),
            )
            # Derived, so not applied again below.
            payload.pop("client_id", None)

    rejected = set(payload) - STUDY_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "study.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". State changes go through /studies/{id}/state."
                ),
                "fields": sorted(rejected),
            },
        )

    changes = _apply(study, payload)
    # The order-derived moves are audited alongside the hand-made ones. Both
    # touched the study; a reader should not have to know which came from where.
    changes.update(
        {
            k: v
            for k, v in derived.items()
            if k not in ("base_study_value", "study_value")
        }
    )
    chatter_log.assert_reason_for(ENTITY, changes, reason)

    satellite_changes: dict[str, dict[str, tuple[Any, Any]]] = {}
    for name, values in (
        ("sr_study_design", design_data),
        ("sr_study_schedule", schedule_data),
        ("sr_study_financials", financials_data),
    ):
        if not values:
            continue
        attr = name.removeprefix("sr_study_")
        satellite_changes[name] = _apply(getattr(study, attr), values)

    money_moved = {
        k: v for k, v in derived.items() if k in ("base_study_value", "study_value")
    }
    if money_moved:
        satellite_changes.setdefault("sr_study_financials", {}).update(money_moved)

    if satellite_changes.get("sr_study_financials"):
        # `study_value = base + change orders` is a database CHECK, so a caller
        # editing the base value without this would get an opaque 409 instead of
        # the total they expected. Keeping the derivation here rather than in a
        # trigger means the audit trail records the change like any other.
        _recompute_study_value(study, satellite_changes["sr_study_financials"])

    if changes or any(satellite_changes.values()):
        # Bump once per request, not once per field: the version identifies the
        # revision a caller saw, and a PATCH is one revision however many
        # columns it touched.
        study.version += 1

    # The study's own columns need nothing here: `Study.__chatter_track__` names
    # them, so the tracking listener posts them on flush. The satellites are a
    # different matter -- they are separate tables with no thread of their own,
    # and their changes would simply vanish -- so they are written to the
    # study's thread explicitly.
    if reason and changes:
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=f"Reason for the change above: {reason}",
        )
    for entity_type, field_changes in satellite_changes.items():
        chatter_log.log_changes(
            db,
            company_id=company_id,
            res_id=study.id,
            changes=field_changes,
            actor_id=actor_id,
            what=SATELLITE_LABELS[entity_type],
            reason=reason,
            obj=getattr(study, entity_type.removeprefix("sr_study_")),
        )

    safe_commit(db)
    db.refresh(study)
    return study


def add_contributor(
    db: Session,
    study_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyContributor:
    """A role-typed person on a study, beyond the four named on ``sr_study``
    (Sponsor, Study Director, Study Coordinator, Lead Technician). ``user_id``
    and ``contributor_type_id`` rely on the database's own FK constraint the
    same way every other reference-value field on ``Study`` does -- see
    ``STUDY_WRITABLE`` above, none of which are validated server-side beyond
    that either."""
    from api.v1.users.models import User

    study = get_study(db, study_id, company_id=company_id)
    contributor = StudyContributor(
        company_id=company_id,
        study_id=study.id,
        user_id=data.user_id,
        contribution=data.contribution,
        contributor_type_id=data.contributor_type_id,
        show_on_mss=data.show_on_mss,
    )
    db.add(contributor)
    safe_flush(db)

    user_email = db.query(User.email).filter(User.id == data.user_id).scalar()
    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        what=f"Contributor added: {user_email or data.user_id}"
        + (f" ({data.contribution})" if data.contribution else ""),
    )
    safe_commit(db)
    db.refresh(contributor)
    return contributor


def remove_contributor(
    db: Session,
    study_id: UUID,
    contributor_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> None:
    study = get_study(db, study_id, company_id=company_id)
    contributor = (
        scoped(db, StudyContributor, company_id)
        .filter(
            StudyContributor.id == contributor_id,
            StudyContributor.study_id == study.id,
        )
        .first()
    )
    if contributor is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Contributor not found"},
        )
    db.delete(contributor)
    # Fixed reason, no prompt -- removing a contributor row is a state flip
    # with nothing to capture, the same reasoning study-radar's other panels
    # (AdvancesSection, AttachmentsPanel, ChangeOrdersPanel, MilestonesPanel,
    # PpsPanel) already apply (CLAUDE.md).
    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        what="Contributor removed.",
        reason="No reason provided.",
    )
    safe_commit(db)


def assign_study_number(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str | None = None,
) -> Study:
    """Generate this study's number, if it does not have one (spec 5.2)."""
    study = get_study(db, study_id, company_id=company_id)
    numbering.generate_study_number(
        db, study, company_id=company_id, actor_id=actor_id, reason=reason
    )
    safe_commit(db)
    db.refresh(study)
    return study


def recompute_status(
    db: Session,
    study: Study,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> StudyStatus | None:
    """Re-derive ``status_id`` from this study's milestones (spec 5.1).

    Milestones arrive in Phase 2. Until the model exists this is a no-op that
    leaves the status alone, so the transition side effects can already call it.
    Wiring the single call site now is what stops Phase 2 having to hunt for
    every place a status should have been refreshed — which is how the legacy
    system ended up with ``tickle_data()``, a helper that touched every record
    to force a recompute.
    """
    try:
        from ..models import StudyMilestone  # noqa: PLC0415 — added in Phase 2
    except ImportError:
        return None

    rows = (
        db.query(
            StudyMilestone.id,
            StudyMilestone.status_id,
            StudyMilestone.sequence,
            StudyMilestone.date_actual_completion,
        )
        .filter(StudyMilestone.study_id == study.id)
        .all()
    )
    if not rows:
        return None

    derived = derive_current_status(
        [
            MilestoneFact(
                milestone_id=r.id,
                status_id=r.status_id,
                sequence=r.sequence,
                date_actual_completion=r.date_actual_completion,
            )
            for r in rows
        ]
    )
    if derived == study.status_id:
        return study.status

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
    return study.status


# sr_study's CASCADE children that are real, independent business records
# rather than the study's own composition. StudyDesign/StudySchedule/
# StudyFinancials/StudyIntegration are deliberately excluded: create_study()
# creates those four "satellite rows" eagerly, in the same transaction, as
# part of what one study record is (spec 9.4 splits one wide legacy table
# into five) -- they are not other records. Also reaches across into
# substance_tracker, whose SubstanceStudyLink is CASCADE on sr_study.id but
# is a real substance-booking link, not this study's composition.
_STUDY_CASCADE_DEPENDENTS = (
    "sr_study_contributor",
    "sr_animal_group",
    "sr_study_milestone",
    "sr_study_change_order",
    "sr_study_invoice_schedule",
    "sr_study_assumption",
    "sr_pps_line",
    "sr_study_attachment",
    "sr_notification_subscription",
    "sr_notification_delivery",
    "st_substance_study_link",
)


def _invoiced_study_ids(db: Session, study_ids: list[UUID]) -> set[UUID]:
    """Which of ``study_ids`` have at least one invoice schedule container
    linked to a real accounting invoice.

    ``invoice_id`` is ``SET NULL`` on delete (see ``StudyInvoiceSchedule``), so
    ``assert_not_referenced``'s generic FK scan can't see this — it only
    blocks on FKs pointing *at* the study, not on the study's own link out to
    accounting. Deleting a study with a live invoice would silently sever the
    one join the accounting ledger has back to it, so this is checked
    separately, the same way ``invoice_schedule.delete_container`` already
    refuses to delete an invoiced container on its own.
    """
    if not study_ids:
        return set()
    rows = (
        db.query(StudyInvoiceSchedule.study_id)
        .filter(
            StudyInvoiceSchedule.study_id.in_(study_ids),
            StudyInvoiceSchedule.invoice_id.isnot(None),
        )
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def delete_study(
    db: Session, study_id: UUID, *, company_id: UUID, actor_id: UUID | None, reason: str
) -> None:
    """Hard-delete a study.

    Kept for data entered in error. The thread outlives the study: Chatter's
    link is a ``(res_model, res_id)`` pair with no foreign key, precisely so a
    cascade cannot erase the history along with the record.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    # Stock issued to it would lose which study used it (the link is SET NULL).
    from api.v1.inventory.consumption import issued_on

    reference = issued_on(db, study_id=study.id)
    if reference is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.stock_issued",
                "message": (
                    f"Stock has been issued to this study ({reference}), so "
                    "deleting it would lose which study used that stock. "
                    "Cancel or archive the study instead."
                ),
            },
        )
    if study.id in _invoiced_study_ids(db, [study.id]):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.invoiced",
                "message": (
                    "This study has an accounting invoice linked to it, so it "
                    "can't be deleted. Cancel or archive the study instead, or "
                    "unlink/delete the related invoice first."
                ),
            },
        )
    assert_not_referenced(
        db,
        "sr_study",
        study.id,
        label="This study",
        include_cascade=_STUDY_CASCADE_DEPENDENTS,
    )
    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        what=f"Study “{study.study_number or study.title}”",
        reason=reason,
    )
    db.delete(study)
    safe_commit(db)


def bulk_delete_studies(
    db: Session,
    ids: list[UUID],
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> int:
    """Delete several studies in one transaction (e.g. from the Archived
    Studies list).

    All-or-nothing, matching ``delete_study``'s own rule: if any id is
    unknown, stock was issued to any of them, or any of them already has real
    business data hanging off it, nothing is deleted — a partial success would
    leave the caller guessing which half of their selection is gone, and
    silently losing a GLP record of what stock a study used (or cascading
    away its milestones, change orders, attachments, etc.) is exactly what
    the single-delete guard exists to prevent.
    """
    from api.v1.inventory.consumption import issued_on

    studies = (
        db.query(Study).filter(Study.company_id == company_id, Study.id.in_(ids)).all()
    )
    missing = set(ids) - {s.id for s in studies}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": f"{len(missing)} of the selected studies no longer exist",
            },
        )

    blocked = [(study, issued_on(db, study_id=study.id)) for study in studies]
    blocked = [(study, ref) for study, ref in blocked if ref is not None]
    if blocked:
        names = ", ".join(
            f"{study.study_number or study.title} ({ref})" for study, ref in blocked
        )
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.stock_issued",
                "message": (
                    "Stock has been issued to some of the selected studies, so "
                    f"deleting them would lose which study used it: {names}. "
                    "Cancel or archive them instead."
                ),
            },
        )

    invoiced_ids = _invoiced_study_ids(db, [s.id for s in studies])
    if invoiced_ids:
        names = ", ".join(
            s.study_number or s.title for s in studies if s.id in invoiced_ids
        )
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.invoiced",
                "message": (
                    "Some of the selected studies have an accounting invoice "
                    f"linked to them, so they can't be deleted: {names}. Cancel "
                    "or archive them instead, or unlink/delete the related "
                    "invoices first."
                ),
            },
        )

    in_use = [
        study
        for study in studies
        if is_referenced(
            db, "sr_study", study.id, include_cascade=_STUDY_CASCADE_DEPENDENTS
        )
    ]
    if in_use:
        names = ", ".join(s.study_number or s.title for s in in_use)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "study.in_use",
                "message": (
                    "Some of the selected studies already have records against "
                    f"them and can't be deleted: {names}. Archive them instead."
                ),
            },
        )

    for study in studies:
        chatter_log.log_deletion(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            what=f"Study “{study.study_number or study.title}”",
            reason=reason,
        )
        db.delete(study)
    safe_commit(db)
    return len(studies)


def _signed_study_content(db: Session, study_id: UUID) -> dict[str, Any]:
    """The study state a signature fixes in place (spec 9.1).

    Deliberately narrow. A signature must survive an unrelated edit — someone
    fixing a typo in the title should not invalidate the Study Director's
    acceptance — but must not survive a change to what was actually signed for.
    So this covers identity, the regulated fields, and the lifecycle position,
    and nothing else.
    """
    study = db.query(Study).filter(Study.id == study_id).first()
    if study is None:
        return {}
    return {
        "study_id": str(study.id),
        "study_number": study.study_number,
        "state": study.state.value,
        "is_glp": study.is_glp,
        "study_director_id": str(study.study_director_id)
        if study.study_director_id
        else None,
        "status_id": str(study.status_id) if study.status_id else None,
    }


esignature.register_content_builder(ENTITY, _signed_study_content)


def get_facility_reservations(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[FacilityReservationSummary]:
    """Rooms booked for this study, for the study detail page's read-only
    "Rooms" tab.

    Imports Facility's models directly (this repo's established cross-module
    convention -- see substance_tracker -> study_radar for the same shape
    used in the other direction). A deliberate, narrow exception to Study
    Radar never importing anything: this is a read-only reverse-visibility
    feature, not a general "either module may import the other" precedent.
    """
    from api.v1.facility.models import FacilityReservation, Room

    get_or_404(db, Study, study_id, company_id, label="Study")

    reservations = (
        db.query(FacilityReservation)
        .filter(
            FacilityReservation.company_id == company_id,
            FacilityReservation.study_reference_id == study_id,
            FacilityReservation.is_active.is_(True),
        )
        .order_by(FacilityReservation.checkin_date.desc())
        .all()
    )
    if not reservations:
        return []

    room_ids = {
        line.room_id for reservation in reservations for line in reservation.lines
    }
    room_names = dict(db.query(Room.id, Room.name).filter(Room.id.in_(room_ids)).all())
    return [
        FacilityReservationSummary(
            id=reservation.id,
            reservation_no=reservation.reservation_no,
            state=reservation.state.value,
            checkin_date=reservation.checkin_date,
            checkout_date=reservation.checkout_date,
            room_names=[
                room_names[line.room_id]
                for line in reservation.lines
                if line.room_id in room_names
            ],
        )
        for reservation in reservations
    ]
