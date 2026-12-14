"""Employee pay profiles and their salary components.

One profile per employee: basic monthly salary, TIN or Ghana Card number,
SSNIT number, how they are paid, SSNIT and PAYE exemptions, on the payroll
or not, and their allowances and deductions. A profile is saved whole (its
components replace the old ones) with one audit entry listing every change,
old → new. Changing a profile never touches a posted run: payslips are
frozen copies.

A profile whose employee has payslips can't be deleted (take them off the
payroll instead); one without is deleted with a note on the employee's own
thread (no pay figures, since Employee Users read that thread).
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.v1.hr.models import Department, Employee, EmployeeStatus
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort

from ..models import (
    AmountType,
    ComponentKind,
    PayEmployeeProfile,
    PaymentMethod,
    PayPayslip,
    PayRun,
    PaySalaryComponent,
    RunState,
)
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    ComponentIn,
    ComponentOut,
    EmployeeOption,
    ProfileCreate,
    ProfileListItem,
    ProfileOut,
    ProfileUpdate,
)
from .common import (
    PAYMENT_METHOD_LABELS,
    conflict,
    employee_name,
    employee_ref,
    fields_error,
    get_or_404,
    get_or_422,
    money,
    post_note,
    rate_text,
    yes_no,
)

RES_MODEL = PayEmployeeProfile.__chatter_model__

TEXT_FIELDS = {
    "tax_id": "TIN / Ghana Card number",
    "ssnit_number": "SSNIT number",
    "bank_name": "Bank",
    "bank_branch": "Branch",
    "bank_account_number": "Account number",
    "mobile_money_number": "Mobile money number",
}
FLAG_FIELDS = {
    "ssnit_exempt": "SSNIT exempt",
    "paye_exempt": "PAYE exempt",
    "on_payroll": "On payroll",
}


def get_profile(db: Session, profile_id: UUID, *, company_id: UUID):
    return get_or_404(
        db, PayEmployeeProfile, profile_id, company_id=company_id, label="Pay profile"
    )


def _department(emp: Employee) -> str | None:
    return emp.department.name if emp.department is not None else None


def _component_out(c: PaySalaryComponent) -> ComponentOut:
    return ComponentOut(
        id=c.id,
        kind=c.kind,
        name=c.name,
        amount_type=c.amount_type,
        amount=float(c.amount),
        taxable=c.taxable,
        before_tax=c.before_tax,
        start_month=c.start_month,
        end_month=c.end_month,
    )


def profile_out(profile: PayEmployeeProfile) -> ProfileOut:
    emp = profile.employee
    return ProfileOut(
        id=profile.id,
        employee=employee_ref(emp),
        employee_number=emp.employee_number,
        department=_department(emp),
        job_title=emp.job_title,
        employee_active=emp.status != EmployeeStatus.inactive,
        basic_salary=float(profile.basic_salary),
        tax_id=profile.tax_id,
        ssnit_number=profile.ssnit_number,
        payment_method=profile.payment_method,
        bank_name=profile.bank_name,
        bank_branch=profile.bank_branch,
        bank_account_number=profile.bank_account_number,
        mobile_money_number=profile.mobile_money_number,
        ssnit_exempt=profile.ssnit_exempt,
        paye_exempt=profile.paye_exempt,
        on_payroll=profile.on_payroll,
        components=[
            _component_out(c)
            for c in sorted(profile.components, key=lambda c: c.sequence)
        ],
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def get_profile_out(db: Session, profile_id: UUID, *, company_id: UUID) -> ProfileOut:
    return profile_out(get_profile(db, profile_id, company_id=company_id))


# ── The list ──────────────────────────────────────────────────────────────────


def profiles_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    on_payroll: bool | None = None,
    payment_method: PaymentMethod | None = None,
    sort: str | None = None,
):
    query = (
        db.query(PayEmployeeProfile)
        .join(Employee, Employee.id == PayEmployeeProfile.employee_id)
        .outerjoin(Department, Department.id == Employee.department_id)
        .filter(PayEmployeeProfile.company_id == company_id)
    )
    cond = ilike_any(
        q,
        Employee.first_name,
        Employee.last_name,
        func.concat(Employee.first_name, " ", Employee.last_name),
        Employee.employee_number,
        PayEmployeeProfile.tax_id,
        PayEmployeeProfile.ssnit_number,
        Department.name,
    )
    if cond is not None:
        query = query.filter(cond)
    if on_payroll is not None:
        query = query.filter(PayEmployeeProfile.on_payroll.is_(on_payroll))
    if payment_method is not None:
        query = query.filter(PayEmployeeProfile.payment_method == payment_method)
    columns = {
        "employee": func.lower(
            func.concat(Employee.last_name, " ", Employee.first_name)
        ),
        "employee_number": func.lower(Employee.employee_number),
        "department": func.lower(Department.name),
        "basic_salary": PayEmployeeProfile.basic_salary,
        "payment_method": PayEmployeeProfile.payment_method,
        "on_payroll": PayEmployeeProfile.on_payroll,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[func.lower(Employee.last_name), func.lower(Employee.first_name)],
        tiebreak=PayEmployeeProfile.id,
    )


def decorate(db: Session, rows: list[PayEmployeeProfile]) -> list[ProfileListItem]:
    ids = [r.id for r in rows]
    counts: dict[tuple[UUID, ComponentKind], int] = {}
    if ids:
        for profile_id, kind, n in (
            db.query(
                PaySalaryComponent.profile_id,
                PaySalaryComponent.kind,
                func.count(PaySalaryComponent.id),
            )
            .filter(PaySalaryComponent.profile_id.in_(ids))
            .group_by(PaySalaryComponent.profile_id, PaySalaryComponent.kind)
        ):
            counts[(profile_id, kind)] = n
    out = []
    for r in rows:
        emp = r.employee
        out.append(
            ProfileListItem(
                id=r.id,
                employee=employee_ref(emp),
                employee_number=emp.employee_number,
                department=_department(emp),
                employee_active=emp.status != EmployeeStatus.inactive,
                basic_salary=float(r.basic_salary),
                payment_method=r.payment_method,
                on_payroll=r.on_payroll,
                ssnit_exempt=r.ssnit_exempt,
                paye_exempt=r.paye_exempt,
                allowances=counts.get((r.id, ComponentKind.allowance), 0),
                deductions=counts.get((r.id, ComponentKind.deduction), 0),
            )
        )
    return out


def employee_options(
    db: Session, *, company_id: UUID, q: str | None = None, limit: int = 50
) -> list[EmployeeOption]:
    """Employees with no pay profile yet (not inactive), for the new-profile
    picker."""
    has_profile = select(PayEmployeeProfile.employee_id).where(
        PayEmployeeProfile.company_id == company_id
    )
    query = (
        db.query(Employee)
        .outerjoin(Department, Department.id == Employee.department_id)
        .filter(
            Employee.company_id == company_id,
            Employee.status != EmployeeStatus.inactive,
            Employee.id.notin_(has_profile),
        )
    )
    cond = ilike_any(
        q,
        Employee.first_name,
        Employee.last_name,
        func.concat(Employee.first_name, " ", Employee.last_name),
        Employee.employee_number,
    )
    if cond is not None:
        query = query.filter(cond)
    rows = (
        query.order_by(
            func.lower(Employee.last_name), func.lower(Employee.first_name), Employee.id
        )
        .limit(limit)
        .all()
    )
    return [
        EmployeeOption(
            id=e.id,
            name=employee_name(e),
            employee_number=e.employee_number,
            department=_department(e),
        )
        for e in rows
    ]


# ── Saving ────────────────────────────────────────────────────────────────────


def _clear_unused_details(data: ProfileCreate | ProfileUpdate) -> dict:
    """The profile's own fields, with the payment details the method doesn't
    use dropped (a bank account on a cash profile would print on the bank
    list)."""
    values = data.model_dump(exclude={"components", "employee_id"})
    if data.payment_method != PaymentMethod.bank:
        values.update(bank_name=None, bank_branch=None, bank_account_number=None)
    if data.payment_method != PaymentMethod.mobile_money:
        values["mobile_money_number"] = None
    return values


def _component_text(c) -> str:
    """ "Housing allowance 10% of basic, taxable, Jan 2026–Dec 2026"."""
    if c.amount_type == AmountType.percent:
        amount = f"{rate_text(c.amount)} of basic"
    else:
        amount = money(c.amount)
    if c.kind == ComponentKind.allowance:
        flag = "taxable" if c.taxable else "not taxable"
    else:
        flag = "before tax" if c.before_tax else "after tax"
    window = ""
    if c.start_month or c.end_month:
        start = f"{c.start_month:%b %Y}" if c.start_month else "…"
        end = f"{c.end_month:%b %Y}" if c.end_month else "…"
        window = f", {start}–{end}"
    kind = "allowance" if c.kind == ComponentKind.allowance else "deduction"
    return f"{c.name} ({kind}) {amount}, {flag}{window}"


def _component_key(c) -> tuple:
    return (
        ComponentKind(c.kind),
        c.name,
        AmountType(c.amount_type),
        Decimal(c.amount).quantize(Decimal("0.01")),
        bool(c.taxable) if c.kind == ComponentKind.allowance else True,
        bool(c.before_tax) if c.kind == ComponentKind.deduction else False,
        c.start_month,
        c.end_month,
    )


def _apply_components(
    profile: PayEmployeeProfile, components: list[ComponentIn]
) -> list[str]:
    """Replace the components; return the audit lines (added / removed)."""
    old = sorted(profile.components, key=lambda c: c.sequence)
    old_keys = [_component_key(c) for c in old]
    new_keys = [_component_key(c) for c in components]
    if old_keys == new_keys:
        return []
    removed = [c for c, k in zip(old, old_keys, strict=True) if k not in new_keys]
    added = [c for c, k in zip(components, new_keys, strict=True) if k not in old_keys]
    lines = [f"Removed: {_component_text(c)}" for c in removed]
    lines += [f"Added: {_component_text(c)}" for c in added]
    if not lines:
        lines.append("Components reordered.")
    profile.components.clear()
    for index, c in enumerate(components):
        profile.components.append(
            PaySalaryComponent(
                company_id=profile.company_id,
                sequence=index,
                kind=c.kind,
                name=c.name,
                amount_type=c.amount_type,
                amount=c.amount,
                taxable=c.taxable if c.kind == ComponentKind.allowance else True,
                before_tax=c.before_tax if c.kind == ComponentKind.deduction else False,
                start_month=c.start_month,
                end_month=c.end_month,
            )
        )
    return lines


def _check_payment(data: ProfileCreate | ProfileUpdate) -> None:
    problems = data.payment_problems()
    if problems:
        raise fields_error(problems)


def create_profile(
    db: Session, data: ProfileCreate, *, company_id: UUID, actor_id: UUID | None
) -> ProfileOut:
    _check_payment(data)
    emp = get_or_422(
        db,
        Employee,
        data.employee_id,
        company_id=company_id,
        label="Employee",
        field="employee_id",
    )
    existing = (
        db.query(PayEmployeeProfile)
        .filter(PayEmployeeProfile.employee_id == emp.id)
        .first()
    )
    if existing is not None:
        from core.validators import field_error

        raise field_error(
            "employee_id", f"{employee_name(emp)} already has a pay profile."
        )
    profile = PayEmployeeProfile(company_id=company_id, employee_id=emp.id)
    for key, value in _clear_unused_details(data).items():
        setattr(profile, key, value)
    db.add(profile)
    safe_flush(db)
    _apply_components(profile, data.components)
    safe_flush(db)
    n = len(data.components)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=profile.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Pay profile created: basic salary {money(data.basic_salary)}, paid by "
            f"{PAYMENT_METHOD_LABELS[data.payment_method].lower()}, "
            f"{'on' if data.on_payroll else 'not on'} the payroll, "
            f"{n} component{'s' if n != 1 else ''}."
        ),
    )
    db.expire_all()
    return get_profile_out(db, profile.id, company_id=company_id)


def update_profile(
    db: Session,
    profile_id: UUID,
    data: ProfileUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> ProfileOut:
    profile = get_profile(db, profile_id, company_id=company_id)
    _check_payment(data)
    values = _clear_unused_details(data)
    changes: list[str] = []
    if Decimal(profile.basic_salary) != values["basic_salary"]:
        changes.append(
            f"Basic salary: {money(profile.basic_salary)} → "
            f"{money(values['basic_salary'])}"
        )
    if profile.payment_method != values["payment_method"]:
        changes.append(
            f"Payment method: {PAYMENT_METHOD_LABELS[profile.payment_method]} → "
            f"{PAYMENT_METHOD_LABELS[values['payment_method']]}"
        )
    for field, label in TEXT_FIELDS.items():
        old, new = getattr(profile, field) or None, values[field] or None
        if old != new:
            changes.append(f"{label}: {old or '—'} → {new or '—'}")
    for field, label in FLAG_FIELDS.items():
        old, new = getattr(profile, field), values[field]
        if old != new:
            changes.append(f"{label}: {yes_no(old)} → {yes_no(new)}")
    for key, value in values.items():
        setattr(profile, key, value)
    component_lines = _apply_components(profile, data.components)
    if component_lines:
        changes += component_lines
        # A component change alone touches no profile column: move the
        # profile's timestamp so "changed since computed" sees it.
        profile.updated_at = func.now()
    if changes:
        safe_flush(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=profile.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Pay profile changed:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    return get_profile_out(db, profile.id, company_id=company_id)


# ── Deleting ──────────────────────────────────────────────────────────────────


def _payslip_runs(db: Session, employee_id: UUID) -> int:
    return (
        db.query(func.count(func.distinct(PayPayslip.run_id)))
        .join(PayRun, PayRun.id == PayPayslip.run_id)
        .filter(
            PayPayslip.employee_id == employee_id,
            PayRun.state != RunState.cancelled,
        )
        .scalar()
        or 0
    )


def _refusal(db: Session, profile: PayEmployeeProfile) -> str | None:
    runs = _payslip_runs(db, profile.employee_id)
    if runs:
        return (
            f"{profile.title} has payslips in {runs} pay run{'s' if runs != 1 else ''}, "
            "so the pay profile can't be deleted. Take them off the payroll instead."
        )
    return None


def _delete(
    db: Session, profile: PayEmployeeProfile, *, company_id: UUID, actor_id
) -> None:
    employee_id = profile.employee_id
    # Payslips of cancelled runs still point at the employee, not the
    # profile, so they stay.
    db.delete(profile)
    safe_flush(db)
    post_note(
        db,
        res_model=Employee.__chatter_model__,
        res_id=employee_id,
        company_id=company_id,
        actor_id=actor_id,
        body="Pay profile deleted in Payroll.",
    )


def delete_profile(
    db: Session, profile_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    profile = get_profile(db, profile_id, company_id=company_id)
    reason = _refusal(db, profile)
    if reason:
        raise conflict(reason)
    _delete(db, profile, company_id=company_id, actor_id=actor_id)


def bulk_delete(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id: UUID | None
) -> BulkDeleteResult:
    rows = (
        db.query(PayEmployeeProfile)
        .filter(
            PayEmployeeProfile.company_id == company_id,
            PayEmployeeProfile.id.in_(ids),
        )
        .all()
    )
    failed = []
    deleted = 0
    for profile in rows:
        reason = _refusal(db, profile)
        if reason:
            failed.append(
                BulkDeleteFailure(id=profile.id, label=profile.title, reason=reason)
            )
            continue
        _delete(db, profile, company_id=company_id, actor_id=actor_id)
        deleted += 1
    return BulkDeleteResult(deleted=deleted, failed=failed)
