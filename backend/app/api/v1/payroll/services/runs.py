"""Pay runs: one per company per month, draft → posted → paid, or cancelled.

- **Compute** (draft, ``compute``): every employee whose pay profile is on
  the payroll and who is not inactive gets a payslip, a frozen copy of who
  they are, how they are paid and every figure (``calculation.py``), using
  the company's rates and the newest PAYE bands effective on or before the
  run's month. A run where someone's net pay would be negative is refused,
  naming them. Computing again updates the payslips in place; one whose
  figures did not change keeps its "emailed" stamp.
- **Post** (draft, ``post``): one balanced journal entry through
  accounting's own ``create_manual_journal_entry``: Dr salaries expense
  (gross pay) and employer SSNIT expense; Cr PAYE payable, SSNIT Tier 1 and
  Tier 2 payable, other deductions payable (before- and after-tax
  deductions) and net salaries payable. Refused while the payslips are out
  of date (a profile, the rates or the bands changed since computing) or the
  journal or a needed account is not set (``post_problems``, the one place
  the guard lives). Dated on the pay date, or the month's last day if the
  pay date is later, so the cost lands in the month paid.
- **Mark paid** (posted, ``pay``): Dr net salaries payable, Cr the bank or
  cash journal's account, on the date paid.
- **Reopen** (posted or paid, ``reopen``, reason required): both entries are
  undone the way accounting undoes a posting (``_unreconcile_and_delete_move``:
  unmatched from any reconciliation first, refused by a locked bank
  statement), and the run is a draft again.
- **Cancel** (draft, ``delete``, reason required) frees the month for a new
  run; draft and cancelled runs can be deleted.

Posted, paid and cancelled runs are read-only on the API (CB-27). Every
change is on the run's audit trail.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session, selectinload

from api.v1.accounting.models import AccountMove, Journal
from api.v1.hr.models import Employee, EmployeeStatus
from core.db import safe_commit, safe_flush
from core.email_settings import PAYROLL_PAYSLIPS, email_enabled
from core.search import ilike_any
from core.validators import field_error

from ..calculation import (
    ZERO,
    Component,
    PayInput,
    PayResult,
    Rates,
    compute_pay,
)
from ..models import (
    PayEmployeeProfile,
    PaymentMethod,
    PayPayslip,
    PayRun,
    PaySettings,
    PayTaxBandSet,
    RunState,
)
from ..schemas import (
    ACCOUNT_FIELDS,
    BulkDeleteFailure,
    BulkDeleteResult,
    EmailResult,
    MarkPaid,
    MoveRef,
    PayslipBand,
    PayslipLine,
    PayslipOut,
    PayslipRow,
    Ref,
    RunCreate,
    RunListItem,
    RunOut,
    RunTotals,
    RunUpdate,
)
from .common import (
    PAYMENT_METHOD_LABELS,
    RUN_STATE_LABELS,
    company_currency,
    conflict,
    day_label,
    employee_name,
    get_or_404,
    money,
    month_label,
    post_note,
    today,
    user_ref,
)
from .settings import (
    PAYMENT_JOURNAL_TYPES,
    get_settings_row,
    journal_problem,
    rates_of,
    rates_snapshot,
)
from .tax_bands import bands_of, set_for

RES_MODEL = PayRun.__chatter_model__

READ_ONLY = {
    RunState.posted: "This pay run is posted and can't be changed. Reopen it first.",
    RunState.paid: "This pay run is paid and can't be changed. Reopen it first.",
    RunState.cancelled: "This pay run is cancelled and can't be changed.",
}

#: The payslip columns a computation fills, compared to tell whether a
#: payslip is out of date.
FIGURES = (
    "basic_salary",
    "total_allowances",
    "taxable_allowances",
    "gross_pay",
    "ssnit_base",
    "employee_ssnit",
    "before_tax_deductions",
    "taxable_income",
    "paye",
    "after_tax_deductions",
    "total_deductions",
    "net_pay",
    "employer_ssnit",
    "tier1",
    "tier2",
)
FROZEN_DETAILS = (
    "employee_name",
    "employee_number",
    "department",
    "job_title",
    "tax_id",
    "ssnit_number",
    "payment_method",
    "bank_name",
    "bank_branch",
    "bank_account_number",
    "mobile_money_number",
    "ssnit_exempt",
    "paye_exempt",
)


def get_run(db: Session, run_id: UUID, *, company_id: UUID) -> PayRun:
    return get_or_404(db, PayRun, run_id, company_id=company_id, label="Pay run")


def require_draft(run: PayRun) -> None:
    if run.state != RunState.draft:
        raise conflict(READ_ONLY[run.state])


def last_day(period: date) -> date:
    return period.replace(day=calendar.monthrange(period.year, period.month)[1])


def entry_date(run: PayRun) -> date:
    """The posting's date: the pay date, kept inside the month paid."""
    return min(run.pay_date, last_day(run.period))


