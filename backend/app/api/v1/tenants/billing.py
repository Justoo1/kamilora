"""Billing the schools (Phase 15d).

Each school is a customer of the billing company (``tnt_settings``), and its
subscription invoice is a real Accounting invoice there: the plan's base price
plus its price per student times the school's active students, for the
plan's period. The hourly job (``lifecycle.run``) calls :func:`cycle` for
each school:

1. **Apply what is paid.** A ``tnt_invoices`` row whose Accounting invoice is
   paid moves the school's ``covered_until`` to the end of its period, once
   (``applied_at``). A school on trial becomes active; a read-only or
   switched-off school works again (the state step sees it covered).
2. **Roll the plan.** When a paid period starts, its plan becomes the
   school's plan (a change chosen "from the next period").
3. **Issue the next invoice** ``invoice_days_before`` days before
   ``covered_until`` (or at once when it has passed): posted in the billing
   company's sales journal, emailed with its PDF to the school's
   administrators, shown on Settings → Subscription. Free plans and held or
   closed schools get none.

A payment recorded by hand in the billing company's Accounting is picked up
by the next run, or at once with the operator's "Check now". A school pays
online through the billing company's own gateway (purpose ``subscription``):
the payment is registered against the invoice and applied at once; anything
paid beyond what was owed is held as credit, as for fees.

An invoice cancelled in Accounting is forgotten here, so the next run
issues that period's invoice again (the way to correct one).

Closing a school never cancels its invoices (decided 2026-12-21): an unpaid
one stays open in the billing company's books for a school that returns. A
closed school is skipped here, so a payment made meanwhile is applied when it
is reopened. Writing one off is done by hand in Accounting.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.accounting import services as accounting
from api.v1.accounting.models import (
    Account,
    AccountType,
    Invoice,
    InvoiceStatus,
    Journal,
    JournalType,
    Payment,
    PaymentState,
)
from api.v1.accounting.schemas import (
    InvoiceCreate,
    InvoiceLineCreate,
    PaymentCreate,
    ResetOrCancelInput,
)
from api.v1.online_payments.purposes import Booking, Purpose, register_purpose
from core.config import config
from core.db import safe_commit

from . import accounts
from .models import AccountState, TntAccount, TntInvoice, TntPlan, TntSettings

_log = logging.getLogger(__name__)

PURPOSE = "subscription"
ZERO = Decimal("0")
CENT = Decimal("0.01")


def q2(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def money(value, currency: str) -> str:
    return f"{currency} {q2(value):,.2f}"


# ── Is billing set up ─────────────────────────────────────────────────────────


def billing_problems(db: Session, settings: TntSettings | None = None) -> list[str]:
    """What stops invoices being issued, in words; empty when ready."""
    settings = settings or accounts.get_settings(db)
    company_id = settings.billing_company_id
    if company_id is None:
        return ["Choose the billing company (the one that runs the server)."]
    problems: list[str] = []
    account = (
        db.get(Account, settings.income_account_id)
        if settings.income_account_id
        else None
    )
    if account is None or account.company_id != company_id:
        problems.append("Choose the income account subscriptions are booked to.")
    journal = db.get(Journal, settings.journal_id) if settings.journal_id else None
    if journal is None or journal.company_id != company_id:
        problems.append("Choose the sales journal subscription invoices go in.")
    elif journal.default_debit_account_id is None:
        problems.append(
            f"The sales journal {journal.name} has no receivable account: set its "
            "default debit account in Accounting."
        )
    return problems


def income_account_options(db: Session, company_id: UUID) -> list[Account]:
    return (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type == AccountType.income,
            Account.is_active.is_(True),
        )
        .order_by(Account.code)
        .all()
    )


def sales_journal_options(db: Session, company_id: UUID) -> list[Journal]:
    return (
        db.query(Journal)
        .filter(Journal.company_id == company_id, Journal.type == JournalType.sales)
        .order_by(Journal.name)
        .all()
    )


# ── The school as a customer ──────────────────────────────────────────────────


def customer_for(db: Session, account: TntAccount, settings: TntSettings) -> UUID:
    """The school's contact in the billing company, made the first time."""
    from api.v1.company.models import Company
    from api.v1.partners.models import Partner, PartnerType
    from api.v1.partners.schemas import PartnerCreate
    from api.v1.partners.services import create_partner

    company_id = settings.billing_company_id
    if account.customer_partner_id is not None:
        partner = db.get(Partner, account.customer_partner_id)
        if partner is not None and partner.company_id == company_id:
            return partner.id
    school = db.get(Company, account.school_id) if account.school_id else None
    from .notices import admin_emails

    emails = admin_emails(db, account)
    email = (getattr(school, "email", None) or "").strip() or (
        emails[0] if emails else None
    )
    partner = create_partner(
        db,
        PartnerCreate(
            partner_type=PartnerType.company,
            name=account.school_name[:255],
            is_customer=True,
            email=email,
            phone=(getattr(school, "phone", None) or None),
            address_line1=(getattr(school, "address_line1", None) or None),
            city=(getattr(school, "city", None) or None),
            country=(getattr(school, "country", None) or None),
            currency=accounts.billing_currency(db),
        ),
        company_id=company_id,
    )
    account.customer_partner_id = partner.id
    safe_commit(db)
    return partner.id


