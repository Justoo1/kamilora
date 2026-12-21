"""The operator console's schools, plans and settings, and a school's own
view of its subscription (Phase 15).

Operators act on accounts (``tnt_accounts``), never on a school's own rows:
what they see of a school here is counts and its history. Opening the school
itself is a support session (15e), which the school has to allow.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from api.v1.accounting.models import Account, Invoice, Journal, JournalType
from api.v1.company.models import Company
from api.v1.users.models import User
from core import apps as core_apps
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken

from . import accounts, billing
from .accounts import log, set_state
from .limits import MB, count_staff, count_students, storage_bytes
from .models import (
    STATE_LABELS,
    AccountState,
    ExportState,
    SignupVia,
    TntAccount,
    TntEvent,
    TntInvoice,
    TntPlan,
    TntSettings,
)
from .schemas import (
    AccountingOption,
    BankDetails,
    BulkDeleteFailure,
    BulkDeleteResult,
    CompanyRef,
    CoverExtend,
    EventOut,
    ExportOut,
    HoldChange,
    InvoiceOut,
    MyPlanChange,
    MySubscription,
    OpeningOptions,
    PlanChange,
    PlanIn,
    PlanOut,
    PlanRef,
    SchoolCreate,
    SchoolDetail,
    SchoolStatus,
    SettingsIn,
    SettingsOut,
    StateChange,
    UsageOut,
)

# ── Helpers ───────────────────────────────────────────────────────────────────


def _mb(size: int) -> Decimal:
    return (Decimal(size) / MB).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _plan_ref(plan: TntPlan | None) -> PlanRef | None:
    if plan is None:
        return None
    return PlanRef(id=plan.id, code=plan.code, name=plan.name)


def is_free(plan: TntPlan) -> bool:
    return not plan.base_price and not plan.per_student_price


def ensure_accounts(db: Session) -> None:
    """An account for every company that has none (a company made before
    Phase 15's migration ran, or by a test). Commits when it adds any."""
    missing = (
        db.query(Company.id)
        .outerjoin(TntAccount, TntAccount.school_id == Company.id)
        .filter(TntAccount.id.is_(None))
        .all()
    )
    for (company_id,) in missing:
        accounts.account_for(db, company_id)


def _last_active():
    return (
        select(func.max(User.last_login))
        .where(User.company_id == TntAccount.school_id, User.is_support.is_(False))
        .correlate(TntAccount)
        .scalar_subquery()
    )


def usage_for(db: Session, account: TntAccount) -> UsageOut:
    plan = account.plan
    if account.school_id is None:
        students = staff = size = 0
    else:
        students = count_students(db, account.school_id)
        staff = count_staff(db, account.school_id)
        size = storage_bytes(db, account.school_id)
    return UsageOut(
        students=students,
        staff=staff,
        storage_mb=_mb(size),
        max_students=plan.max_students if plan else None,
        max_staff=plan.max_staff if plan else None,
        max_storage_mb=plan.max_storage_mb if plan else None,
    )


def _list_item(db: Session, account: TntAccount, last_active) -> dict:
    usage = usage_for(db, account)
    return {
        "id": account.id,
        "school_id": account.school_id,
        "school_name": account.school_name,
        "plan": _plan_ref(account.plan),
        "state": account.state,
        "state_label": STATE_LABELS[account.state],
        "held": account.held,
        "covered_until": account.covered_until,
        "students": usage.students,
        "staff": usage.staff,
        "storage_mb": usage.storage_mb,
        "last_active_at": last_active,
        "created_at": account.created_at,
    }


# ── Schools ───────────────────────────────────────────────────────────────────


def schools_query(
    db: Session,
    *,
    q: str | None,
    state: AccountState | None,
    plan_id: UUID | None,
    sort: str | None,
):
    ensure_accounts(db)
    last_active = _last_active().label("last_active_at")
    query = (
        db.query(TntAccount, last_active)
        .outerjoin(TntPlan, TntPlan.id == TntAccount.plan_id)
        .filter(TntAccount.deleted_at.is_(None))
    )
    if q:
        query = query.filter(ilike_any(q, TntAccount.school_name, TntPlan.name))
    if state is not None:
        query = query.filter(TntAccount.state == state)
    if plan_id is not None:
        query = query.filter(TntAccount.plan_id == plan_id)
    columns = {
        "school_name": func.lower(TntAccount.school_name),
        "plan": func.lower(TntPlan.name),
        "state": TntAccount.state,
        "covered_until": TntAccount.covered_until,
        "last_active_at": last_active,
        "created_at": TntAccount.created_at,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=func.lower(TntAccount.school_name),
        tiebreak=TntAccount.id,
    )


def school_rows(db: Session, rows) -> list[dict]:
    return [_list_item(db, account, last_active) for account, last_active in rows]


def school_detail(db: Session, account_id: UUID) -> SchoolDetail:
    account = accounts.account_or_404(db, account_id)
    last_active = (
        db.query(func.max(User.last_login))
        .filter(User.company_id == account.school_id, User.is_support.is_(False))
        .scalar()
        if account.school_id
        else None
    )
    item = _list_item(db, account, last_active)
    admins = (
        [
            email
            for (email,) in db.query(User.email)
            .filter(
                User.company_id == account.school_id,
                User.is_admin.is_(True),
                User.is_support.is_(False),
                User.portal_kind.is_(None),
            )
            .order_by(User.email)
            .all()
        ]
        if account.school_id
        else []
    )
    events = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id)
        .order_by(TntEvent.created_at.desc(), TntEvent.id.desc())
        .limit(200)
        .all()
    )
    return SchoolDetail(
        **item,
        next_plan=_plan_ref(account.next_plan),
        state_since=account.state_since,
        state_reason=account.state_reason,
        closed_at=account.closed_at,
        delete_after=account.delete_after,
        deleted_at=account.deleted_at,
        support_until=_support_until(account),
        signed_up_via=account.signed_up_via.value,
        setup_done_at=account.setup_done_at,
        usage=usage_for(db, account),
        admins=admins,
        events=[EventOut.model_validate(e) for e in events],
        invoices=_invoices(db, account),
        billing_problems=billing.billing_problems(db),
        exports=_exports(db, account),
        is_billing_company=(
            account.school_id is not None
            and account.school_id == accounts.billing_company_id(db)
        ),
        can_delete=(
            account.state == AccountState.closed
            and account.deleted_at is None
            and account.delete_after is not None
            and accounts.today_for(db, account.school_id) >= account.delete_after
        ),
    )


