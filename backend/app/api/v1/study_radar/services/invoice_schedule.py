"""Billing stages, and the containers they become on a study (spec 5.4).

A template says "40% at Protocol Issued". Generating a study's schedule turns
each applicable template into a container carrying a persisted
``amount_to_invoice``; reaching the named status flips ``needs_invoicing``, and
that flag is the finance work queue.

A study whose sale order is flagged ``study_sale`` and carries its own
Invoice Schedule lines uses those percentages instead of the company-wide
templates — see ``_stages_from_order_lines`` and ``sales_bridge.py``. Either
way each stage still resolves to a real ``InvoiceScheduleTemplate`` row, for
the one fact only Config carries: which status makes it due.

A change order is billed on its own terms — one container, for 100% of its
value, due as soon as it is generated rather than gated on a future status.
See ``_stage_for_change_order``.

The rule that decides the flag is the point of this module:

    needs_invoicing  ⇔  the study has reached the container's status
                        AND the container has not been invoiced

Deterministic, from two facts. The legacy version tried to work it out by
matching ``price_subtotal`` against invoice lines and parsing invoice label text
with BeautifulSoup — so renaming a stage, or two stages billing the same amount,
silently mis-billed the study.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from core.db import safe_commit, safe_flush

from ..models import (
    ChangeOrderStatus,
    InvoiceScheduleTemplate,
    InvoiceScheduleTemplateStudyType,
    Study,
    StudyChangeOrder,
    StudyInvoiceSchedule,
    StudyStatus,
)
from . import chatter_log, sales_bridge
from ._scope import get_or_404, scoped

ENTITY = "sr_study_invoice_schedule"

TWO_PLACES = Decimal("0.01")
HUNDRED = Decimal("100")

#: A container's amount and percentage are set at generation and by nothing
#: else; letting them be patched would let a container drift from the invoice
#: raised against it.
CONTAINER_WRITABLE = frozenset({"name", "estimated_date", "sequence", "notes"})


# ── Templates (configuration) ─────────────────────────────────────────────────


def list_templates(
    db: Session,
    *,
    company_id: UUID,
    study_type_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[InvoiceScheduleTemplate]:
    query = scoped(db, InvoiceScheduleTemplate, company_id).options(
        selectinload(InvoiceScheduleTemplate.study_types)
    )
    if not include_inactive:
        query = query.filter(InvoiceScheduleTemplate.is_active.is_(True))
    templates = query.order_by(InvoiceScheduleTemplate.sequence).all()

    if study_type_id is not None:
        templates = [t for t in templates if _applies_to(t, study_type_id)]
    return templates


def _applies_to(template: InvoiceScheduleTemplate, study_type_id: UUID | None) -> bool:
    """Whether a template bills a given study type.

    No linked types means "every type". Requiring each type to be enumerated
    would make adding a study type silently stop billing it -- a failure nobody
    notices until an invoice is missing.
    """
    if not template.study_types:
        return True
    if study_type_id is None:
        return False
    return any(link.study_type_id == study_type_id for link in template.study_types)


def get_template(
    db: Session, template_id: UUID, *, company_id: UUID
) -> InvoiceScheduleTemplate:
    return get_or_404(
        db,
        InvoiceScheduleTemplate,
        template_id,
        company_id,
        label="Invoice schedule template",
    )


def create_template(
    db: Session, data, *, company_id: UUID, actor_id: UUID | None
) -> InvoiceScheduleTemplate:
    payload = data.model_dump(exclude_unset=True)
    study_type_ids = payload.pop("study_type_ids", []) or []

    template = InvoiceScheduleTemplate(company_id=company_id, **payload)
    for study_type_id in study_type_ids:
        template.study_types.append(
            InvoiceScheduleTemplateStudyType(
                company_id=company_id, study_type_id=study_type_id
            )
        )
    db.add(template)
    safe_flush(db)

    # Templates are configuration, not the history of any one study, so there
    # is no thread for them to belong to. The configuration screen that owns
    # them shows what they are; changing one does not change a study until a
    # schedule is generated from it, and that generation is what gets recorded.
    safe_commit(db)
    db.refresh(template)
    return template


def update_template(
    db: Session, template_id: UUID, data, *, company_id: UUID, actor_id: UUID | None
) -> InvoiceScheduleTemplate:
    template = get_template(db, template_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    study_type_ids = payload.pop("study_type_ids", None)

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(template, field)
        if old != new:
            changes[field] = (old, new)
            setattr(template, field, new)

    if study_type_ids is not None:
        template.study_types.clear()
        db.flush()
        for study_type_id in study_type_ids:
            template.study_types.append(
                InvoiceScheduleTemplateStudyType(
                    company_id=company_id, study_type_id=study_type_id
                )
            )

    safe_commit(db)
    db.refresh(template)
    return template


def delete_template(
    db: Session, template_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Delete a template, or refuse if studies were billed from it.

    The FK is ``RESTRICT`` on purpose. A container has to keep saying which
    stage it billed, years after somebody tidied the configuration.
    """
    template = get_template(db, template_id, company_id=company_id)
    in_use = (
        scoped(db, StudyInvoiceSchedule, company_id)
        .filter(StudyInvoiceSchedule.template_id == template.id)
        .count()
    )
    if in_use:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "invoice_template.in_use",
                "message": (
                    f"{in_use} study container(s) were billed from this stage. "
                    "Deactivate it instead, so their history still reads."
                ),
                "in_use": in_use,
            },
        )

    db.delete(template)
    safe_commit(db)


