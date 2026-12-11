"""WIP & deferred-revenue posting — turning the report into the ledger (spec 7).

`services/reports/wip_deferred.py` already computes, for every study, what is
earned-but-unbilled (WIP) and billed-but-unearned (deferred); it has files
snapshots of those numbers since this module shipped, but it never posted
anything — a reader had to trust the spreadsheet matched the books. This
module closes that gap: it targets the WIP and deferred-revenue GL accounts
at the exact figures the report already shows, one rebalance at a time,
through `accounting.create_manual_journal_entry` — the same primitive
`services/advances.py` already uses, for the same reason (so the ledger is
the ledger, not a figure this module merely believes).

Single-account, single-journal, single-revenue-account by design — see
`domain/revenue.py::WipPostingPlan`'s own docstring for why this port does
not need the legacy per-account deferred tracking the original spec
described. `sr_wip_settings` (one row per company, `get_or_create_settings`)
holds the three accounts and the journal; `sr_study_wip_entries` holds one
row per posting, so "what is already booked" is a sum over this module's own
rows rather than a re-read of `account_move_lines` for a move that may carry
more than this module's own legs on it.

The revenue account is the one exception: `sr_study_financials.revenue_account_id`
lets one study override it (`_resolve_revenue_account`), since a study billed
to a different income account needs its rebalance to land there too. WIP and
deferred stay company-wide only — nothing in this port invoices to a
study-specific WIP or deferred account, so there is nothing for either to
override.
"""

from __future__ import annotations

import dataclasses
import logging
from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush

from ..domain.revenue import WipPostingPlan, plan_wip_posting
from ..models import Study, StudyState, StudyWipEntry, WipSettings
from . import financials as financials_service
from ._scope import get_or_404, scoped

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")


# ── Settings ─────────────────────────────────────────────────────────────────


def get_or_create_settings(db: Session, company_id: UUID) -> WipSettings:
    row = scoped(db, WipSettings, company_id).first()
    if row is None:
        row = WipSettings(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def update_settings(db: Session, data, *, company_id: UUID) -> WipSettings:
    row = get_or_create_settings(db, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    return row


def _resolve_revenue_account(study: Study, settings: WipSettings) -> UUID | None:
    """This study's own override if set, else the company-wide default.

    A study billed to a different income account (a different service line,
    a different invoice `account_id`) needs its rebalance to land on that
    same account -- `domain/revenue.py::plan_wip_posting`'s own docstring is
    why the posted figures only mean what the report says they mean when the
    revenue leg and the study's own invoices share an account.
    """
    if study.financials is not None and study.financials.revenue_account_id is not None:
        return study.financials.revenue_account_id
    return settings.default_revenue_account_id


def _require_configured(
    settings: WipSettings, *, revenue_account_id: UUID | None
) -> None:
    missing = []
    if settings.wip_account_id is None:
        missing.append("WIP account")
    if settings.deferred_revenue_account_id is None:
        missing.append("deferred revenue account")
    if revenue_account_id is None:
        missing.append("revenue account")
    if settings.journal_id is None:
        missing.append("journal")
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "wip.settings_incomplete",
                "message": (
                    "WIP/deferred-revenue posting is not fully configured: "
                    "missing " + ", ".join(missing) + "."
                ),
            },
        )


# ── Booked totals ────────────────────────────────────────────────────────────


def _booked_totals(
    db: Session, study_id: UUID, *, company_id: UUID
) -> tuple[Decimal, Decimal]:
    """Net WIP/deferred already posted for this study — summed from this
    module's own rows, never re-derived from the move's lines (a move may
    combine both legs in one entry; the split lives here, not in
    `account_move_lines`)."""
    wip, deferred = (
        db.query(
            func.coalesce(func.sum(StudyWipEntry.wip_delta), ZERO),
            func.coalesce(func.sum(StudyWipEntry.deferred_delta), ZERO),
        )
        .filter(
            StudyWipEntry.company_id == company_id, StudyWipEntry.study_id == study_id
        )
        .one()
    )
    return Decimal(wip), Decimal(deferred)


# ── Posting ──────────────────────────────────────────────────────────────────


def _post_plan(
    db: Session,
    *,
    company_id: UUID,
    settings: WipSettings,
    revenue_account_id: UUID,
    plan: WipPostingPlan,
    as_of: date_type,
    reference: str,
    description: str,
):
    """The plan's non-zero legs plus the revenue leg that balances them, as
    one journal entry. Imported inside the function, same convention
    `services/advances.py::_post_entry` already uses: this is the only place
    this module writes to the ledger, and a top-level import would make that
    boundary invisible to anyone reading the imports."""
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    lines: list = []
    if plan.wip_delta > ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=settings.wip_account_id,
                name=description,
                debit=plan.wip_delta,
                credit=ZERO,
            )
        )
    elif plan.wip_delta < ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=settings.wip_account_id,
                name=description,
                debit=ZERO,
                credit=-plan.wip_delta,
            )
        )
    if plan.deferred_delta > ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=settings.deferred_revenue_account_id,
                name=description,
                debit=ZERO,
                credit=plan.deferred_delta,
            )
        )
    elif plan.deferred_delta < ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=settings.deferred_revenue_account_id,
                name=description,
                debit=-plan.deferred_delta,
                credit=ZERO,
            )
        )
    if plan.revenue_delta > ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=revenue_account_id,
                name=description,
                debit=ZERO,
                credit=plan.revenue_delta,
            )
        )
    elif plan.revenue_delta < ZERO:
        lines.append(
            JournalEntryLineCreate(
                account_id=revenue_account_id,
                name=description,
                debit=-plan.revenue_delta,
                credit=ZERO,
            )
        )

    return create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=settings.journal_id, date=as_of, ref=reference, lines=lines
        ),
        company_id=company_id,
    )