# ── Computing ─────────────────────────────────────────────────────────────────


@dataclass
class Computation:
    rates: Rates
    band_set: PayTaxBandSet | None
    #: (profile, result) for every employee on the payroll, by name.
    slips: list[tuple[PayEmployeeProfile, PayResult]]


def payroll_profiles(db: Session, company_id: UUID) -> list[PayEmployeeProfile]:
    """Every employee to pay: profile on the payroll, employee not inactive."""
    return (
        db.query(PayEmployeeProfile)
        .join(Employee, Employee.id == PayEmployeeProfile.employee_id)
        .options(selectinload(PayEmployeeProfile.components))
        .filter(
            PayEmployeeProfile.company_id == company_id,
            PayEmployeeProfile.on_payroll.is_(True),
            Employee.status != EmployeeStatus.inactive,
        )
        .order_by(
            func.lower(Employee.last_name),
            func.lower(Employee.first_name),
            PayEmployeeProfile.id,
        )
        .all()
    )


def pay_input(profile: PayEmployeeProfile) -> PayInput:
    return PayInput(
        basic=Decimal(profile.basic_salary),
        components=tuple(
            Component(
                kind=c.kind.value,
                name=c.name,
                amount_type=c.amount_type.value,
                amount=Decimal(c.amount),
                taxable=c.taxable,
                before_tax=c.before_tax,
                start_month=c.start_month,
                end_month=c.end_month,
            )
            for c in sorted(profile.components, key=lambda c: c.sequence)
        ),
        ssnit_exempt=profile.ssnit_exempt,
        paye_exempt=profile.paye_exempt,
    )


def compute_all(db: Session, run: PayRun) -> Computation:
    """Work out every payslip of ``run`` from today's profiles and settings.
    Raises 409 when PAYE is on and no bands apply, or a net pay would be
    negative."""
    settings = get_settings_row(db, run.company_id)
    rates = rates_of(settings)
    band_set = set_for(db, run.company_id, run.period)
    bands = bands_of(band_set) if band_set is not None else []
    profiles = payroll_profiles(db, run.company_id)
    needs_bands = rates.paye_enabled and any(not p.paye_exempt for p in profiles)
    if needs_bands and not bands:
        raise conflict(
            f"No PAYE tax bands are effective on or before {month_label(run.period)}. "
            "Add a set in Payroll → Tax bands, or switch PAYE off in the settings."
        )
    slips = []
    negative = []
    for profile in profiles:
        result = compute_pay(pay_input(profile), rates, bands, run.period)
        if result.net < 0:
            negative.append(f"{profile.title} ({money(result.net)})")
        slips.append((profile, result))
    if negative:
        raise conflict(
            "Net pay would be negative for "
            + ", ".join(negative)
            + ": their deductions are more than their pay. Correct their pay "
            "profiles and compute again."
        )
    return Computation(rates=rates, band_set=band_set, slips=slips)


