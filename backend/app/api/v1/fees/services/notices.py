"""Fees emails to guardians: bills when posted, receipts when recorded, and
fee reminders (sent by hand from the outstanding report, or daily on the
settings' schedule).

Each kind has its own switch on Settings → Technical → Email Configuration
(``FEES_BILLS``, ``FEES_RECEIPTS``, ``FEES_REMINDERS``), all off unless an
administrator turns them on. The guardians are the student's guardian
contacts with an email address, one email per address (two guardians
sharing one get one email). A bill and a receipt are emailed once
(``emailed_at`` is stamped and never cleared). A bill is named in at most
the settings' maximum number of reminders, manual or automatic, each one
logged in ``fee_reminders``.

Rendering and sending run in the Celery tasks of ``app.tasks.fees``; this
module is the work they call (``send_*``), and the request side that queues
them (``queue_*``).
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice
from api.v1.company.models import Company
from api.v1.partners.models import Partner
from api.v1.school.models import SchGuardianLink, SchStudent
from core.email_settings import (
    FEES_BILLS,
    FEES_RECEIPTS,
    FEES_REMINDERS,
    email_enabled,
)
from core.validators import company_zone

from ..models import (
    BillStatus,
    FeeBill,
    FeeReceipt,
    FeeReminder,
    FeeSettings,
    ReceiptStatus,
    ReminderKind,
    fee_reminder_bills,
)
from ..schemas import EmailResult, ReminderOut, ReminderSendResult, ReminderSkipped
from .common import (
    HALF_CENT,
    ZERO,
    bill_balance,
    bill_number,
    conflict,
    fmt_day,
    fmt_money,
    get_or_404,
    get_settings_row,
    post_note,
    q2,
    school_name,
    student_ref,
    today,
    user_name,
)

_log = logging.getLogger(__name__)


def _now() -> datetime:
    """The time stamped on emails and reminders (tests move it)."""
    return datetime.now(UTC)


def guardian_addresses(
    db: Session, student_ids: list[UUID]
) -> dict[UUID, dict[str, tuple[str, list[str]]]]:
    """student → {address (lower-cased): (address, [guardian names])}."""
    out: dict[UUID, dict[str, tuple[str, list[str]]]] = {}
    if not student_ids:
        return out
    links = (
        db.query(SchGuardianLink.student_id, Partner.name, Partner.email)
        .join(Partner, Partner.id == SchGuardianLink.partner_id)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            Partner.is_active.is_(True),
            Partner.email.isnot(None),
        )
        .order_by(SchGuardianLink.is_primary.desc(), func.lower(Partner.name))
        .all()
    )
    for student_id, name, email in links:
        address = (email or "").strip()
        if not address:
            continue
        entry = out.setdefault(student_id, {}).setdefault(
            address.lower(), (address, [])
        )
        if name and name not in entry[1]:
            entry[1].append(name)
    return out


def _greeting(guardians: list[str]) -> str:
    e = html.escape
    return " and ".join(e(n) for n in guardians if n) or "parent or guardian"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ── Bills ─────────────────────────────────────────────────────────────────────


def queue_bill_emails(
    db: Session, bill_ids: list[UUID], *, company_id: UUID
) -> EmailResult:
    """Queue the posted bills not yet emailed. Notes on a bill when its
    student has no guardian address."""
    if not bill_ids or not email_enabled(FEES_BILLS, company_id, db=db):
        return EmailResult(queued=0, no_address=0)
    bills = (
        db.query(FeeBill)
        .filter(
            FeeBill.id.in_(bill_ids),
            FeeBill.company_id == company_id,
            FeeBill.status == BillStatus.posted,
            FeeBill.emailed_at.is_(None),
        )
        .all()
    )
    addresses = guardian_addresses(db, list({b.student_id for b in bills}))
    with_address = [b for b in bills if addresses.get(b.student_id)]
    without = [b for b in bills if not addresses.get(b.student_id)]
    for bill in without:
        post_note(
            db,
            res_model=FeeBill.__chatter_model__,
            res_id=bill.id,
            company_id=company_id,
            actor_id=None,
            body="Not emailed: no guardian of the student has an email address.",
        )
    if with_address:
        from tasks.fees import email_bills

        email_bills.delay([str(b.id) for b in with_address], str(company_id))
    return EmailResult(queued=len(with_address), no_address=len(without))


def _pay_button(url: str | None, label: str) -> str:
    """A "Pay online" link (Phase 10), when the school takes payments
    online and puts links in its emails."""
    if not url:
        return ""
    e = html.escape
    return (
        f'<p><a href="{e(url)}" style="display:inline-block;padding:10px 16px;'
        "background:#0f766e;color:#ffffff;text-decoration:none;border-radius:6px;"
        f'font-weight:600">{e(label)}</a></p>'
        '<p style="font-size:12px;color:#64748b">Mobile Money or card. The '
        "link works without signing in; please don't forward it.</p>"
    )


def bill_email(
    *,
    student: str,
    number: str,
    amount: str,
    due: str,
    school: str,
    guardians: list[str],
    pay_url: str | None = None,
) -> str:
    e = html.escape
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {_greeting(guardians)},</p>
      <p>Please find attached fee bill <strong>{e(number)}</strong> for
      <strong>{e(student)}</strong>: {e(amount)}, due {e(due)}.</p>
      {_pay_button(pay_url, "Pay this bill online")}
      <p>If you have any questions, please contact {e(school)}.</p>
      <p>{e(school)}</p>
    </div>
    """