def rebalance_study(
    db: Session,
    study_id: UUID,
    *,
    company_id: UUID,
    as_of: date_type | None = None,
    actor_id: UUID | None = None,
) -> StudyWipEntry | None:
    """Post the one entry that brings the ledger to today's WIP/deferred
    figures for this study, or do nothing if it already matches.

    Never back-dated: `as_of` is only ever used to compute *what* to post, the
    entry itself is dated today unless the caller passes an explicit date
    (the nightly job passes yesterday, matching `tasks.py::nightly_wip_snapshot`'s
    own discipline — see spec 7's "date = today, never back-dated" rule, read
    here as "the date the caller is treating as today").
    """
    study = get_or_404(db, Study, study_id, company_id, label="Study")
    as_of = as_of or date_type.today()

    settings = get_or_create_settings(db, company_id)
    revenue_account_id = _resolve_revenue_account(study, settings)
    _require_configured(settings, revenue_account_id=revenue_account_id)

    revenue = financials_service.get_study_revenue(
        db, study.id, company_id=company_id, as_of=as_of
    )
    booked_wip, booked_deferred = _booked_totals(db, study.id, company_id=company_id)
    plan = plan_wip_posting(
        target_wip=revenue.wip,
        booked_wip=booked_wip,
        target_deferred=revenue.deferred,
        booked_deferred=booked_deferred,
    )
    if plan.is_noop:
        return None

    label = study.study_number or study.title
    move = _post_plan(
        db,
        company_id=company_id,
        settings=settings,
        revenue_account_id=revenue_account_id,
        plan=plan,
        as_of=as_of,
        reference=f"WIP/Deferred — {label}",
        description=f"WIP/deferred-revenue rebalance — {label} ({as_of.isoformat()})",
    )

    entry = StudyWipEntry(
        company_id=company_id,
        study_id=study.id,
        move_id=move.id,
        as_of_date=as_of,
        wip_delta=plan.wip_delta,
        deferred_delta=plan.deferred_delta,
        revenue_delta=plan.revenue_delta,
    )
    db.add(entry)
    safe_flush(db)

    # Same shared audit note every recompute of these figures writes
    # (`financials.log_revenue_change`) — only `wip`/`deferred` actually move
    # here, so the synthetic "before" keeps every other figure equal to
    # `revenue`'s and `log_changes` renders just those two lines.
    before_revenue = dataclasses.replace(
        revenue, wip=booked_wip, deferred=booked_deferred
    )
    financials_service.log_revenue_change(
        db,
        study,
        company_id=company_id,
        actor_id=actor_id,
        before=before_revenue,
        after=revenue,
    )
    safe_commit(db)
    db.refresh(entry)
    return entry


#: Studies with money still in play — mirrors
#: `services/reports/wip_deferred.py::_rows_for`'s own scope, minus the
#: zero-activity exclusion (a rebalance has to look at every active study to
#: know whether it has gone to zero, not skip the ones already there).
def _studies_in_scope(db: Session, *, company_id: UUID, include_completed: bool):
    query = scoped(db, Study, company_id).filter(Study.is_active.is_(True))
    if not include_completed:
        query = query.filter(Study.state != StudyState.completed)
    return query.order_by(Study.study_number, Study.title).all()


def rebalance_all(
    db: Session,
    *,
    company_id: UUID,
    as_of: date_type | None = None,
    actor_id: UUID | None = None,
    include_completed: bool = False,
) -> list[dict]:
    """Rebalance every active study, one at a time, one DB transaction each —
    so a bad study logs and the run continues rather than losing every other
    study's posting (spec 7's "each study in its own transaction; log and
    continue on error")."""
    as_of = as_of or date_type.today()
    results: list[dict] = []
    for study in _studies_in_scope(
        db, company_id=company_id, include_completed=include_completed
    ):
        try:
            entry = rebalance_study(
                db, study.id, company_id=company_id, as_of=as_of, actor_id=actor_id
            )
        except HTTPException as exc:
            db.rollback()
            results.append(
                {
                    "study_id": study.id,
                    "study_number": study.study_number,
                    "outcome": "skipped",
                    "entry": None,
                    "message": str(exc.detail),
                }
            )
            continue
        except Exception:
            # Same per-study isolation as `tasks.py::nightly_wip_snapshot`:
            # one study's unexpected failure must not lose every other
            # study's posting for the run.
            db.rollback()
            logger.exception(
                "WIP rebalance failed for study %s (%s)", study.id, study.study_number
            )
            results.append(
                {
                    "study_id": study.id,
                    "study_number": study.study_number,
                    "outcome": "skipped",
                    "entry": None,
                    "message": "Unexpected error — see server logs.",
                }
            )
            continue
        if entry is None:
            results.append(
                {
                    "study_id": study.id,
                    "study_number": study.study_number,
                    "outcome": "no_change",
                    "entry": None,
                    "message": None,
                }
            )
        else:
            results.append(
                {
                    "study_id": study.id,
                    "study_number": study.study_number,
                    "outcome": "posted",
                    "entry": entry,
                    "message": None,
                }
            )
    return results


def list_entries(
    db: Session, study_id: UUID, *, company_id: UUID
) -> list[StudyWipEntry]:
    get_or_404(db, Study, study_id, company_id, label="Study")
    return (
        scoped(db, StudyWipEntry, company_id)
        .filter(StudyWipEntry.study_id == study_id)
        .order_by(StudyWipEntry.created_at.desc())
        .all()
    )


__all__ = [
    "get_or_create_settings",
    "list_entries",
    "rebalance_all",
    "rebalance_study",
    "update_settings",
]