# ── Amounts and periods ───────────────────────────────────────────────────────


def plan_for_next_period(account: TntAccount) -> TntPlan | None:
    return account.next_plan or account.plan


def amount_for(plan: TntPlan, students: int) -> Decimal:
    return q2(q2(plan.base_price) + q2(plan.per_student_price) * students)


def next_period(
    db: Session, account: TntAccount, plan: TntPlan, today: date
) -> tuple[date, date]:
    """The period the next invoice is for: from the day after
    ``covered_until``. A school that has never paid (a trial that ran out)
    starts its first paid period no earlier than today."""
    from .lifecycle import has_paid
    from .services import add_months

    start = account.covered_until + timedelta(days=1)
    if not has_paid(db, account) and start < today:
        start = today
    end = add_months(start, plan.period_months) - timedelta(days=1)
    return start, end


def _period_text(start: date, end: date) -> str:
    return f"{accounts.day_text(start)} to {accounts.day_text(end)}"


# ── Invoices ──────────────────────────────────────────────────────────────────


def _invoice(db: Session, row: TntInvoice) -> Invoice | None:
    return db.get(Invoice, row.invoice_id)


def is_paid(invoice: Invoice | None) -> bool:
    if invoice is None:
        return False
    if invoice.status == InvoiceStatus.paid:
        return True
    return invoice.status == InvoiceStatus.posted and q2(invoice.amount_residual) <= 0


def is_cancelled(invoice: Invoice | None) -> bool:
    return invoice is None or invoice.status in (
        InvoiceStatus.cancelled,
        InvoiceStatus.reversed,
    )


def forget_cancelled(db: Session, account: TntAccount) -> int:
    """Rows whose Accounting invoice was cancelled (or deleted) and never
    applied: their period gets a new invoice."""
    gone = 0
    for row in (
        db.query(TntInvoice)
        .filter(TntInvoice.account_id == account.id, TntInvoice.applied_at.is_(None))
        .all()
    ):
        if is_cancelled(_invoice(db, row)):
            db.delete(row)
            gone += 1
    if gone:
        db.flush()
    return gone


def open_invoice(db: Session, account: TntAccount) -> TntInvoice | None:
    """The issued, unpaid invoice (there is at most one at a time)."""
    rows = (
        db.query(TntInvoice)
        .filter(TntInvoice.account_id == account.id, TntInvoice.applied_at.is_(None))
        .order_by(TntInvoice.period_start)
        .all()
    )
    for row in rows:
        invoice = _invoice(db, row)
        if not is_cancelled(invoice) and not is_paid(invoice):
            return row
    return None


def _not_ready(problems: list[str]) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        "Billing isn't set up: " + " ".join(problems),
    )