def ladder_check(db: Session, *, company_id: UUID, study_type_id: UUID | None = None):
    """Whether the active stages add up to 100% (spec 9.10).

    Surfaced from the template endpoints rather than only from the data-quality
    screen: the person editing a percentage is the person who needs to know the
    schedule no longer bills the whole study.
    """
    templates = list_templates(db, company_id=company_id, study_type_id=study_type_id)
    total = sum((Decimal(t.percentage or 0) for t in templates), Decimal("0"))
    balanced = total == HUNDRED
    if balanced:
        message = "The billing stages add up to 100%."
    elif total < HUNDRED:
        message = (
            f"The billing stages add up to {total}%. "
            f"{HUNDRED - total}% of every study would never be invoiced."
        )
    else:
        message = (
            f"The billing stages add up to {total}%, which would over-bill every "
            "study by the difference."
        )
    return {
        "total_percentage": float(total),
        "is_balanced": balanced,
        "message": message,
    }


# ── Per-study containers ──────────────────────────────────────────────────────


def list_containers(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID | None = None,
    needs_invoicing: bool | None = None,
    uninvoiced_only: bool = False,
) -> list[StudyInvoiceSchedule]:
    query = scoped(db, StudyInvoiceSchedule, company_id)
    if study_id is not None:
        query = query.filter(StudyInvoiceSchedule.study_id == study_id)
    if needs_invoicing is not None:
        query = query.filter(StudyInvoiceSchedule.needs_invoicing.is_(needs_invoicing))
    if uninvoiced_only:
        query = query.filter(StudyInvoiceSchedule.invoice_id.is_(None))
    return query.order_by(
        StudyInvoiceSchedule.study_id, StudyInvoiceSchedule.sequence
    ).all()


def get_container(
    db: Session, container_id: UUID, *, company_id: UUID
) -> StudyInvoiceSchedule:
    return get_or_404(
        db,
        StudyInvoiceSchedule,
        container_id,
        company_id,
        label="Invoice schedule container",
    )