def payslip_values(profile: PayEmployeeProfile, result: PayResult) -> dict:
    emp = profile.employee
    return {
        "employee_name": employee_name(emp),
        "employee_number": emp.employee_number,
        "department": emp.department.name if emp.department is not None else None,
        "job_title": emp.job_title,
        "tax_id": profile.tax_id,
        "ssnit_number": profile.ssnit_number,
        "payment_method": profile.payment_method,
        "bank_name": profile.bank_name,
        "bank_branch": profile.bank_branch,
        "bank_account_number": profile.bank_account_number,
        "mobile_money_number": profile.mobile_money_number,
        "ssnit_exempt": profile.ssnit_exempt,
        "paye_exempt": profile.paye_exempt,
        "basic_salary": result.basic,
        "total_allowances": result.total_allowances,
        "taxable_allowances": result.taxable_allowances,
        "gross_pay": result.gross,
        "ssnit_base": result.ssnit_base,
        "employee_ssnit": result.employee_ssnit,
        "before_tax_deductions": result.before_tax_deductions,
        "taxable_income": result.taxable_income,
        "paye": result.paye,
        "after_tax_deductions": result.after_tax_deductions,
        "total_deductions": result.total_deductions,
        "net_pay": result.net,
        "employer_ssnit": result.employer_ssnit,
        "tier1": result.tier1,
        "tier2": result.tier2,
        "lines": [ln.as_dict() for ln in result.lines],
        "paye_bands": [b.as_dict() for b in result.paye_bands],
    }


def _same(slip: PayPayslip, values: dict) -> bool:
    for key in (*FROZEN_DETAILS, *FIGURES):
        old, new = getattr(slip, key), values[key]
        if key in FIGURES:
            if Decimal(old) != Decimal(new):
                return False
        elif (old or None) != (new or None):
            return False
    return slip.lines == values["lines"] and slip.paye_bands == values["paye_bands"]


def is_stale(db: Session, run: PayRun, comp: Computation) -> bool:
    """Whether the stored payslips differ from what computing now gives."""
    stored = {s.employee_id: s for s in run.payslips}
    fresh = {p.employee_id: (p, r) for p, r in comp.slips}
    if set(stored) != set(fresh):
        return True
    snapshot = rates_snapshot(comp.rates)
    if run.rates != snapshot:
        return True
    if (comp.band_set.id if comp.band_set else None) != run.tax_band_set_id:
        return True
    return any(
        not _same(stored[eid], payslip_values(p, r)) for eid, (p, r) in fresh.items()
    )


def compute(
    db: Session, run_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    require_draft(run)
    comp = compute_all(db, run)
    if not comp.slips:
        raise conflict(
            "Nobody is on the payroll. Add pay profiles (Payroll → Pay profiles) "
            "and tick 'On payroll'."
        )
    stored = {s.employee_id: s for s in run.payslips}
    fresh_ids = set()
    added = changed = 0
    for profile, result in comp.slips:
        values = payslip_values(profile, result)
        fresh_ids.add(profile.employee_id)
        slip = stored.get(profile.employee_id)
        if slip is None:
            run.payslips.append(
                PayPayslip(
                    company_id=company_id,
                    employee_id=profile.employee_id,
                    **values,
                )
            )
            added += 1
        elif not _same(slip, values):
            for key, value in values.items():
                setattr(slip, key, value)
            slip.emailed_at = None
            changed += 1
    removed = [s for eid, s in stored.items() if eid not in fresh_ids]
    for slip in removed:
        run.payslips.remove(slip)
    run.rates = rates_snapshot(comp.rates)
    run.tax_band_set_id = comp.band_set.id if comp.band_set else None
    run.computed_at = datetime.now(UTC)
    run.computed_by_id = actor_id
    safe_flush(db)
    totals = run_totals(run.payslips)
    n = totals.employees
    body = (
        f"Payslips computed for {n} employee{'s' if n != 1 else ''}: gross "
        f"{money(totals.gross)}, PAYE {money(totals.paye)}, employee SSNIT "
        f"{money(totals.employee_ssnit)}, net {money(totals.net)}."
    )
    if stored:
        parts = []
        if added:
            parts.append(f"{added} added")
        if changed:
            parts.append(f"{changed} changed")
        if removed:
            parts.append(
                f"{len(removed)} removed ("
                + ", ".join(sorted(s.employee_name for s in removed))
                + ")"
            )
        body += " " + (
            ("Since last computed: " + ", ".join(parts) + ".")
            if parts
            else "No payslip changed since last computed."
        )
    if comp.band_set is not None:
        body += f" PAYE bands: {comp.band_set.name}."
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )
    db.expire_all()
    return run_out(db, get_run(db, run_id, company_id=company_id))


# ── Totals and the run page ───────────────────────────────────────────────────


def _sum(slips, attr: str) -> Decimal:
    return sum((Decimal(getattr(s, attr)) for s in slips), ZERO)