def send_bills(db: Session, bill_ids: list[UUID], company_id: UUID) -> int:
    """Render each bill (accounting's invoice PDF) and email it; stamp each
    once its emails are sent. Runs in the worker."""
    from api.v1.accounting.report_contexts import invoice_pdf_ctx
    from core.mail_engines import send_email
    from core.report_engine import render_pdf

    if not email_enabled(FEES_BILLS, company_id, db=db):
        return 0
    school = school_name(db, company_id)
    company = db.get(Company, company_id)
    from ..online import pay_link_url, pay_links_on

    links_on = pay_links_on(db, company_id)
    sent = 0
    for bill_id in bill_ids:
        bill = (
            db.query(FeeBill)
            .filter(
                FeeBill.id == bill_id,
                FeeBill.company_id == company_id,
                FeeBill.status == BillStatus.posted,
                FeeBill.emailed_at.is_(None),
            )
            .with_for_update(of=FeeBill)
            .first()
        )
        if bill is None:
            db.rollback()
            continue
        to = guardian_addresses(db, [bill.student_id]).get(bill.student_id)
        if not to:
            db.rollback()
            continue
        try:
            inv = bill.invoice
            pdf = render_pdf(
                "accounting/invoice.html",
                invoice_pdf_ctx(db, company_id=company_id, invoice_id=inv.id),
            )
            name = bill.student.full_name
            number = bill_number(bill)
            pay_url = pay_link_url(bill) if links_on else None
            for address, names in to.values():
                send_email(
                    to=address,
                    subject=" ".join(f"{name}: fee bill {number}".split()),
                    html_body=bill_email(
                        student=name,
                        number=number,
                        amount=fmt_money(inv.amount_total, inv.currency),
                        due=fmt_day(inv.due_date, company),
                        school=school,
                        guardians=names,
                        pay_url=pay_url,
                    ),
                    attachments=[
                        {
                            "filename": f"{_slug(f'fee-bill-{number}')}.pdf",
                            "content": list(pdf),
                        }
                    ],
                )
            bill.emailed_at = _now()
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("fees: bill %s not emailed", bill_id)
            continue
        sent += 1
        post_note(
            db,
            res_model=FeeBill.__chatter_model__,
            res_id=bill.id,
            company_id=company_id,
            actor_id=None,
            body="Bill emailed to " + ", ".join(a for a, _ in to.values()) + ".",
        )
    return sent