def _support_until(account: TntAccount):
    """While support access is on; None once it has run out."""
    if account.support_until and account.support_until > accounts.now():
        return account.support_until
    return None


def _exports(db: Session, account: TntAccount) -> list[ExportOut]:
    from . import export

    if account.school_id is not None:
        export.give_up_stale(db, account.school_id)
    out = []
    for row in export.exports_for(db, account):
        state = row.state.value
        if row.state == ExportState.ready and not export.downloadable(row):
            state = "expired"
        out.append(
            ExportOut(
                id=row.id,
                state=state,
                requested_by_name=row.requested_by_name,
                created_at=row.created_at,
                finished_at=row.finished_at,
                expires_at=row.expires_at,
                size=row.size,
                can_download=export.downloadable(row),
            )
        )
    return out


# ── Support access, export, closing (15e) ─────────────────────────────────────


def my_support(
    db: Session, company_id: UUID, *, on: bool, actor_id: UUID
) -> MySubscription:
    from . import support

    account = accounts.account_for(db, company_id)
    if on:
        support.allow(db, account, actor_id=actor_id)
    else:
        support.withdraw(db, account, actor_id=actor_id)
    return my_subscription(db, company_id)


def my_export(db: Session, company_id: UUID, *, actor_id: UUID) -> MySubscription:
    from . import export

    account = accounts.account_for(db, company_id)
    export.request(db, account, actor_id=actor_id, by_operator=False)
    return my_subscription(db, company_id)


def operator_export(db: Session, account_id: UUID, *, actor_id: UUID) -> SchoolDetail:
    from . import export

    account = accounts.account_or_404(db, account_id)
    export.request(db, account, actor_id=actor_id, by_operator=True)
    return school_detail(db, account_id)


def close_school(
    db: Session, account_id: UUID, reason: str, *, actor_id: UUID
) -> SchoolDetail:
    from . import closing

    closing.close(
        db, accounts.account_or_404(db, account_id), reason=reason, actor_id=actor_id
    )
    return school_detail(db, account_id)