def _amount_for(base: Decimal, percentage: Decimal) -> Decimal:
    return (base * percentage / HUNDRED).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class _Stage:
    """A billing stage, whichever of the sources it came from.

    ``template_id`` is what the partial unique index
    ``uq_sr_invoice_schedule_generated`` keys idempotency on for a
    config-derived stage, and what ``recompute_queue`` has nothing to do with
    — a container's ``status_to_invoice_at_id`` is copied onto it directly,
    not looked up through the template at read time. A change order's single
    stage (see ``_stage_for_change_order``) carries no template at all: it is
    not drawn from Invoice Schedule Config, so there is nothing to key it to.
    """

    template_id: UUID | None
    name: str
    percentage: Decimal
    status_to_invoice_at_id: UUID | None
    sequence: int


def _stages_from_templates(
    templates: list[InvoiceScheduleTemplate],
) -> list[_Stage]:
    return [
        _Stage(
            template_id=t.id,
            name=t.name,
            percentage=Decimal(t.percentage or 0),
            status_to_invoice_at_id=t.status_to_invoice_at_id,
            sequence=t.sequence,
        )
        for t in templates
    ]


def _stages_from_order_lines(
    db: Session,
    order_lines: list[sales_bridge.OrderInvoiceScheduleLine],
    *,
    company_id: UUID,
) -> tuple[list[_Stage], list[str]]:
    """Resolve each order line's ``stage_id`` against Invoice Schedule Config.

    The order carries the percentage a sponsor actually agreed to; what it
    does not carry is the one fact ``recompute_queue`` needs — which status
    makes the stage due — so each line is matched back to the Config row it
    was chosen from for that alone. A line whose stage has since been removed
    from configuration is skipped rather than generated as an untriggerable
    container: there would be nothing left to say when it is due. Skipped
    names are returned so the caller can say so, not swallow it.
    """
    stages: list[_Stage] = []
    skipped: list[str] = []
    for line in order_lines:
        template = (
            db.query(InvoiceScheduleTemplate)
            .filter(
                InvoiceScheduleTemplate.id == line.stage_id,
                InvoiceScheduleTemplate.company_id == company_id,
            )
            .first()
        )
        if template is None:
            skipped.append(line.stage_name)
            continue
        stages.append(
            _Stage(
                template_id=template.id,
                name=line.stage_name,
                percentage=line.percentage,
                status_to_invoice_at_id=template.status_to_invoice_at_id,
                sequence=line.sequence,
            )
        )
    return stages, skipped


def _stage_for_change_order(change_order: StudyChangeOrder, study: Study) -> _Stage:
    """A change order bills in one container, for its full value.

    Not a slice of the study's own multi-stage ladder: a change order is a
    discrete addition to scope, agreed and priced in one act, not something a
    sponsor expects spread across the rest of the study's lifecycle the way
    the base value is.

    Due immediately rather than gated on some future status: the study has,
    by definition, already reached its own current status, so pointing the
    trigger at it is what makes ``recompute_queue`` mark the container due as
    soon as it exists. A study with no status yet (nothing has started) falls
    back to billing on demand — the same fallback an ungated Config stage
    already gets.
    """
    return _Stage(
        template_id=None,
        name=change_order.name,
        percentage=HUNDRED,
        status_to_invoice_at_id=study.status_id,
        sequence=10,
    )


