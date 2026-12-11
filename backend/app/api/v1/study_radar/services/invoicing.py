"""Turning billable containers into customer invoices (spec 5.4).

One transaction per run. The legacy code created the invoice, then wrote the
link back, then updated flags, committing between each — so an interrupted run
left invoices nothing pointed at, and containers still queued for work that had
already been billed. Here the invoice, the links, the captured dates and the
audit entries share a transaction: either the study was billed or it was not.

The containers are billed **together**, as one invoice with one line each,
rather than one invoice per container. That is what a sponsor expects, and it is
also what makes the credit-note path work: a reversal of that invoice is
attributable to the study through ``source_invoice_id`` without anybody
attaching anything.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..models import (
    Study,
    StudyInvoiceSchedule,
    StudyMilestone,
    StudyStatus,
)
from . import chatter_log, invoice_schedule
from . import financials as financials_service
from ._scope import get_or_404, scoped

ENTITY = "sr_study_invoice_schedule"


def _captured_dates(
    db: Session, container: StudyInvoiceSchedule, *, company_id: UUID
) -> tuple[date_type | None, date_type | None]:
    """The period a container covered, taken from the milestones that drove it.

    Captured at invoicing rather than read on demand, because the point of the
    figures is what the invoice covered -- and the schedule keeps moving after
    the invoice is sent.
    """
    if container.status_to_invoice_at_id is None:
        return None, None
    row = (
        db.query(
            func.min(StudyMilestone.date_actual_start),
            func.max(StudyMilestone.date_actual_completion),
        )
        .filter(
            StudyMilestone.study_id == container.study_id,
            StudyMilestone.company_id == company_id,
            StudyMilestone.status_id == container.status_to_invoice_at_id,
        )
        .one()
    )
    return row[0], row[1]


def billable_containers(
    db: Session, study_id: UUID, *, company_id: UUID, container_ids: list[UUID] | None
) -> list[StudyInvoiceSchedule]:
    """The containers a run will bill, checked rather than assumed."""
    query = scoped(db, StudyInvoiceSchedule, company_id).filter(
        StudyInvoiceSchedule.study_id == study_id,
        StudyInvoiceSchedule.invoice_id.is_(None),
    )
    if container_ids:
        query = query.filter(StudyInvoiceSchedule.id.in_(container_ids))
    else:
        # Nothing named: bill what the queue says is due. An explicit list can
        # bill ahead of the schedule, which finance sometimes has to.
        query = query.filter(StudyInvoiceSchedule.needs_invoicing.is_(True))
    return query.order_by(StudyInvoiceSchedule.sequence).all()


def generate_invoice_for_study(
    db: Session,
    study_id: UUID,
    data,
    *,
    company_id: UUID,
    actor_id: UUID | None,
):
    """Raise one customer invoice covering the given containers.

    ``data`` carries the journal, the revenue account and the invoice date: the
    same shape ``sales.create_invoice_from_order`` uses, because the person
    raising the invoice is the one who knows which journal it belongs in.
    """
    from api.v1.accounting.schemas import InvoiceCreate, InvoiceLineCreate
    from api.v1.accounting.services import create_invoice, post_invoice

    study = get_or_404(db, Study, study_id, company_id, label="Study")
    before_revenue = financials_service.get_study_revenue(
        db, study.id, company_id=company_id
    )

    if study.sponsor_id is None and study.client_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invoicing.no_customer",
                "message": (
                    "This study has neither a sponsor nor a client, so there is "
                    "nobody to invoice."
                ),
            },
        )

    containers = billable_containers(
        db,
        study_id,
        company_id=company_id,
        container_ids=list(data.container_ids or []),
    )
    if not containers:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invoicing.nothing_to_bill",
                "message": (
                    "No container on this study is waiting to be invoiced. Name "
                    "the containers explicitly to bill ahead of the schedule."
                ),
            },
        )

    total = sum((Decimal(c.amount_to_invoice or 0) for c in containers), Decimal("0"))
    if total <= 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "invoicing.zero_value",
                "message": "These containers total zero. There is nothing to bill.",
            },
        )

    lines = [
        InvoiceLineCreate(
            account_id=data.account_id,
            description=_line_description(study, container),
            quantity=Decimal("1"),
            # Study Radar money is 2dp; accounting stores 6. Widening is exact,
            # so no rounding decision is made on the way in -- unlike the way
            # back, which goes through `accounting_bridge.to_module_money`.
            price_unit=Decimal(container.amount_to_invoice or 0),
        )
        for container in containers
    ]

    invoice = create_invoice(
        db,
        InvoiceCreate(
            partner_id=study.client_id or study.sponsor_id,
            journal_id=data.journal_id,
            date=data.invoice_date,
            due_date=data.due_date,
            currency=study.financials.currency if study.financials else "USD",
            ref=study.study_number or study.title[:255],
            lines=lines,
        ),
        company_id=company_id,
    )
    safe_flush(db)

    for container in containers:
        start, completion = _captured_dates(db, container, company_id=company_id)
        # Order matters against `ck_sr_invoice_schedule_not_both`: a container
        # may not carry an invoice and still be queued.
        container.needs_invoicing = False
        container.invoice_id = invoice.id
        container.start_date = start
        container.completion_date = completion
        container.version += 1

    chatter_log.log(
        db,
        company_id=company_id,
        res_id=study.id,
        actor_id=actor_id,
        body=(
            f"Invoice {invoice.number} raised on "
            f"{data.invoice_date} for {len(containers)} container(s):\n"
            + "\n".join(f"· {c.name} — {c.amount_to_invoice}" for c in containers)
        ),
    )

    if data.post:
        # Posting is what makes the invoice count towards revenue: the bridge
        # only reads posted documents. Offered here so a finance user can bill
        # and post in one act rather than remembering a second call.
        post_invoice(db, invoice.id, company_id=company_id)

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

    safe_commit(db)
    db.refresh(invoice)
    return invoice


def _line_description(study: Study, container: StudyInvoiceSchedule) -> str:
    """What the sponsor reads on the invoice line.

    Plain text assembled here rather than an HTML template: the legacy version
    built labels the code then tried to parse back, and the study number plus
    the stage name is what a sponsor actually reconciles against.
    """
    study_label = study.study_number or study.title
    return f"{study_label} — {container.name} ({container.percentage}%)"


def study_status_changed(
    db: Session, study: Study, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Re-derive the finance queue after a study moves.

    Called from the milestone and transition paths. The queue follows the work;
    nobody maintains it by hand.
    """
    invoice_schedule.recompute_queue(
        db, study, company_id=company_id, actor_id=actor_id
    )


def work_queue(db: Session, *, company_id: UUID) -> list[dict]:
    """Every container across every study that is waiting to be invoiced.

    The finance screen. Returned with the study's identity attached so the
    caller does not have to fetch each study to render a row.
    """
    rows = (
        db.query(StudyInvoiceSchedule, Study, StudyStatus)
        .join(Study, StudyInvoiceSchedule.study_id == Study.id)
        .outerjoin(StudyStatus, Study.status_id == StudyStatus.id)
        .filter(
            StudyInvoiceSchedule.company_id == company_id,
            StudyInvoiceSchedule.needs_invoicing.is_(True),
        )
        .order_by(Study.study_number, StudyInvoiceSchedule.sequence)
        .all()
    )
    return [
        {
            "container_id": container.id,
            "study_id": study.id,
            "study_number": study.study_number,
            "study_title": study.title,
            "sponsor_id": study.sponsor_id,
            "client_id": study.client_id,
            "status_name": status.name if status else None,
            "name": container.name,
            "percentage": container.percentage,
            "amount_to_invoice": container.amount_to_invoice,
            "estimated_date": container.estimated_date,
            "currency": study.financials.currency if study.financials else "USD",
        }
        for container, study, status in rows
    ]