def reopen_school(
    db: Session, account_id: UUID, reason: str, *, actor_id: UUID
) -> SchoolDetail:
    from . import closing

    closing.reopen(
        db, accounts.account_or_404(db, account_id), reason=reason, actor_id=actor_id
    )
    return school_detail(db, account_id)


def delete_school(
    db: Session, account_id: UUID, name: str, *, actor_id: UUID
) -> SchoolDetail:
    from . import closing

    account = accounts.account_or_404(db, account_id)
    closing.request_delete(db, account, typed_name=name, actor_id=actor_id)
    return school_detail(db, account_id)


def _invoices(db: Session, account: TntAccount) -> list[InvoiceOut]:
    return [
        InvoiceOut.model_validate(v, from_attributes=True)
        for v in billing.invoice_views(db, account)
    ]


def issue_invoice_now(db: Session, account_id: UUID, *, actor_id: UUID) -> SchoolDetail:
    """Operator: issue the next period's invoice without waiting for the
    hourly job (whatever ``invoice_days_before`` says)."""
    account = accounts.account_or_404(db, account_id)
    _live(account)
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is closed.")
    if account.plan is None or account.covered_until is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The school has no plan to invoice."
        )
    settings = accounts.get_settings(db)
    billing.forget_cancelled(db, account)
    billing.apply_paid(db, account, actor_id=actor_id)
    safe_commit(db)
    if billing.open_invoice(db, account) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The school already has an unpaid invoice. Cancel it in Accounting to "
            "issue a new one.",
        )
    plan = billing.plan_for_next_period(account)
    if plan is not None and is_free(plan):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{plan.name} is free: there is nothing to invoice.",
        )
    row = billing.issue(
        db,
        account,
        settings,
        accounts.today_for(db, account.school_id),
        actor_id=actor_id,
    )
    if row is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Nothing to invoice: the plan is priced per student and the school has none.",
        )
    return school_detail(db, account.id)


def invoice_pdf_for(
    db: Session, account_id: UUID, tnt_invoice_id: UUID
) -> tuple[bytes, str]:
    account = accounts.account_or_404(db, account_id)
    row = billing.school_invoice(db, account, tnt_invoice_id)
    invoice = db.get(Invoice, row.invoice_id)
    return billing.invoice_pdf(db, row), (invoice.number if invoice else "invoice")


def _live(account: TntAccount) -> None:
    if account.deleted_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This school's data has been deleted."
        )


def change_plan(
    db: Session, account_id: UUID, data: PlanChange, *, actor_id: UUID
) -> SchoolDetail:
    account = accounts.account_or_404(db, account_id)
    _live(account)
    plan = None
    if data.plan_id is not None:
        plan = db.get(TntPlan, data.plan_id)
        if plan is None:
            raise field_error("plan_id", "Plan not found.")
    old = account.plan.name if account.plan else "No plan"
    new = plan.name if plan else "No plan"
    if data.at_next_period and account.plan_id is not None:
        account.next_plan_id = plan.id if plan else None
        log(
            db,
            account,
            "plan",
            f"Plan from the next period: {new} (now {old}). {data.reason}",
            actor_id=actor_id,
            visible_to_school=True,
        )
    else:
        account.plan_id = plan.id if plan else None
        account.next_plan_id = None
        if plan is None:
            account.covered_until = None
        elif account.covered_until is None:
            # A school with no plan gets a first period from today (a trial
            # when the plan has one).
            start = accounts.today_for(db, account.school_id)
            if plan.trial_days and account.state == AccountState.active:
                account.covered_until = start + timedelta(days=plan.trial_days)
                set_state(
                    db,
                    account,
                    AccountState.trial,
                    reason=f"Trial of {plan.name}",
                    actor_id=actor_id,
                )
            else:
                account.covered_until = add_months(start, plan.period_months)
        log(
            db,
            account,
            "plan",
            f"Plan: {old} → {new}. {data.reason}",
            actor_id=actor_id,
            visible_to_school=True,
        )
    safe_commit(db)
    accounts.forget(account.school_id)
    return school_detail(db, account.id)