def generate_for_study(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    change_order_id: UUID | None = None,
) -> list[StudyInvoiceSchedule]:
    """Instantiate the billing stages for a study, or for one change order.

    Idempotent in the same way milestone generation is: a stage the study
    already has a container for is left alone, so re-running after a new stage
    is configured tops the schedule up rather than duplicating it. The partial
    unique index backs that up at the database.

    The base value's stages come from the study's own sale order when it is
    flagged ``study_sale`` and has any — see ``sales_bridge.py`` — and from
    the company-wide Invoice Schedule Config otherwise. A change order is
    different again: it bills in one container, for 100% of its value — see
    ``_stage_for_change_order``.
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    financials = study.financials
    design = study.design

    if change_order_id is not None:
        change_order = get_or_404(
            db, StudyChangeOrder, change_order_id, company_id, label="Change order"
        )
        if change_order.status is not ChangeOrderStatus.approved:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "invoice_schedule.change_order_not_approved",
                    "message": (
                        "Only an approved change order can be billed. A draft is "
                        "a proposal."
                    ),
                },
            )
        base = Decimal(change_order.total_value or 0)
    else:
        change_order = None
        base = Decimal(financials.base_study_value or 0) if financials else Decimal("0")

    if base <= 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invoice_schedule.no_value",
                "message": (
                    "There is no value to bill against yet. Set the study's base "
                    "value, or resync it from the quotation."
                ),
            },
        )

    skipped_stage_names: list[str] = []
    sourced_from_order = False
    if change_order_id is not None:
        stages = [_stage_for_change_order(change_order, study)]
    else:
        order_lines = sales_bridge.read_invoice_schedule_lines(
            db, study.sale_order_id, company_id=company_id
        )
        sourced_from_order = bool(order_lines)
        if order_lines:
            stages, skipped_stage_names = _stages_from_order_lines(
                db, order_lines, company_id=company_id
            )
            if not stages:
                raise HTTPException(
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "invoice_schedule.order_stages_missing",
                        "message": (
                            "The linked sale order's invoice schedule stages no "
                            "longer match any configured Invoice Schedule Config "
                            "row, so there is nothing to generate."
                        ),
                    },
                )
        else:
            templates = list_templates(
                db,
                company_id=company_id,
                study_type_id=design.type_id if design else None,
            )
            if not templates:
                raise HTTPException(
                    status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "code": "invoice_schedule.no_templates",
                        "message": (
                            "No billing stages are configured for this study "
                            "type, so there is nothing to generate."
                        ),
                    },
                )
            stages = _stages_from_templates(templates)

    existing = {
        (row.template_id, row.change_order_id)
        for row in list_containers(db, company_id=company_id, study_id=study_id)
    }

    created: list[StudyInvoiceSchedule] = []
    for stage in stages:
        if (stage.template_id, change_order_id) in existing:
            continue
        container = StudyInvoiceSchedule(
            company_id=company_id,
            study_id=study_id,
            template_id=stage.template_id,
            change_order_id=change_order_id,
            name=stage.name,
            percentage=stage.percentage,
            amount_to_invoice=_amount_for(base, stage.percentage),
            status_to_invoice_at_id=stage.status_to_invoice_at_id,
            sequence=stage.sequence,
        )
        db.add(container)
        created.append(container)

    if not created and not skipped_stage_names:
        return list_containers(db, company_id=company_id, study_id=study_id)

    if created:
        safe_flush(db)
        source_note = (
            "Sourced from the linked sale order's invoice schedule.\n"
            if sourced_from_order
            else ""
        )
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study_id,
            actor_id=actor_id,
            body=(
                f"{len(created)} invoice schedule container(s) generated.\n"
                + source_note
                + "\n".join(
                    f"· {c.name} — {c.percentage}% ({c.amount_to_invoice})"
                    for c in created
                )
            ),
        )
    if skipped_stage_names:
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study_id,
            actor_id=actor_id,
            body=(
                "Skipped stage(s) from the sale order's invoice schedule "
                "whose configuration no longer exists: "
                + ", ".join(skipped_stage_names)
            ),
        )

    recompute_queue(db, study, company_id=company_id, actor_id=actor_id)
    safe_commit(db)
    return list_containers(db, company_id=company_id, study_id=study_id)


def recompute_queue(
    db: Session,
    study: Study,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[StudyInvoiceSchedule]:
    """Recompute ``needs_invoicing`` for one study's containers.

    The whole rule, in one place: a container is waiting to be invoiced when the
    study has reached its status and no invoice exists for it yet. Called
    whenever a study's status moves, so the finance queue follows the work
    rather than being maintained by hand.

    Caller commits.
    """
    containers = list_containers(db, company_id=company_id, study_id=study.id)
    if not containers:
        return []

    current_sequence = None
    if study.status_id is not None:
        current = (
            db.query(StudyStatus.sequence)
            .filter(
                StudyStatus.id == study.status_id,
                StudyStatus.company_id == company_id,
            )
            .scalar()
        )
        current_sequence = current

    target_sequences = _status_sequences(db, containers, company_id=company_id)

    moved: list[tuple[StudyInvoiceSchedule, bool]] = []
    for container in containers:
        if container.invoice_id is not None:
            due = False
        elif container.status_to_invoice_at_id is None:
            # A stage with no status attached bills on demand rather than on
            # progress. Left to the finance user, not silently queued.
            due = False
        elif current_sequence is None:
            due = False
        else:
            target = target_sequences.get(container.status_to_invoice_at_id)
            due = target is not None and current_sequence >= target

        if container.needs_invoicing != due:
            moved.append((container, due))
            container.needs_invoicing = due

    if moved:
        # `needs_invoicing` is derived from the study's status, so this fires
        # whenever the study moves. One note per recompute, not one per row.
        chatter_log.log(
            db,
            company_id=company_id,
            res_id=study.id,
            actor_id=actor_id,
            body=(
                "Invoice queue recomputed.\n"
                + "\n".join(
                    f"· {c.name}: {'now due' if due else 'no longer due'}"
                    for c, due in moved
                )
            ),
        )

    db.flush()
    return containers


def _status_sequences(
    db: Session, containers: list[StudyInvoiceSchedule], *, company_id: UUID
) -> dict[UUID, int]:
    wanted = {
        c.status_to_invoice_at_id for c in containers if c.status_to_invoice_at_id
    }
    if not wanted:
        return {}
    rows = (
        db.query(StudyStatus.id, StudyStatus.sequence)
        .filter(StudyStatus.id.in_(wanted), StudyStatus.company_id == company_id)
        .all()
    )
    return {row[0]: row[1] for row in rows}


def update_container(
    db: Session,
    container_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudyInvoiceSchedule:
    container = get_container(db, container_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    expected_version = payload.pop("expected_version", None)
    reason = payload.pop("reason", None)

    if expected_version is not None and container.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "invoice_schedule.version_conflict",
                "message": (
                    "This container was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": container.version,
            },
        )

    rejected = set(payload) - CONTAINER_WRITABLE
    if rejected:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invoice_schedule.field_not_writable",
                "message": (
                    "These fields cannot be set directly: "
                    + ", ".join(sorted(rejected))
                    + ". The amount is fixed at generation so it keeps matching "
                    "the invoice; the queue flag is derived from the study's "
                    "status."
                ),
                "fields": sorted(rejected),
            },
        )

    changes: dict[str, tuple] = {}
    for field, new in payload.items():
        old = getattr(container, field)
        if old != new:
            changes[field] = (old, new)
            setattr(container, field, new)

    if changes:
        container.version += 1

    chatter_log.log_changes(
        db,
        company_id=company_id,
        res_id=container.study_id,
        changes=changes,
        actor_id=actor_id,
        what=f"Invoice schedule “{container.name}”",
        reason=reason,
    )
    safe_commit(db)
    db.refresh(container)
    return container


def delete_container(
    db: Session,
    container_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> None:
    """Remove a container that has not been billed."""
    container = get_container(db, container_id, company_id=company_id)
    if container.invoice_id is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "invoice_schedule.already_invoiced",
                "message": (
                    "This container has been invoiced. Credit the invoice in "
                    "accounting rather than deleting the record of it."
                ),
            },
        )

    chatter_log.log_deletion(
        db,
        company_id=company_id,
        res_id=container.study_id,
        actor_id=actor_id,
        what=f"Invoice schedule “{container.name}” ({container.amount_to_invoice})",
        reason=reason,
    )
    db.delete(container)
    safe_commit(db)