def email_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> EmailResult:
    """The bill page's Email button: queue it unless already emailed."""
    bill = get_or_404(db, FeeBill, bill_id, company_id=company_id, label="Bill")
    if bill.status != BillStatus.posted:
        raise conflict("Only a posted bill can be emailed.")
    if bill.emailed_at is not None:
        raise conflict("This bill has already been emailed to the guardians.")
    if not email_enabled(FEES_BILLS, company_id, db=db):
        raise conflict(
            'Fee bill emails are switched off ("Bills to guardians" on Settings → '
            "Technical → Email Configuration)."
        )
    return queue_bill_emails(db, [bill.id], company_id=company_id)


# ── Receipts ──────────────────────────────────────────────────────────────────


def queue_receipt_emails(
    db: Session, receipt_ids: list[UUID], *, company_id: UUID
) -> EmailResult:
    if not receipt_ids or not email_enabled(FEES_RECEIPTS, company_id, db=db):
        return EmailResult(queued=0, no_address=0)
    receipts = (
        db.query(FeeReceipt)
        .filter(
            FeeReceipt.id.in_(receipt_ids),
            FeeReceipt.company_id == company_id,
            FeeReceipt.status == ReceiptStatus.posted,
            FeeReceipt.emailed_at.is_(None),
        )
        .all()
    )
    addresses = guardian_addresses(db, list({r.student_id for r in receipts}))
    with_address = [r for r in receipts if addresses.get(r.student_id)]
    without = [r for r in receipts if not addresses.get(r.student_id)]
    for receipt in without:
        post_note(
            db,
            res_model=FeeReceipt.__chatter_model__,
            res_id=receipt.id,
            company_id=company_id,
            actor_id=None,
            body="Not emailed: no guardian of the student has an email address.",
        )
    if with_address:
        from tasks.fees import email_receipts

        email_receipts.delay([str(r.id) for r in with_address], str(company_id))
    return EmailResult(queued=len(with_address), no_address=len(without))