def change_state(
    db: Session, account_id: UUID, data: StateChange, *, actor_id: UUID
) -> SchoolDetail:
    account = accounts.account_or_404(db, account_id)
    _live(account)
    if account.state == AccountState.closed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This school is closed. Reopen it before changing its state.",
        )
    changed = set_state(db, account, data.state, reason=data.reason, actor_id=actor_id)
    if account.held != data.hold:
        account.held = data.hold
        log(
            db,
            account,
            "hold",
            (
                "Held: the daily job leaves the state alone."
                if data.hold
                else "Released: the daily job manages the state again."
            ),
            actor_id=actor_id,
        )
    elif not changed:
        raise field_error("state", f"The school is already {STATE_LABELS[data.state]}.")
    safe_commit(db)
    return school_detail(db, account.id)


def change_hold(
    db: Session, account_id: UUID, data: HoldChange, *, actor_id: UUID
) -> SchoolDetail:
    account = accounts.account_or_404(db, account_id)
    _live(account)
    if account.held == data.held:
        raise field_error(
            "held", "The school is already held." if data.held else "It is not held."
        )
    account.held = data.held
    log(
        db,
        account,
        "hold",
        (
            f"Held: the daily job leaves the state alone. {data.reason}"
            if data.held
            else f"Released: the daily job manages the state again. {data.reason}"
        ),
        actor_id=actor_id,
    )
    safe_commit(db)
    return school_detail(db, account.id)


def extend_cover(
    db: Session, account_id: UUID, data: CoverExtend, *, actor_id: UUID
) -> SchoolDetail:
    """Move the date the school is covered until (a longer trial, a goodwill
    month). A later date brings a read-only or switched-off school back."""
    account = accounts.account_or_404(db, account_id)
    _live(account)
    if account.plan_id is None:
        raise field_error("until", "Give the school a plan first.")
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is closed.")
    today = accounts.today_for(db, account.school_id)
    if data.until < today:
        raise field_error("until", "Covered until can't be in the past.")
    before = account.covered_until
    account.covered_until = data.until
    account.notices_sent = []
    what = "Trial" if account.state == AccountState.trial else "Covered"
    log(
        db,
        account,
        "cover",
        f"{what} until {accounts.day_text(data.until)}"
        f"{f' (was {accounts.day_text(before)})' if before else ''}. {data.reason}",
        actor_id=actor_id,
        visible_to_school=True,
    )
    if account.state in (AccountState.read_only, AccountState.off) and not account.held:
        from .lifecycle import working_state

        set_state(
            db,
            account,
            working_state(db, account),
            reason=data.reason,
            actor_id=actor_id,
        )
    safe_commit(db)
    return school_detail(db, account.id)


def add_months(start: date, months: int) -> date:
    """The same day ``months`` later, the month's last day when it is shorter
    (31 Jan + 1 month = 28/29 Feb)."""
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


# ── Plans ─────────────────────────────────────────────────────────────────────


def _plan_out(db: Session, plan: TntPlan) -> PlanOut:
    schools = (
        db.query(func.count(TntAccount.id))
        .filter(
            or_(TntAccount.plan_id == plan.id, TntAccount.next_plan_id == plan.id),
            TntAccount.deleted_at.is_(None),
        )
        .scalar()
        or 0
    )
    out = PlanOut.model_validate(plan)
    out.schools = schools
    out.is_free = is_free(plan)
    out.currency = accounts.billing_currency(db)
    return out


def plans_query(db: Session, *, q: str | None, active: bool | None, sort: str | None):
    query = db.query(TntPlan)
    if q:
        query = query.filter(
            ilike_any(q, TntPlan.code, TntPlan.name, TntPlan.description)
        )
    if active is not None:
        query = query.filter(TntPlan.active.is_(active))
    columns = {
        "sort": TntPlan.sort,
        "code": func.lower(TntPlan.code),
        "name": func.lower(TntPlan.name),
        "period_months": TntPlan.period_months,
        "base_price": TntPlan.base_price,
        "per_student_price": TntPlan.per_student_price,
        "active": TntPlan.active,
        "public": TntPlan.public,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[TntPlan.sort, func.lower(TntPlan.name)],
        tiebreak=TntPlan.id,
    )


def plan_rows(db: Session, rows) -> list[PlanOut]:
    return [_plan_out(db, plan) for plan in rows]