def run_totals(slips) -> RunTotals:
    """Totals from the payslips' rounded figures."""
    slips = list(slips)
    return RunTotals(
        employees=len(slips),
        basic=float(_sum(slips, "basic_salary")),
        allowances=float(_sum(slips, "total_allowances")),
        gross=float(_sum(slips, "gross_pay")),
        employee_ssnit=float(_sum(slips, "employee_ssnit")),
        before_tax_deductions=float(_sum(slips, "before_tax_deductions")),
        taxable_income=float(_sum(slips, "taxable_income")),
        paye=float(_sum(slips, "paye")),
        after_tax_deductions=float(_sum(slips, "after_tax_deductions")),
        net=float(_sum(slips, "net_pay")),
        employer_ssnit=float(_sum(slips, "employer_ssnit")),
        tier1=float(_sum(slips, "tier1")),
        tier2=float(_sum(slips, "tier2")),
    )


def journal_lines(run: PayRun, settings: PaySettings) -> list[tuple[str, str, Decimal]]:
    """(settings field, side, amount) of the posting, zero amounts left out."""
    slips = run.payslips
    deductions = _sum(slips, "before_tax_deductions") + _sum(
        slips, "after_tax_deductions"
    )
    rows = [
        ("salaries_expense_account_id", "debit", _sum(slips, "gross_pay")),
        ("employer_ssnit_expense_account_id", "debit", _sum(slips, "employer_ssnit")),
        ("paye_payable_account_id", "credit", _sum(slips, "paye")),
        ("tier1_payable_account_id", "credit", _sum(slips, "tier1")),
        ("tier2_payable_account_id", "credit", _sum(slips, "tier2")),
        ("deductions_payable_account_id", "credit", deductions),
        ("net_payable_account_id", "credit", _sum(slips, "net_pay")),
    ]
    return [r for r in rows if r[2] != 0]


LINE_NAMES = {
    "salaries_expense_account_id": "Gross salaries",
    "employer_ssnit_expense_account_id": "Employer SSNIT contributions",
    "paye_payable_account_id": "PAYE",
    "tier1_payable_account_id": "SSNIT Tier 1",
    "tier2_payable_account_id": "SSNIT Tier 2",
    "deductions_payable_account_id": "Other deductions",
    "net_payable_account_id": "Net salaries payable",
}


def post_problems(db: Session, run: PayRun) -> list[str]:
    """Why a draft run can't be posted yet; empty when it can. The one guard
    the API and the run page both use."""
    if run.state != RunState.draft:
        return []
    problems: list[str] = []
    if not run.payslips:
        problems.append("Compute the payslips first.")
        return problems
    try:
        comp = compute_all(db, run)
    except HTTPException as exc:  # the computation's 409: say why
        problems.append(str(exc.detail))
    else:
        if is_stale(db, run, comp):
            problems.append(
                "Pay profiles, rates or tax bands changed since the payslips were "
                "computed. Compute again before posting."
            )
    settings = get_settings_row(db, run.company_id)
    if not settings.journal_id:
        problems.append("Choose the payroll journal in Payroll → Settings.")
    elif problem := journal_problem(settings.journal):
        problems.append(f"{problem} Change it in Payroll → Settings.")
    missing = [
        ACCOUNT_FIELDS[field].lower()
        for field, _, _ in journal_lines(run, settings)
        if not getattr(settings, field)
    ]
    if missing:
        problems.append("Set the " + ", ".join(missing) + " in Payroll → Settings.")
    return problems


def _move_ref(move: AccountMove | None) -> MoveRef | None:
    return MoveRef(id=move.id, name=move.name, date=move.date) if move else None


def _has_email(db: Session, employee_ids: list[UUID]) -> set[UUID]:
    if not employee_ids:
        return set()
    return {
        eid
        for (eid,) in db.query(Employee.id).filter(
            Employee.id.in_(employee_ids),
            func.coalesce(
                func.nullif(func.trim(Employee.work_email), ""),
                func.nullif(func.trim(Employee.personal_email), ""),
            ).isnot(None),
        )
    }


def _sorted_slips(run: PayRun) -> list[PayPayslip]:
    return sorted(
        run.payslips,
        key=lambda s: (s.employee_name.lower(), s.employee_number or "", str(s.id)),
    )