def receipt_email(
    *, student: str, number: str, amount: str, school: str, guardians: list[str]
) -> str:
    e = html.escape
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {_greeting(guardians)},</p>
      <p>Thank you for your payment of <strong>{e(amount)}</strong> towards the
      fees of <strong>{e(student)}</strong>. Your receipt, {e(number)}, is
      attached.</p>
      <p>{e(school)}</p>
    </div>
    """


def send_receipts(db: Session, receipt_ids: list[UUID], company_id: UUID) -> int:
    from core.mail_engines import send_email
    from core.report_engine import render_pdf

    from ..report_contexts import receipt_ctx

    if not email_enabled(FEES_RECEIPTS, company_id, db=db):
        return 0
    school = school_name(db, company_id)
    sent = 0
    for receipt_id in receipt_ids:
        receipt = (
            db.query(FeeReceipt)
            .filter(
                FeeReceipt.id == receipt_id,
                FeeReceipt.company_id == company_id,
                FeeReceipt.status == ReceiptStatus.posted,
                FeeReceipt.emailed_at.is_(None),
            )
            .with_for_update(of=FeeReceipt)
            .first()
        )
        if receipt is None:
            db.rollback()
            continue
        to = guardian_addresses(db, [receipt.student_id]).get(receipt.student_id)
        if not to:
            db.rollback()
            continue
        try:
            ctx = receipt_ctx(db, receipt, company_id=company_id)
            pdf = render_pdf("fees/receipt.html", ctx)
            name = receipt.student.full_name
            for address, names in to.values():
                send_email(
                    to=address,
                    subject=" ".join(f"{name}: receipt {receipt.number}".split()),
                    html_body=receipt_email(
                        student=name,
                        number=receipt.number,
                        amount=fmt_money(receipt.amount, ctx["currency"]),
                        school=school,
                        guardians=names,
                    ),
                    attachments=[
                        {
                            "filename": f"{_slug(f'receipt-{receipt.number}')}.pdf",
                            "content": list(pdf),
                        }
                    ],
                )
            receipt.emailed_at = _now()
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("fees: receipt %s not emailed", receipt_id)
            continue
        sent += 1
        post_note(
            db,
            res_model=FeeReceipt.__chatter_model__,
            res_id=receipt.id,
            company_id=company_id,
            actor_id=None,
            body="Receipt emailed to " + ", ".join(a for a, _ in to.values()) + ".",
        )
    return sent


def email_receipt(db: Session, receipt_id: UUID, *, company_id: UUID) -> EmailResult:
    receipt = get_or_404(
        db, FeeReceipt, receipt_id, company_id=company_id, label="Receipt"
    )
    if receipt.status != ReceiptStatus.posted:
        raise conflict("A void receipt can't be emailed.")
    if receipt.emailed_at is not None:
        raise conflict("This receipt has already been emailed to the guardians.")
    if not email_enabled(FEES_RECEIPTS, company_id, db=db):
        raise conflict(
            'Receipt emails are switched off ("Receipts to guardians" on Settings → '
            "Technical → Email Configuration)."
        )
    return queue_receipt_emails(db, [receipt.id], company_id=company_id)


# ── Reminders ─────────────────────────────────────────────────────────────────


def _reminder_history(
    db: Session, bill_ids: list[UUID], company_id: UUID
) -> dict[UUID, tuple[int, date | None]]:
    """bill → (reminders naming it, the company-time day of the last one)."""
    if not bill_ids:
        return {}
    zone = company_zone(db, company_id)
    out: dict[UUID, tuple[int, date | None]] = {}
    for bill_id, n, last in (
        db.query(
            fee_reminder_bills.c.bill_id,
            func.count(FeeReminder.id),
            func.max(FeeReminder.sent_at),
        )
        .join(FeeReminder, FeeReminder.id == fee_reminder_bills.c.reminder_id)
        .filter(fee_reminder_bills.c.bill_id.in_(bill_ids))
        .group_by(fee_reminder_bills.c.bill_id)
        .all()
    ):
        out[bill_id] = (n, last.astimezone(zone).date() if last else None)
    return out


def bills_to_remind(
    db: Session,
    *,
    company_id: UUID,
    on: date,
    settings: FeeSettings,
    kind: ReminderKind,
    student_ids: list[UUID] | None = None,
) -> dict[UUID, list[tuple[FeeBill, Decimal]]]:
    """student → the overdue bills a reminder would name today, with what
    each owes. Never a bill already named in the maximum number of
    reminders; on the automatic schedule, only bills overdue by the first
    delay and not reminded within the repeat interval."""
    query = (
        db.query(FeeBill)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.status == BillStatus.posted,
            Invoice.amount_residual >= HALF_CENT,
            Invoice.due_date < on,
        )
    )
    if student_ids is not None:
        query = query.filter(FeeBill.student_id.in_(student_ids or [None]))
    bills = query.order_by(Invoice.due_date, Invoice.date).all()
    history = _reminder_history(db, [b.id for b in bills], company_id)
    out: dict[UUID, list[tuple[FeeBill, Decimal]]] = {}
    for bill in bills:
        count, last = history.get(bill.id, (0, None))
        if count >= settings.reminder_max_count:
            continue
        if kind == ReminderKind.automatic:
            overdue_days = (on - bill.invoice.due_date).days
            if overdue_days < settings.reminder_first_after_days:
                continue
            if last is not None and (on - last).days < settings.reminder_repeat_days:
                continue
        owed = bill_balance(bill)
        if owed > ZERO:
            out.setdefault(bill.student_id, []).append((bill, owed))
    return out


def reminder_email(
    *,
    student: str,
    rows: list[tuple],
    total: str,
    school: str,
    guardians: list[str],
) -> str:
    """``rows``: (bill number, what for, due date, amount owed, pay link or
    None)."""
    e = html.escape
    any_link = any(len(r) > 4 and r[4] for r in rows)

    def pay_cell(row) -> str:
        if not any_link:
            return ""
        url = row[4] if len(row) > 4 else None
        link = (
            f'<a href="{e(url)}" style="color:#0f766e;font-weight:600">Pay online</a>'
            if url
            else ""
        )
        return (
            f'<td style="padding:4px 8px;border-bottom:1px solid #e2e8f0">{link}</td>'
        )

    body = "".join(
        "<tr>"
        f'<td style="padding:4px 8px;border-bottom:1px solid #e2e8f0">{e(r[0])}</td>'
        f'<td style="padding:4px 8px;border-bottom:1px solid #e2e8f0">{e(r[1])}</td>'
        f'<td style="padding:4px 8px;border-bottom:1px solid #e2e8f0">{e(r[2])}</td>'
        f'<td style="padding:4px 8px;border-bottom:1px solid #e2e8f0;text-align:right">{e(r[3])}</td>'
        + pay_cell(r)
        + "</tr>"
        for r in rows
    )
    pay_head = '<th style="padding:4px 8px"></th>' if any_link else ""
    return f"""
    <div style="font-family: sans-serif; max-width: 560px;">
      <p>Dear {_greeting(guardians)},</p>
      <p>This is a reminder that the following fees for
      <strong>{e(student)}</strong> are overdue:</p>
      <table style="border-collapse:collapse;font-size:14px">
        <thead><tr>
          <th style="text-align:left;padding:4px 8px">Bill</th>
          <th style="text-align:left;padding:4px 8px">For</th>
          <th style="text-align:left;padding:4px 8px">Due</th>
          <th style="text-align:right;padding:4px 8px">Owed</th>
          {pay_head}
        </tr></thead>
        <tbody>{body}</tbody>
      </table>
      <p><strong>Total overdue: {e(total)}</strong></p>
      {'<p style="font-size:12px;color:#64748b">Pay online by Mobile Money or card from the links above; they work without signing in, so please don&#39;t forward this email.</p>' if any_link else ""}
      <p>If you have already paid, thank you, and please ignore this reminder.
      For any questions, please contact {e(school)}.</p>
      <p>{e(school)}</p>
    </div>
    """


def queue_manual_reminders(
    db: Session, student_ids: list[UUID], *, company_id: UUID, actor_id: UUID | None
) -> ReminderSendResult:
    """The outstanding report's "Send reminders": queue one for each chosen
    student with overdue bills that may still be reminded and a guardian
    with an email address; say why the others are skipped."""
    if not email_enabled(FEES_REMINDERS, company_id, db=db):
        raise conflict(
            'Fee reminder emails are switched off ("Fee reminders" on Settings → '
            "Technical → Email Configuration)."
        )
    students = {
        s.id: s
        for s in db.query(SchStudent).filter(
            SchStudent.company_id == company_id, SchStudent.id.in_(student_ids)
        )
    }
    settings = get_settings_row(db, company_id)
    due = bills_to_remind(
        db,
        company_id=company_id,
        on=today(db, company_id),
        settings=settings,
        kind=ReminderKind.manual,
        student_ids=list(students),
    )
    addresses = guardian_addresses(db, list(due))
    queued: list[UUID] = []
    skipped: list[ReminderSkipped] = []
    for sid in dict.fromkeys(student_ids):
        student = students.get(sid)
        if student is None:
            continue
        if sid not in due:
            skipped.append(
                ReminderSkipped(
                    student=student_ref(student),
                    reason=(
                        "No overdue bills that can still be reminded (the most "
                        f"reminders a bill gets is {settings.reminder_max_count})."
                    ),
                )
            )
        elif not addresses.get(sid):
            skipped.append(
                ReminderSkipped(
                    student=student_ref(student),
                    reason="No guardian has an email address.",
                )
            )
        else:
            queued.append(sid)
    db.commit()
    if queued:
        from tasks.fees import send_reminders

        send_reminders.delay(
            str(company_id),
            [str(s) for s in queued],
            ReminderKind.manual.value,
            str(actor_id) if actor_id else None,
        )
    return ReminderSendResult(queued=len(queued), skipped=skipped)


def send_reminder_emails(
    db: Session,
    company_id: UUID,
    *,
    kind: ReminderKind,
    student_ids: list[UUID] | None = None,
    actor_id: UUID | None = None,
) -> int:
    """Email a reminder to each student's guardians naming the bills due a
    reminder today, and log it. Runs in the worker. Returns how many
    students' reminders went."""
    from core.mail_engines import send_email

    if not email_enabled(FEES_REMINDERS, company_id, db=db):
        return 0
    settings = get_settings_row(db, company_id)
    if kind == ReminderKind.automatic and not settings.reminders_enabled:
        db.commit()
        return 0
    on = today(db, company_id)
    due = bills_to_remind(
        db,
        company_id=company_id,
        on=on,
        settings=settings,
        kind=kind,
        student_ids=student_ids,
    )
    addresses = guardian_addresses(db, list(due))
    school = school_name(db, company_id)
    company = db.get(Company, company_id)
    from ..online import pay_link_url, pay_links_on

    links_on = pay_links_on(db, company_id)
    sent = 0
    for sid, items in due.items():
        to = addresses.get(sid)
        if not to:
            continue
        student = items[0][0].student
        cur = items[0][0].invoice.currency
        total = sum((owed for _, owed in items), ZERO)
        rows = [
            (
                bill_number(b),
                (
                    f"{b.term.name} {b.term.academic_year.name}"
                    if b.term is not None
                    else "Extra bill"
                ),
                fmt_day(b.invoice.due_date, company),
                fmt_money(owed, cur),
                pay_link_url(b) if links_on else None,
            )
            for b, owed in items
        ]
        try:
            for address, names in to.values():
                send_email(
                    to=address,
                    subject=" ".join(f"{student.full_name}: fees overdue".split()),
                    html_body=reminder_email(
                        student=student.full_name,
                        rows=rows,
                        total=fmt_money(total, cur),
                        school=school,
                        guardians=names,
                    ),
                )
            reminder = FeeReminder(
                company_id=company_id,
                student_id=sid,
                amount=q2(total),
                sent_to=", ".join(a for a, _ in to.values())[:1000],
                sent_at=_now(),
                kind=kind,
                sent_by_id=actor_id,
            )
            reminder.bills = [b for b, _ in items]
            db.add(reminder)
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("fees: reminder for student %s not sent", sid)
            continue
        sent += 1
        for bill, _owed in items:
            post_note(
                db,
                res_model=FeeBill.__chatter_model__,
                res_id=bill.id,
                company_id=company_id,
                actor_id=actor_id,
                body=(
                    f"{'Fee reminder' if kind == ReminderKind.manual else 'Automatic fee reminder'}"
                    f" sent to {reminder.sent_to}."
                ),
            )
    return sent