def get_plan(db: Session, plan_id: UUID) -> PlanOut:
    return _plan_out(db, _plan_or_404(db, plan_id))


def _plan_or_404(db: Session, plan_id: UUID) -> TntPlan:
    plan = db.get(TntPlan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found.")
    return plan


def _apply_plan(db: Session, plan: TntPlan, data: PlanIn) -> None:
    if name_taken(
        db, TntPlan.name, data.name, exclude_id=plan.id, id_column=TntPlan.id
    ):
        raise field_error("name", f"A plan named '{data.name}' already exists.")
    holder_query = db.query(TntPlan).filter(
        func.lower(TntPlan.code) == data.code.lower()
    )
    if plan.id is not None:
        holder_query = holder_query.filter(TntPlan.id != plan.id)
    code_holder = holder_query.first()
    if code_holder is not None:
        raise field_error(
            "code", f"Code {data.code} is already used by the plan {code_holder.name}."
        )
    try:
        apps = core_apps.clean_installed_apps(data.apps)
    except core_apps.InvalidAppId as exc:
        raise field_error("apps", f"{exc}.") from exc
    values = data.model_dump()
    values["apps"] = apps
    for key, value in values.items():
        setattr(plan, key, value)


def create_plan(db: Session, data: PlanIn) -> PlanOut:
    plan = TntPlan()
    _apply_plan(db, plan, data)
    db.add(plan)
    safe_commit(db)
    db.refresh(plan)
    return _plan_out(db, plan)


def update_plan(db: Session, plan_id: UUID, data: PlanIn) -> PlanOut:
    plan = _plan_or_404(db, plan_id)
    _apply_plan(db, plan, data)
    safe_commit(db)
    db.refresh(plan)
    accounts.forget()
    return _plan_out(db, plan)


def _plan_in_use(db: Session, plan: TntPlan) -> str | None:
    schools = (
        db.query(func.count(TntAccount.id))
        .filter(or_(TntAccount.plan_id == plan.id, TntAccount.next_plan_id == plan.id))
        .scalar()
        or 0
    )
    if schools:
        return (
            f"{plan.name} is the plan of {schools} "
            f"school{'s' if schools != 1 else ''}. Make it inactive instead."
        )
    invoices = (
        db.query(func.count(TntInvoice.id))
        .filter(TntInvoice.plan_id == plan.id)
        .scalar()
        or 0
    )
    if invoices:
        return (
            f"{plan.name} has been invoiced ({invoices} "
            f"invoice{'s' if invoices != 1 else ''}). Make it inactive instead."
        )
    default = (
        db.query(TntSettings.id).filter(TntSettings.default_plan_id == plan.id).first()
    )
    if default is not None:
        return f"{plan.name} is the default plan for sign-up. Pick another first."
    return None


def delete_plan(db: Session, plan_id: UUID) -> None:
    plan = _plan_or_404(db, plan_id)
    problem = _plan_in_use(db, plan)
    if problem:
        raise HTTPException(status.HTTP_409_CONFLICT, problem)
    db.delete(plan)
    safe_commit(db)


def bulk_delete_plans(db: Session, ids: list[UUID]) -> BulkDeleteResult:
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for plan_id in dict.fromkeys(ids):
        plan = db.get(TntPlan, plan_id)
        if plan is None:
            failed.append(BulkDeleteFailure(id=plan_id, label="?", reason="Not found."))
            continue
        problem = _plan_in_use(db, plan)
        if problem:
            failed.append(
                BulkDeleteFailure(id=plan.id, label=plan.name, reason=problem)
            )
            continue
        db.delete(plan)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Settings ──────────────────────────────────────────────────────────────────


def settings_out(db: Session) -> SettingsOut:
    row = accounts.get_settings(db)
    out = SettingsOut.model_validate(row)
    out.companies = [
        CompanyRef(id=c.id, name=c.company_name)
        for c in db.query(Company).order_by(func.lower(Company.company_name)).all()
    ]
    out.plans = [
        PlanRef(id=p.id, code=p.code, name=p.name)
        for p in db.query(TntPlan)
        .filter(TntPlan.active.is_(True))
        .order_by(TntPlan.sort, func.lower(TntPlan.name))
        .all()
    ]
    if row.billing_company_id:
        out.income_accounts = [
            AccountingOption(id=a.id, code=a.code, name=a.name)
            for a in billing.income_account_options(db, row.billing_company_id)
        ]
        out.sales_journals = [
            AccountingOption(id=j.id, code=j.code, name=j.name)
            for j in billing.sales_journal_options(db, row.billing_company_id)
        ]
    out.billing_problems = billing.billing_problems(db, row)
    out.online_ready = billing.online_ready(db)
    out.billing_company_locked = (
        row.billing_company_id is not None
        and db.query(TntInvoice.id).first() is not None
    )
    return out


def update_settings(db: Session, data: SettingsIn) -> SettingsOut:
    row = accounts.get_settings(db)
    if data.billing_company_id and db.get(Company, data.billing_company_id) is None:
        raise field_error("billing_company_id", "Company not found.")
    if (
        row.billing_company_id is not None
        and data.billing_company_id != row.billing_company_id
        and db.query(TntInvoice.id).first() is not None
    ):
        # The invoices, their payments and each school's customer contact
        # live in the billing company's books: another company can't take
        # them over.
        raise field_error(
            "billing_company_id",
            "Invoices have been issued from this company, so the billing company "
            "can't change.",
        )
    problems: dict[str, str] = {}
    if data.income_account_id:
        account = db.get(Account, data.income_account_id)
        if account is None or account.company_id != data.billing_company_id:
            problems["income_account_id"] = (
                "Choose an income account of the billing company."
            )
    if data.journal_id:
        journal = db.get(Journal, data.journal_id)
        if (
            journal is None
            or journal.company_id != data.billing_company_id
            or journal.type != JournalType.sales
        ):
            problems["journal_id"] = "Choose a sales journal of the billing company."
    if problems:
        from .opening import fields_error

        raise fields_error(problems)
    if data.default_plan_id:
        plan = db.get(TntPlan, data.default_plan_id)
        if plan is None:
            raise field_error("default_plan_id", "Plan not found.")
        if not plan.active:
            raise field_error("default_plan_id", "The default plan must be active.")
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    safe_commit(db)
    return settings_out(db)


# ── The school's own view ─────────────────────────────────────────────────────


def _days_left(db: Session, account: TntAccount) -> int | None:
    if account.covered_until is None:
        return None
    return (account.covered_until - accounts.today_for(db, account.school_id)).days


def my_subscription(db: Session, company_id: UUID) -> MySubscription:
    account = accounts.account_for(db, company_id)
    events = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id, TntEvent.visible_to_school.is_(True))
        .order_by(TntEvent.created_at.desc(), TntEvent.id.desc())
        .limit(100)
        .all()
    )
    return MySubscription(
        state=account.state,
        state_label=STATE_LABELS[account.state],
        state_reason=account.state_reason,
        covered_until=account.covered_until,
        days_left=_days_left(db, account),
        plan=_plan_out(db, account.plan) if account.plan else None,
        next_plan=_plan_ref(account.next_plan),
        usage=usage_for(db, account),
        support_until=(
            account.support_until
            if account.support_until and account.support_until > accounts.now()
            else None
        ),
        events=[EventOut.model_validate(e) for e in events],
        invoices=_invoices(db, account),
        plans=[
            _plan_out(db, p)
            for p in db.query(TntPlan)
            .filter(
                TntPlan.active.is_(True),
                (TntPlan.public.is_(True)) | (TntPlan.id == account.plan_id),
            )
            .order_by(TntPlan.sort, func.lower(TntPlan.name))
            .all()
        ],
        can_pay_online=billing.online_ready(db),
        bank_details=(
            BankDetails(**details) if (details := billing.bank_details(db)) else None
        ),
        exports=_exports(db, account),
        closed_at=account.closed_at,
        delete_after=account.delete_after,
    )