def issue(
    db: Session,
    account: TntAccount,
    settings: TntSettings,
    today: date,
    *,
    actor_id: UUID | None = None,
) -> TntInvoice | None:
    """Issue the next period's invoice now. None when there is nothing to
    invoice (no plan or no end date, a free plan, one already issued).
    Raises 409 saying what to set up when billing isn't ready. Commits."""
    from .limits import count_students
    from .services import is_free

    plan = plan_for_next_period(account)
    if plan is None or account.covered_until is None or is_free(plan):
        return None
    forget_cancelled(db, account)
    if open_invoice(db, account) is not None:
        return None
    start, end = next_period(db, account, plan, today)
    if (
        db.query(TntInvoice.id)
        .filter(TntInvoice.account_id == account.id, TntInvoice.period_start == start)
        .first()
    ):
        return None
    problems = billing_problems(db, settings)
    if problems:
        raise _not_ready(problems)

    company_id = settings.billing_company_id
    currency = accounts.billing_currency(db)
    students = count_students(db, account.school_id) if account.school_id else 0
    period = _period_text(start, end)
    lines = []
    if q2(plan.base_price) > 0:
        lines.append(
            InvoiceLineCreate(
                account_id=settings.income_account_id,
                description=f"{plan.name} subscription, {period}",
                quantity=Decimal("1"),
                price_unit=q2(plan.base_price),
            )
        )
    if q2(plan.per_student_price) > 0 and students > 0:
        lines.append(
            InvoiceLineCreate(
                account_id=settings.income_account_id,
                description=f"{plan.name}: {students} active students, {period}",
                quantity=Decimal(students),
                price_unit=q2(plan.per_student_price),
            )
        )
    if not lines:
        # A plan priced only per student, for a school with none yet.
        return None
    partner_id = customer_for(db, account, settings)
    # Dated the billing company's own day; due when the school's cover ends.
    bill_day = accounts.today_for(db, company_id)
    due = max(account.covered_until, bill_day)
    invoice = accounting.create_invoice(
        db,
        InvoiceCreate(
            partner_id=partner_id,
            journal_id=settings.journal_id,
            date=bill_day,
            due_date=due,
            currency=currency,
            ref=f"{config.APP_NAME} subscription: {account.school_name}"[:255],
            lines=lines,
        ),
        company_id=company_id,
    )
    row = TntInvoice(
        account_id=account.id,
        invoice_id=invoice.id,
        plan_id=plan.id,
        period_start=start,
        period_end=end,
        students=students,
        amount=q2(invoice.amount_total),
    )
    db.add(row)
    try:
        safe_commit(db)
    except HTTPException:
        # Another run issued this period a moment ago.
        db.rollback()
        accounting.delete_invoice(db, invoice.id, company_id=company_id)
        return None
    accounting.post_invoice(db, invoice.id, company_id=company_id)
    db.refresh(row)
    invoice = _invoice(db, row)
    accounts.log(
        db,
        account,
        "invoice",
        f"Invoice {invoice.number} issued for {period}: "
        f"{money(invoice.amount_total, currency)}, due {accounts.day_text(due)}.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    queue_email(row.id)
    return row


def cancel_unpaid_for_change(
    db: Session, account: TntAccount, *, actor_id: UUID | None
) -> bool:
    """A plan was changed: cancel the unpaid invoice for the coming period
    when nothing of it is paid yet, so the next run issues it at the new
    plan. Returns whether one was cancelled."""
    row = open_invoice(db, account)
    if row is None:
        return False
    invoice = _invoice(db, row)
    if q2(invoice.amount_residual) < q2(invoice.amount_total):
        return False
    plan = plan_for_next_period(account)
    if plan is not None and row.plan_id == plan.id:
        return False
    accounting.cancel_invoice(
        db,
        invoice.id,
        ResetOrCancelInput(reason="The school changed its plan."),
        company_id=invoice.company_id,
    )
    db.delete(row)
    accounts.log(
        db,
        account,
        "invoice",
        f"Invoice {invoice.number} cancelled: the plan changed. A new one follows.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    return True


def queue_email(tnt_invoice_id: UUID) -> None:
    try:
        from tasks.tenants import email_invoice

        email_invoice.delay(str(tnt_invoice_id))
    except Exception:
        _log.exception("tenants: could not queue invoice email %s", tnt_invoice_id)


def invoice_pdf(db: Session, row: TntInvoice) -> bytes:
    from api.v1.accounting.report_contexts import invoice_pdf_ctx
    from core.report_engine import render_pdf

    settings = accounts.get_settings(db)
    invoice = _invoice(db, row)
    if invoice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice not found.")
    return render_pdf(
        "accounting/invoice.html",
        invoice_pdf_ctx(
            db,
            company_id=invoice.company_id or settings.billing_company_id,
            invoice_id=invoice.id,
        ),
    )


def send_invoice_email(db: Session, tnt_invoice_id: UUID) -> int:
    """Email a posted invoice with its PDF to the school's administrators,
    once. Runs in the worker; a direct ``send_email`` caller for the PDF."""
    from core.email_settings import PLATFORM, email_enabled
    from core.mail_engines import send_email

    from .notices import admin_emails, render

    row = (
        db.query(TntInvoice)
        .filter(TntInvoice.id == tnt_invoice_id, TntInvoice.emailed_at.is_(None))
        .with_for_update()
        .first()
    )
    if row is None:
        db.rollback()
        return 0
    account = db.get(TntAccount, row.account_id)
    invoice = _invoice(db, row)
    to = admin_emails(db, account)
    if invoice is None or is_cancelled(invoice) or not to:
        db.rollback()
        return 0
    if not email_enabled(PLATFORM, str(account.school_id), db=db):
        db.rollback()
        return 0
    pdf = invoice_pdf(db, row)
    subject, body = render(
        "invoice",
        account,
        number=invoice.number,
        amount=money(invoice.amount_total, invoice.currency),
        due=accounts.day_text(invoice.due_date or invoice.date),
        period=_period_text(row.period_start, row.period_end),
    )
    for address in to:
        send_email(
            to=address,
            subject=subject,
            html_body=body,
            attachments=[
                {
                    "filename": f"invoice-{invoice.number}.pdf".replace("/", "-"),
                    "content": list(pdf),
                }
            ],
        )
    row.emailed_at = accounts.now()
    db.commit()
    return len(to)


# ── Applying payments ─────────────────────────────────────────────────────────


def apply_paid(
    db: Session, account: TntAccount, *, actor_id: UUID | None = None
) -> int:
    """Move ``covered_until`` for every newly paid invoice. Flushes."""
    applied = 0
    rows = (
        db.query(TntInvoice)
        .filter(TntInvoice.account_id == account.id, TntInvoice.applied_at.is_(None))
        .order_by(TntInvoice.period_start)
        .all()
    )
    for row in rows:
        invoice = _invoice(db, row)
        if not is_paid(invoice):
            continue
        row.applied_at = accounts.now()
        if account.covered_until is None or account.covered_until < row.period_end:
            account.covered_until = row.period_end
        applied += 1
        accounts.log(
            db,
            account,
            "paid",
            f"Invoice {invoice.number} paid: covered until "
            f"{accounts.day_text(account.covered_until)}.",
            actor_id=actor_id,
            visible_to_school=True,
        )
    if applied:
        db.flush()
        if account.state == AccountState.trial:
            accounts.set_state(
                db, account, AccountState.active, reason="Paid.", actor_id=actor_id
            )
        elif account.state in (AccountState.read_only, AccountState.off):
            from .lifecycle import working_state

            accounts.set_state(
                db,
                account,
                working_state(db, account),
                reason="Paid.",
                actor_id=actor_id,
            )
        accounts.forget(account.school_id)
    return applied


def roll_plan(db: Session, account: TntAccount, today: date) -> None:
    """The plan of the paid period that has started becomes the school's."""
    row = (
        db.query(TntInvoice)
        .filter(
            TntInvoice.account_id == account.id,
            TntInvoice.applied_at.isnot(None),
            TntInvoice.period_start <= today,
            TntInvoice.period_end >= today,
        )
        .order_by(TntInvoice.period_start.desc())
        .first()
    )
    if row is None or row.plan_id is None or row.plan_id == account.plan_id:
        return
    before = account.plan.name if account.plan else "No plan"
    account.plan_id = row.plan_id
    if account.next_plan_id == row.plan_id:
        account.next_plan_id = None
    db.flush()
    db.refresh(account)
    accounts.log(
        db,
        account,
        "plan",
        f"Plan: {before} → {account.plan.name} (new period).",
        visible_to_school=True,
    )
    accounts.forget(account.school_id)


def cycle(db: Session, account: TntAccount, settings: TntSettings, today: date) -> None:
    """The hourly billing step for one school (before its state step).
    Commits; invoices aren't issued while billing isn't set up."""
    if account.state == AccountState.closed or account.deleted_at is not None:
        return
    forget_cancelled(db, account)
    apply_paid(db, account)
    roll_plan(db, account, today)
    db.commit()
    if account.held or account.plan is None or account.covered_until is None:
        return
    if (account.covered_until - today).days > settings.invoice_days_before:
        return
    if billing_problems(db, settings):
        return
    issue(db, account, settings, today)


# ── What the school sees ──────────────────────────────────────────────────────


@dataclass
class InvoiceView:
    id: UUID
    number: str
    date: date
    due_date: date | None
    period_start: date
    period_end: date
    plan_name: str | None
    students: int
    amount: Decimal
    residual: Decimal
    currency: str
    status: str  # open, paid, cancelled
    can_pay: bool


def invoice_views(db: Session, account: TntAccount) -> list[InvoiceView]:
    rows = (
        db.query(TntInvoice)
        .filter(TntInvoice.account_id == account.id)
        .order_by(TntInvoice.period_start.desc())
        .limit(50)
        .all()
    )
    online = online_ready(db)
    out: list[InvoiceView] = []
    for row in rows:
        invoice = _invoice(db, row)
        if invoice is None:
            continue
        state = (
            "cancelled"
            if is_cancelled(invoice)
            else "paid"
            if is_paid(invoice)
            else "open"
        )
        plan = db.get(TntPlan, row.plan_id) if row.plan_id else None
        out.append(
            InvoiceView(
                id=row.id,
                number=invoice.number,
                date=invoice.date,
                due_date=invoice.due_date,
                period_start=row.period_start,
                period_end=row.period_end,
                plan_name=plan.name if plan else None,
                students=row.students,
                amount=q2(invoice.amount_total),
                residual=q2(invoice.amount_residual) if state == "open" else ZERO,
                currency=invoice.currency,
                status=state,
                can_pay=online and state == "open",
            )
        )
    return out


def school_invoice(
    db: Session, account: TntAccount, tnt_invoice_id: UUID
) -> TntInvoice:
    row = db.get(TntInvoice, tnt_invoice_id)
    if row is None or row.account_id != account.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice not found.")
    return row


def bank_details(db: Session) -> dict | None:
    """The billing company's bank details, for paying by transfer."""
    from api.v1.company.models import Company

    company_id = accounts.billing_company_id(db)
    company = db.get(Company, company_id) if company_id else None
    if company is None:
        return None
    fields = (
        "bank_name",
        "bank_account_name",
        "bank_account_number",
        "bank_branch_code",
        "bank_swift_code",
        "payment_instructions",
    )
    details = {f: (getattr(company, f, None) or None) for f in fields}
    return details if any(details.values()) else None


# ── Paying online ─────────────────────────────────────────────────────────────


def online_ready(db: Session) -> bool:
    from api.v1.online_payments.services.common import is_ready

    company_id = accounts.billing_company_id(db)
    return company_id is not None and is_ready(db, company_id)


def start_payment(db: Session, account: TntAccount, tnt_invoice_id: UUID, *, user):
    """Send the administrator to the gateway's page for the invoice's
    balance; the gateway brings them back to Settings → Subscription."""
    from api.v1.online_payments.models import StartedVia
    from api.v1.online_payments.services import transactions as opay

    row = school_invoice(db, account, tnt_invoice_id)
    invoice = _invoice(db, row)
    if is_cancelled(invoice):
        raise HTTPException(status.HTTP_409_CONFLICT, "This invoice was cancelled.")
    if is_paid(invoice):
        raise HTTPException(status.HTTP_409_CONFLICT, "This invoice is already paid.")
    if not online_ready(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Paying online isn't available. Pay by bank transfer, using the "
            "details on the invoice.",
        )
    email = (getattr(user, "email", None) or "").strip().lower()
    if not email:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Your account has no email for the receipt."
        )
    base = config.FRONTEND_URL.rstrip("/")
    return opay.start(
        db,
        company_id=accounts.billing_company_id(db),
        purpose=PURPOSE,
        context={"account_id": str(account.id), "tnt_invoice_id": str(row.id)},
        subject_id=account.id,
        subject_label=account.school_name[:200],
        description=f"{config.APP_NAME} subscription: invoice {invoice.number}",
        amount=q2(invoice.amount_residual),
        payer_email=email,
        started_via=StartedVia.subscription,
        started_by_id=getattr(user, "id", None),
        return_url_for=lambda ref: f"{base}/settings/subscription?payment={ref}",
    )


def payment_status(db: Session, account: TntAccount, reference: str):
    """A payment as the school sees it on its return, confirmed with the
    gateway if still pending. 404 unless it is this school's."""
    from api.v1.online_payments.gateways import GatewayError
    from api.v1.online_payments.models import OpayTransaction, TxnStatus
    from api.v1.online_payments.services import transactions as opay
    from api.v1.online_payments.services.confirm import confirm

    txn = opay.by_reference(db, reference[:40])
    if txn is None or txn.purpose != PURPOSE or txn.subject_id != account.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found.")
    if txn.status == TxnStatus.pending:
        try:
            txn = confirm(db, txn)
        except GatewayError:
            db.rollback()
            txn = db.get(OpayTransaction, txn.id)
    return opay.payer_status(db, txn)


def _online_journal(db: Session, company_id: UUID) -> Journal:
    from api.v1.online_payments.services.common import conflict
    from api.v1.online_payments.services.common import (
        get_settings_row as opay_settings,
    )

    row = opay_settings(db, company_id)
    if row.journal is None:
        raise conflict("The Online payments journal is not set.")
    return row.journal


def _receivable(db: Session) -> UUID | None:
    settings = accounts.get_settings(db)
    journal = db.get(Journal, settings.journal_id) if settings.journal_id else None
    return journal.default_debit_account_id if journal is not None else None


def _register_credit(db: Session, txn, amount: Decimal, *, on_date, partner_id) -> UUID:
    from api.v1.online_payments.services.common import conflict

    account_id = _receivable(db)
    if account_id is None:
        raise conflict("Choose the subscription sales journal in the operator console.")
    payment = accounting.register_payment(
        db,
        PaymentCreate(
            partner_id=partner_id,
            journal_id=_online_journal(db, txn.company_id).id,
            invoice_id=None,
            credit_account_id=account_id,
            date=on_date,
            amount=q2(amount),
            currency=txn.currency,
            ref=f"{txn.reference} credit"[:255],
        ),
        company_id=txn.company_id,
    )
    return payment.id


def _txn_account(db: Session, txn) -> tuple[TntAccount, TntInvoice | None]:
    from api.v1.online_payments.services.common import conflict

    context = txn.context or {}
    account = (
        db.get(TntAccount, UUID(context["account_id"]))
        if context.get("account_id")
        else None
    )
    if account is None:
        raise conflict("The school this payment was for no longer has an account.")
    row = (
        db.get(TntInvoice, UUID(context["tnt_invoice_id"]))
        if context.get("tnt_invoice_id")
        else None
    )
    return account, row if row is not None and row.account_id == account.id else None


def book_subscription_payment(db: Session, txn) -> Booking:
    from api.v1.online_payments.services.confirm import company_day

    account, row = _txn_account(db, txn)
    on_date = company_day(db, txn.company_id, txn.paid_at)
    amount = q2(txn.amount)
    invoice = _invoice(db, row) if row is not None else None
    # A retry after a booking that stopped half way: the payment is there.
    done = (
        db.query(Payment)
        .filter(
            Payment.company_id == txn.company_id,
            Payment.ref == txn.reference,
            Payment.state != PaymentState.cancelled,
        )
        .first()
    )
    to_invoice = ZERO
    if done is not None:
        to_invoice = q2(done.amount)
    elif invoice is not None and not is_cancelled(invoice) and not is_paid(invoice):
        to_invoice = min(amount, q2(invoice.amount_residual))
        if to_invoice > ZERO:
            accounting.register_payment(
                db,
                PaymentCreate(
                    partner_id=invoice.partner_id,
                    journal_id=_online_journal(db, txn.company_id).id,
                    invoice_id=invoice.id,
                    date=on_date,
                    amount=to_invoice,
                    currency=txn.currency,
                    ref=txn.reference,
                ),
                company_id=txn.company_id,
            )
    credit = q2(amount - to_invoice)
    credit_payment_id = None
    if credit > ZERO:
        partner_id = (
            invoice.partner_id
            if invoice is not None
            else customer_for(db, account, accounts.get_settings(db))
        )
        credit_payment_id = _register_credit(
            db, txn, credit, on_date=on_date, partner_id=partner_id
        )
    db.refresh(account)
    apply_paid(db, account)
    safe_commit(db)
    return Booking(
        result_model="invoices" if invoice is not None else None,
        result_id=invoice.id if invoice is not None else None,
        result_label=invoice.number if invoice is not None else None,
        credit_amount=credit,
        credit_payment_id=credit_payment_id,
        note=(
            f"Paid {account.school_name}'s invoice {invoice.number}."
            if invoice is not None and to_invoice > ZERO
            else f"Nothing of {account.school_name}'s was left to pay."
        ),
    )


def undo_subscription_credit(db: Session, txn, actor_id: UUID | None) -> None:
    if txn.credit_payment_id is None:
        return None
    payment = db.get(Payment, txn.credit_payment_id)
    if payment is None or payment.state == PaymentState.cancelled:
        return None
    accounting.cancel_payment(
        db,
        payment.id,
        ResetOrCancelInput(reason=f"Refunded through the gateway ({txn.reference})."),
        company_id=txn.company_id,
    )
    return None


def restore_subscription_credit(db: Session, txn) -> None:
    from api.v1.online_payments.models import OpayTransaction
    from api.v1.online_payments.services.confirm import company_day

    account, row = _txn_account(db, txn)
    invoice = _invoice(db, row) if row is not None else None
    partner_id = (
        invoice.partner_id
        if invoice is not None
        else customer_for(db, account, accounts.get_settings(db))
    )
    payment_id = _register_credit(
        db,
        txn,
        q2(txn.refund_amount or txn.credit_amount),
        on_date=company_day(db, txn.company_id, None),
        partner_id=partner_id,
    )
    txn = db.get(OpayTransaction, txn.id)
    txn.credit_payment_id = payment_id
    db.commit()


def invoice_path(db: Session, txn) -> str | None:
    if txn.result_model == "invoices" and txn.result_id:
        return f"/accounting/invoices/{txn.result_id}"
    return None


register_purpose(
    Purpose(
        key=PURPOSE,
        label="School subscriptions",
        app="accounting",
        on_paid=book_subscription_payment,
        on_refund=undo_subscription_credit,
        on_refund_failed=restore_subscription_credit,
        result_path=invoice_path,
    )
)