def run_out(db: Session, run: PayRun) -> RunOut:
    slips = _sorted_slips(run)
    with_email = _has_email(db, [s.employee_id for s in slips])
    band_set = run.tax_band_set
    return RunOut(
        id=run.id,
        title=run.title,
        period=run.period,
        pay_date=run.pay_date,
        state=run.state,
        notes=run.notes,
        computed_at=run.computed_at,
        computed_by=user_ref(run.computed_by),
        posted_at=run.posted_at,
        posted_by=user_ref(run.posted_by),
        paid_on=run.paid_on,
        paid_by=user_ref(run.paid_by),
        payment_journal=Ref(id=run.payment_journal.id, name=run.payment_journal.name)
        if run.payment_journal
        else None,
        move=_move_ref(run.move),
        payment_move=_move_ref(run.payment_move),
        tax_band_set=Ref(id=band_set.id, name=band_set.name) if band_set else None,
        rates=run.rates,
        totals=run_totals(slips),
        payslips=[
            PayslipRow(
                id=s.id,
                employee=Ref(id=s.employee_id, name=s.employee_name),
                employee_number=s.employee_number,
                department=s.department,
                payment_method=s.payment_method,
                basic_salary=float(s.basic_salary),
                total_allowances=float(s.total_allowances),
                gross_pay=float(s.gross_pay),
                employee_ssnit=float(s.employee_ssnit),
                paye=float(s.paye),
                other_deductions=float(
                    Decimal(s.before_tax_deductions) + Decimal(s.after_tax_deductions)
                ),
                net_pay=float(s.net_pay),
                employer_ssnit=float(s.employer_ssnit),
                emailed_at=s.emailed_at,
                has_email=s.employee_id in with_email,
            )
            for s in slips
        ],
        post_problems=post_problems(db, run),
        emails_enabled=email_enabled(PAYROLL_PAYSLIPS, run.company_id, db=db),
        currency=company_currency(db, run.company_id),
    )


def get_run_out(db: Session, run_id: UUID, *, company_id: UUID) -> RunOut:
    return run_out(db, get_run(db, run_id, company_id=company_id))


# ── The list ──────────────────────────────────────────────────────────────────


def _aggregate(column):
    return (
        select(func.coalesce(func.sum(column), 0))
        .where(PayPayslip.run_id == PayRun.id)
        .correlate(PayRun)
        .scalar_subquery()
    )


def runs_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: RunState | None = None,
    year: int | None = None,
    sort: str | None = None,
):
    from core.sorting import apply_sort

    query = db.query(PayRun).filter(PayRun.company_id == company_id)
    # A month is searched by its name ("may", "2026", "may 2026") or its notes.
    cond = ilike_any(q, func.to_char(PayRun.period, "FMMonth YYYY"), PayRun.notes)
    if cond is not None:
        query = query.filter(cond)
    if state is not None:
        query = query.filter(PayRun.state == state)
    if year is not None:
        query = query.filter(func.extract("year", PayRun.period) == year)
    employees = (
        select(func.count(PayPayslip.id))
        .where(PayPayslip.run_id == PayRun.id)
        .correlate(PayRun)
        .scalar_subquery()
    )
    columns = {
        "period": PayRun.period,
        "pay_date": PayRun.pay_date,
        "state": PayRun.state,
        "employees": employees,
        "gross": _aggregate(PayPayslip.gross_pay),
        "net": _aggregate(PayPayslip.net_pay),
        "posted_at": PayRun.posted_at,
        "paid_on": PayRun.paid_on,
    }
    return apply_sort(
        query, sort, columns, default=[PayRun.period.desc()], tiebreak=PayRun.id
    )


def decorate(db: Session, rows: list[PayRun]) -> list[RunListItem]:
    ids = [r.id for r in rows]
    sums: dict[UUID, tuple[int, Decimal, Decimal]] = {}
    if ids:
        for run_id, n, gross, net in (
            db.query(
                PayPayslip.run_id,
                func.count(PayPayslip.id),
                func.coalesce(func.sum(PayPayslip.gross_pay), 0),
                func.coalesce(func.sum(PayPayslip.net_pay), 0),
            )
            .filter(PayPayslip.run_id.in_(ids))
            .group_by(PayPayslip.run_id)
        ):
            sums[run_id] = (n, gross, net)
    currency = company_currency(db, rows[0].company_id) if rows else "GHS"
    return [
        RunListItem(
            id=r.id,
            title=r.title,
            period=r.period,
            pay_date=r.pay_date,
            state=r.state,
            employees=sums.get(r.id, (0, 0, 0))[0],
            gross=float(sums.get(r.id, (0, 0, 0))[1]),
            net=float(sums.get(r.id, (0, 0, 0))[2]),
            posted_at=r.posted_at,
            paid_on=r.paid_on,
            currency=currency,
        )
        for r in rows
    ]