def my_change_plan(
    db: Session, company_id: UUID, data: MyPlanChange, *, actor_id: UUID
) -> MySubscription:
    """A school's administrator chooses a plan offered at sign-up. On trial
    it applies at once; otherwise from the next period. An unpaid invoice
    for the next period at the old price is cancelled, so the next run
    issues it at the new one (one partly paid is kept: the change then
    waits a period more)."""
    account = accounts.account_for(db, company_id)
    _live(account)
    if account.state == AccountState.closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school is closed.")
    if account.plan_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This school has no plan: it isn't billed. Ask the people who run the "
            "server to change that.",
        )
    plan = db.get(TntPlan, data.plan_id)
    if (
        plan is None
        or not plan.active
        or (not plan.public and plan.id != account.plan_id)
    ):
        raise field_error("plan_id", "Choose one of the plans offered.")
    if plan.id == (account.next_plan_id or account.plan_id):
        return my_subscription(db, company_id)
    old = account.plan.name
    if account.state == AccountState.trial:
        account.plan_id = plan.id
        account.next_plan_id = None
        log(
            db,
            account,
            "plan",
            f"Plan: {old} → {plan.name}.",
            actor_id=actor_id,
            visible_to_school=True,
        )
    else:
        staying = plan.id == account.plan_id
        dropped = account.next_plan.name if account.next_plan else None
        account.next_plan_id = None if staying else plan.id
        log(
            db,
            account,
            "plan",
            f"The plan stays {old}: the change to {dropped} is off."
            if staying
            else f"Plan from the next period: {plan.name} (now {old}).",
            actor_id=actor_id,
            visible_to_school=True,
        )
    safe_commit(db)
    billing.cancel_unpaid_for_change(db, account, actor_id=actor_id)
    return my_subscription(db, company_id)


