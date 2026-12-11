"""The data-quality checks (spec 9.10).

Five questions whose answers are always "none" in a healthy tenant, and which
nobody could ask of the legacy system at all. They exist because most of the
defects this rewrite fixed were invisible until a number came out wrong:

* Studies with no milestones — their status cannot be derived, so their
  recognised revenue is zero whatever work has been done.
* Milestones with no dates — invisible to the schedule and to the Gantt.
* A status ladder whose percentages do not sum to 100 — every study then
  recognises the wrong fraction of its value.
* A billing ladder that does not sum to 100 — every study is under- or
  over-billed by the difference.
* Studies with a value but nothing to bill it on.

Each check returns rows, not just a count: "you have 14 problems" is a worse
answer than a list somebody can work through.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import (
    InvoiceScheduleTemplate,
    Study,
    StudyFinancials,
    StudyInvoiceSchedule,
    StudyMilestone,
    StudyState,
    StudyStatus,
)
from ._scope import scoped

HUNDRED = Decimal("100")

#: Lifecycle states where an absence is genuinely expected. An enquiry has no
#: milestones because no work has been agreed, and a cancelled study has stopped.
#:
#: Used for the *milestone* check only. The billing check deliberately does not
#: filter by state: a study carrying an agreed value with nothing to bill it on
#: is worth reporting whatever label it is sitting under, and a state filter
#: there would hide exactly the case that costs money.
SETTLED_STATES = (StudyState.new, StudyState.negotiation, StudyState.cancelled)


@dataclass
class CheckResult:
    """One check's answer.

    ``severity`` separates "this study will report the wrong number" from "this
    looks untidy" — a screen that shouts equally about both gets ignored.
    """

    code: str
    title: str
    severity: str  # "error" | "warning"
    explanation: str
    rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.rows)


def _active_studies(db: Session, company_id: UUID):
    return scoped(db, Study, company_id).filter(
        Study.is_active.is_(True),
        Study.state.notin_(SETTLED_STATES),
    )


def studies_without_milestones(db: Session, *, company_id: UUID) -> CheckResult:
    """A study with no milestones cannot derive a status.

    And a study with no status recognises nothing, however much work has
    actually been done — which is the quietest way for revenue to be wrong.
    """
    with_milestones = {
        study_id
        for (study_id,) in db.query(StudyMilestone.study_id)
        .filter(StudyMilestone.company_id == company_id)
        .distinct()
    }
    rows = [
        {
            "study_id": str(study.id),
            "study_number": study.study_number,
            "title": study.title,
            "state": study.state.value,
        }
        for study in _active_studies(db, company_id).order_by(Study.study_number)
        if study.id not in with_milestones
    ]
    return CheckResult(
        code="studies_without_milestones",
        title="Studies with no milestones",
        severity="error",
        explanation=(
            "Status is derived from milestones, and recognised revenue from "
            "status. These studies recognise nothing regardless of the work "
            "done. Generate their schedule from a template."
        ),
        rows=rows,
    )


def milestones_without_dates(db: Session, *, company_id: UUID) -> CheckResult:
    """A milestone with no estimated dates is invisible to the schedule."""
    rows = [
        {
            "milestone_id": str(milestone.id),
            "study_id": str(milestone.study_id),
            "sequence": milestone.sequence,
        }
        for milestone in scoped(db, StudyMilestone, company_id)
        .filter(
            StudyMilestone.date_estimated_start.is_(None),
            StudyMilestone.date_estimated_completion.is_(None),
            StudyMilestone.date_actual_completion.is_(None),
        )
        .order_by(StudyMilestone.study_id, StudyMilestone.sequence)
        .limit(500)
    ]
    return CheckResult(
        code="milestones_without_dates",
        title="Milestones with no dates",
        severity="warning",
        explanation=(
            "These do not appear on the calendar or the Gantt, and nobody is "
            "warned when they come due. Recalculate the study's dates from its "
            "template, or set them by hand."
        ),
        rows=rows,
    )


def status_ladder_unbalanced(db: Session, *, company_id: UUID) -> CheckResult:
    """The status percentages have to sum to 100.

    If they sum to 90, every study in the tenant recognises 90% of its value at
    completion and the remainder never arrives.
    """
    total = (
        db.query(func.coalesce(func.sum(StudyStatus.percentage), 0))
        .filter(StudyStatus.company_id == company_id, StudyStatus.is_active.is_(True))
        .scalar()
    )
    total = Decimal(total or 0)
    rows = (
        []
        if total == HUNDRED
        else [
            {
                "total_percentage": str(total),
                "difference": str(total - HUNDRED),
            }
        ]
    )
    return CheckResult(
        code="status_ladder_unbalanced",
        title="Status percentages do not sum to 100",
        severity="error",
        explanation=(
            f"The active statuses sum to {total}%. Every study recognises that "
            "fraction of its value at completion, so the difference is revenue "
            "that is never recognised — or recognised twice."
        ),
        rows=rows,
    )


def billing_ladder_unbalanced(db: Session, *, company_id: UUID) -> CheckResult:
    """The billing stages have to sum to 100 as well."""
    total = (
        db.query(func.coalesce(func.sum(InvoiceScheduleTemplate.percentage), 0))
        .filter(
            InvoiceScheduleTemplate.company_id == company_id,
            InvoiceScheduleTemplate.is_active.is_(True),
        )
        .scalar()
    )
    total = Decimal(total or 0)
    rows = (
        []
        if total == HUNDRED
        else [{"total_percentage": str(total), "difference": str(total - HUNDRED)}]
    )
    return CheckResult(
        code="billing_ladder_unbalanced",
        title="Billing stages do not sum to 100",
        severity="error",
        explanation=(
            f"The active stages sum to {total}%. Every study generated from them "
            "is under- or over-billed by the difference, and nothing else in the "
            "system would notice."
        ),
        rows=rows,
    )


def studies_without_billing(db: Session, *, company_id: UUID) -> CheckResult:
    """A study worth money with nothing to bill it on."""
    with_schedule = {
        study_id
        for (study_id,) in db.query(StudyInvoiceSchedule.study_id)
        .filter(StudyInvoiceSchedule.company_id == company_id)
        .distinct()
    }
    rows = []
    for study, financials in (
        scoped(db, Study, company_id)
        .filter(Study.is_active.is_(True), Study.state != StudyState.cancelled)
        .join(StudyFinancials, StudyFinancials.study_id == Study.id)
        .with_entities(Study, StudyFinancials)
        .order_by(Study.study_number)
    ):
        if study.id in with_schedule:
            continue
        if Decimal(financials.study_value or 0) <= 0:
            continue
        rows.append(
            {
                "study_id": str(study.id),
                "study_number": study.study_number,
                "title": study.title,
                "study_value": str(financials.study_value),
            }
        )
    return CheckResult(
        code="studies_without_billing",
        title="Studies with a value but no billing schedule",
        severity="error",
        explanation=(
            "These will never appear on the invoice queue, so the work is done "
            "and nobody is billed. Generate their schedule. Reported whatever "
            "lifecycle state the study is in -- an agreed value with nothing to "
            "bill it on is a problem under any label."
        ),
        rows=rows,
    )


CHECKS = (
    studies_without_milestones,
    milestones_without_dates,
    status_ladder_unbalanced,
    billing_ladder_unbalanced,
    studies_without_billing,
)


def run_all(db: Session, *, company_id: UUID) -> list[CheckResult]:
    """Every check, errors first.

    Ordered by severity rather than by definition order: a screen that buries
    "every study is mis-billed" under a list of untidy dates is a screen nobody
    acts on.
    """
    results = [check(db, company_id=company_id) for check in CHECKS]
    return sorted(
        results,
        key=lambda r: (r.severity != "error", -r.count, r.code),
    )