# ── Creating, editing, cancelling, deleting ───────────────────────────────────


def _live_run_for(db: Session, company_id: UUID, period: date, exclude=None):
    query = db.query(PayRun).filter(
        PayRun.company_id == company_id,
        PayRun.period == period,
        PayRun.state != RunState.cancelled,
    )
    if exclude is not None:
        query = query.filter(PayRun.id != exclude)
    return query.first()


def create_run(
    db: Session, data: RunCreate, *, company_id: UUID, actor_id: UUID | None
) -> RunOut:
    existing = _live_run_for(db, company_id, data.period)
    if existing is not None:
        raise field_error(
            "period",
            f"There is already a pay run for {month_label(data.period)} "
            f"({RUN_STATE_LABELS[existing.state].lower()}).",
        )
    run = PayRun(
        company_id=company_id,
        period=data.period,
        pay_date=data.pay_date,
        notes=data.notes,
    )
    db.add(run)
    safe_flush(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Pay run created for {month_label(data.period)}, pay date "
            f"{day_label(data.pay_date)}."
        ),
    )
    db.expire_all()
    return get_run_out(db, run.id, company_id=company_id)


def update_run(
    db: Session,
    run_id: UUID,
    data: RunUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    require_draft(run)
    patch = data.model_dump(exclude_unset=True)
    changes = []
    if "pay_date" in patch:
        new = patch["pay_date"]
        if new is None:
            raise field_error("pay_date", "Pay date is required.")
        if new < run.period:
            raise field_error(
                "pay_date",
                "Pay date must be on or after the first day of the month paid.",
            )
        if new != run.pay_date:
            changes.append(f"Pay date: {day_label(run.pay_date)} → {day_label(new)}")
            run.pay_date = new
    if "notes" in patch and (patch["notes"] or None) != (run.notes or None):
        changes.append(f"Notes: {run.notes or '—'} → {patch['notes'] or '—'}")
        run.notes = patch["notes"]
    if changes:
        safe_flush(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=run.id,
            company_id=company_id,
            actor_id=actor_id,
            body="\n".join(changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    return get_run_out(db, run_id, company_id=company_id)


def cancel_run(
    db: Session, run_id: UUID, reason: str, *, company_id: UUID, actor_id
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    if run.state != RunState.draft:
        raise conflict(
            "Only a draft pay run can be cancelled."
            + (
                " Reopen it first."
                if run.state in (RunState.posted, RunState.paid)
                else ""
            )
        )
    run.state = RunState.cancelled
    safe_flush(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Cancelled: {reason}",
    )
    db.expire_all()
    return get_run_out(db, run_id, company_id=company_id)


CANT_DELETE = "Posted and paid pay runs can't be deleted. Reopen it first."


def _delete(db: Session, run: PayRun) -> None:
    db.delete(run)
    safe_flush(db)


def delete_run(db: Session, run_id: UUID, *, company_id: UUID) -> None:
    run = get_run(db, run_id, company_id=company_id)
    if run.state in (RunState.posted, RunState.paid):
        raise conflict(CANT_DELETE)
    _delete(db, run)
    safe_commit(db)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkDeleteResult:
    rows = (
        db.query(PayRun)
        .filter(PayRun.company_id == company_id, PayRun.id.in_(ids))
        .all()
    )
    failed = []
    deleted = 0
    for run in rows:
        if run.state in (RunState.posted, RunState.paid):
            failed.append(
                BulkDeleteFailure(id=run.id, label=run.title, reason=CANT_DELETE)
            )
            continue
        _delete(db, run)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Posting, paying, reopening ────────────────────────────────────────────────


def _manual_entry(db: Session, *, company_id, journal_id, entry_date_, ref, lines):
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    return create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=journal_id,
            date=entry_date_,
            ref=ref,
            lines=[
                JournalEntryLineCreate(
                    account_id=account_id,
                    name=name,
                    debit=amount if side == "debit" else ZERO,
                    credit=amount if side == "credit" else ZERO,
                )
                for account_id, side, amount, name in lines
            ],
        ),
        company_id=company_id,
    )


def post_run(
    db: Session, run_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    require_draft(run)
    problems = post_problems(db, run)
    if problems:
        raise conflict("Can't post yet: " + " ".join(problems))
    settings = get_settings_row(db, company_id)
    rows = journal_lines(run, settings)
    move = None
    if rows:
        move = _manual_entry(
            db,
            company_id=company_id,
            journal_id=settings.journal_id,
            entry_date_=entry_date(run),
            ref=run.title,
            lines=[
                (
                    getattr(settings, field),
                    side,
                    amount,
                    f"{run.title} — {LINE_NAMES[field]}",
                )
                for field, side, amount in rows
            ],
        )
    run.move_id = move.id if move else None
    run.state = RunState.posted
    run.posted_at = datetime.now(UTC)
    run.posted_by_id = actor_id
    safe_flush(db)
    totals = run_totals(run.payslips)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Posted{f' as journal entry {move.name}' if move else ''} on "
            f"{day_label(entry_date(run))}: gross {money(totals.gross)}, employer "
            f"SSNIT {money(totals.employer_ssnit)}, PAYE {money(totals.paye)}, "
            f"Tier 1 {money(totals.tier1)}, Tier 2 {money(totals.tier2)}, other "
            f"deductions "
            f"{money(totals.before_tax_deductions + totals.after_tax_deductions)}, "
            f"net {money(totals.net)}."
        ),
    )
    from .notices import queue_payslips

    queue_payslips(
        db, get_run(db, run_id, company_id=company_id), company_id=company_id
    )
    db.expire_all()
    return get_run_out(db, run_id, company_id=company_id)


def mark_paid(
    db: Session,
    run_id: UUID,
    data: MarkPaid,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    if run.state != RunState.posted:
        raise conflict(
            "Only a posted pay run can be marked paid."
            if run.state != RunState.paid
            else "This pay run is already paid."
        )
    if data.paid_on > today(db, company_id):
        raise field_error("paid_on", "Date paid can't be in the future.")
    if data.paid_on < run.period:
        raise field_error(
            "paid_on", "Date paid must be on or after the first day of the month paid."
        )
    journal = (
        db.query(Journal)
        .filter(Journal.id == data.journal_id, Journal.company_id == company_id)
        .first()
    )
    if journal is None:
        raise field_error("journal_id", "Journal not found.")
    if journal.type not in PAYMENT_JOURNAL_TYPES:
        raise field_error("journal_id", "Pay from a bank or cash journal.")
    account_id = journal.default_credit_account_id or journal.default_debit_account_id
    if account_id is None:
        raise field_error(
            "journal_id",
            f"The {journal.name} journal has no bank or cash account set in "
            "Accounting.",
        )
    settings = get_settings_row(db, company_id)
    net = _sum(run.payslips, "net_pay")
    move = None
    if net > 0:
        if not settings.net_payable_account_id:
            raise conflict(
                "Set the net salaries payable account in Payroll → Settings first."
            )
        name = f"{run.title} — net salaries paid"
        move = _manual_entry(
            db,
            company_id=company_id,
            journal_id=journal.id,
            entry_date_=data.paid_on,
            ref=run.title,
            lines=[
                (settings.net_payable_account_id, "debit", net, name),
                (account_id, "credit", net, name),
            ],
        )
    run.payment_move_id = move.id if move else None
    run.payment_journal_id = journal.id
    run.paid_on = data.paid_on
    run.paid_by_id = actor_id
    run.state = RunState.paid
    safe_flush(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Marked paid on {day_label(data.paid_on)} from {journal.name}: net "
            f"{money(net)}" + (f" (journal entry {move.name})." if move else ".")
        ),
    )
    db.expire_all()
    return get_run_out(db, run_id, company_id=company_id)


def _undo_move(db: Session, move_id: UUID | None, *, company_id: UUID, reason: str):
    """Undo a posting the way accounting undoes one (reset to draft, cancel):
    unmatched from any reconciliation, then removed."""
    if move_id is None:
        return None
    from api.v1.accounting.services import _unreconcile_and_delete_move

    move = (
        db.query(AccountMove)
        .filter(AccountMove.id == move_id, AccountMove.company_id == company_id)
        .first()
    )
    if move is None:
        return None
    name = move.name
    _unreconcile_and_delete_move(db, move, company_id=company_id, reason=reason)
    return name


def reopen(
    db: Session, run_id: UUID, reason: str, *, company_id: UUID, actor_id
) -> RunOut:
    run = get_run(db, run_id, company_id=company_id)
    if run.state not in (RunState.posted, RunState.paid):
        raise conflict("Only a posted or paid pay run can be reopened.")
    was = RUN_STATE_LABELS[run.state].lower()
    why = f"Pay run reopened: {reason}"
    undone = [
        n
        for n in (
            _undo_move(db, run.payment_move_id, company_id=company_id, reason=why),
            _undo_move(db, run.move_id, company_id=company_id, reason=why),
        )
        if n
    ]
    run.payment_move_id = None
    run.payment_journal_id = None
    run.paid_on = None
    run.paid_by_id = None
    run.move_id = None
    run.posted_at = None
    run.posted_by_id = None
    run.state = RunState.draft
    safe_flush(db)
    body = f"Reopened (was {was}): {reason}"
    if undone:
        body += "\nJournal entries removed: " + ", ".join(undone) + "."
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=run.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )
    db.expire_all()
    return get_run_out(db, run_id, company_id=company_id)