def school_status(db: Session, user: User) -> SchoolStatus | None:
    """For ``/users/me``. None for an account with no company."""
    if user.company_id is None:
        return None
    account = accounts.find_account(db, user.company_id)
    if account is None:
        return SchoolStatus(
            state=AccountState.active,
            state_label=STATE_LABELS[AccountState.active],
        )
    support_on = bool(account.support_until and account.support_until > accounts.now())
    setup_done = (
        account.setup_done_at is not None or account.signed_up_via == SignupVia.existing
    )
    return SchoolStatus(
        setup_done=setup_done,
        state=account.state,
        state_label=STATE_LABELS[account.state],
        trial_days_left=(
            _days_left(db, account) if account.state == AccountState.trial else None
        ),
        covered_until=account.covered_until,
        support_session=bool(user.is_support),
        support_until=account.support_until if support_on else None,
    )


# ── Opening a school from the console (15c) ───────────────────────────────────


def opening_options(db: Session) -> OpeningOptions:
    from . import opening

    default = opening.default_plan(db)
    return OpeningOptions(
        countries=[
            {
                "key": c.key,
                "label": c.name,
                "currency": c.currency,
                "timezone": c.timezone,
                "date_format": c.date_format,
            }
            for c in opening.COUNTRIES
        ],
        levels=[{"key": lv.key, "label": lv.label} for lv in opening.LEVELS],
        date_formats=list(opening.DATE_FORMATS),
        plans=[
            PlanRef(id=p.id, code=p.code, name=p.name)
            for p in db.query(TntPlan)
            .filter(TntPlan.active.is_(True))
            .order_by(TntPlan.sort, func.lower(TntPlan.name))
            .all()
        ],
        default_plan_id=default.id if default else None,
    )


def create_school(db: Session, data: SchoolCreate, *, actor_id: UUID) -> SchoolDetail:
    """An operator opens a school. Its administrator is invited (an
    activation email, as for any new staff account)."""
    from . import opening

    if data.level not in opening.LEVELS_BY_KEY:
        raise field_error("level", "Choose what the school teaches.")
    place = opening.place_from(
        data.country,
        country_name=data.country_name,
        currency=data.currency,
        timezone=data.timezone,
        date_format=data.date_format,
    )
    plan = None
    if data.plan_id is not None:
        plan = db.get(TntPlan, data.plan_id)
        if plan is None or not plan.active:
            raise field_error("plan_id", "Choose an active plan.")
    if opening.email_taken(db, data.admin_email):
        raise field_error(
            "admin_email",
            "This email address already has an account. Use another address.",
        )
    company, account = opening.open_school(
        db,
        name=data.school_name,
        place=place,
        school_type=opening.LEVELS_BY_KEY[data.level].school_type,
        plan=plan,
        via=SignupVia.operator,
        actor_id=actor_id,
    )
    opening.invite(
        db,
        company.id,
        email=data.admin_email,
        full_name=data.admin_name,
        role="administrator",
        actor_id=actor_id,
    )
    return school_detail(db, account.id)