#: The hour, on each company's own clock, the daily reminders go out.
REMINDER_LOCAL_HOUR = 8


def run_daily_reminders(
    db: Session, *, now: datetime | None = None, any_hour: bool = False
) -> int:
    """The daily schedule. Beat runs this hourly; a company's reminders go
    when its own clock says 08:00 (a crontab hour would be read in UTC, the
    middle of the night somewhere), for every company whose reminder
    schedule is on. ``now`` and ``any_hour`` are for tests."""
    now = now or _now()
    rows = (
        db.query(FeeSettings.company_id)
        .filter(FeeSettings.reminders_enabled.is_(True))
        .all()
    )
    total = 0
    for (company_id,) in rows:
        try:
            local = now.astimezone(company_zone(db, company_id))
            if not any_hour and local.hour != REMINDER_LOCAL_HOUR:
                continue
            total += send_reminder_emails(db, company_id, kind=ReminderKind.automatic)
        except Exception:
            db.rollback()
            _log.exception("fees: daily reminders failed for company %s", company_id)
    return total


# ── The reminders log ─────────────────────────────────────────────────────────


def reminders_query(
    db: Session,
    *,
    company_id: UUID,
    student_id: UUID | None = None,
    kind: ReminderKind | None = None,
):
    query = db.query(FeeReminder).filter(FeeReminder.company_id == company_id)
    if student_id:
        query = query.filter(FeeReminder.student_id == student_id)
    if kind:
        query = query.filter(FeeReminder.kind == kind)
    return query.order_by(FeeReminder.sent_at.desc(), FeeReminder.id)


def reminder_out(row: FeeReminder) -> ReminderOut:
    return ReminderOut(
        id=row.id,
        student=student_ref(row.student),
        amount=float(row.amount),
        sent_to=row.sent_to,
        sent_at=row.sent_at,
        kind=row.kind,
        bills=[bill_number(b) for b in row.bills],
        sent_by=user_name(row.sent_by),
    )