def email_payslips(db: Session, run_id: UUID, *, company_id: UUID) -> EmailResult:
    from .notices import queue_payslips

    run = get_run(db, run_id, company_id=company_id)
    if run.state not in (RunState.posted, RunState.paid):
        raise conflict("Post the pay run before emailing payslips.")
    if not email_enabled(PAYROLL_PAYSLIPS, company_id, db=db):
        raise conflict(
            "The 'Payslips to employees' email is switched off. An administrator "
            "can switch it on in Settings → Technical → Email Configuration."
        )
    return queue_payslips(db, run, company_id=company_id)


# ── One payslip ───────────────────────────────────────────────────────────────


def get_payslip(
    db: Session, run_id: UUID, payslip_id: UUID, *, company_id: UUID
) -> PayPayslip:
    run = get_run(db, run_id, company_id=company_id)
    slip = (
        db.query(PayPayslip)
        .filter(PayPayslip.id == payslip_id, PayPayslip.run_id == run.id)
        .first()
    )
    if slip is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Payslip not found.")
    return slip


def payslip_out(slip: PayPayslip) -> PayslipOut:
    run = slip.run
    return PayslipOut(
        id=slip.id,
        run=Ref(id=run.id, name=run.title),
        run_state=run.state,
        period=run.period,
        pay_date=run.pay_date,
        employee=Ref(id=slip.employee_id, name=slip.employee_name),
        employee_number=slip.employee_number,
        department=slip.department,
        job_title=slip.job_title,
        tax_id=slip.tax_id,
        ssnit_number=slip.ssnit_number,
        payment_method=slip.payment_method,
        bank_name=slip.bank_name,
        bank_branch=slip.bank_branch,
        bank_account_number=slip.bank_account_number,
        mobile_money_number=slip.mobile_money_number,
        ssnit_exempt=slip.ssnit_exempt,
        paye_exempt=slip.paye_exempt,
        **{f: float(getattr(slip, f)) for f in FIGURES},
        lines=[
            PayslipLine(
                kind=ln["kind"],
                name=ln["name"],
                amount_type=ln["amount_type"],
                rate=float(ln["rate"]) if ln.get("rate") is not None else None,
                amount=float(ln["amount"]),
                taxable=ln.get("taxable", False),
                before_tax=ln.get("before_tax", False),
            )
            for ln in slip.lines or []
        ],
        paye_bands=[
            PayslipBand(
                rate=float(b["rate"]), amount=float(b["amount"]), tax=float(b["tax"])
            )
            for b in slip.paye_bands or []
        ],
        emailed_at=slip.emailed_at,
        rates=run.rates,
        currency=company_currency(object_session(slip), slip.company_id),
    )


def payment_label(slip: PayPayslip) -> str:
    return PAYMENT_METHOD_LABELS[PaymentMethod(slip.payment_method)]
