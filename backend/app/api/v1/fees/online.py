"""School fees paid online (Kamilora Phase 10): the ``fee_bills`` purpose.

A family pays from the portal (signed in, a child they see fees for) or from
the "Pay online" link in a bill or reminder email (a signed token per bill,
no sign-in). Either way the payment is started here and the payer goes to
the gateway's page; ``book_fee_payment`` books it once the gateway confirms:

- a fee receipt in the Online payments journal for the chosen bills, up to
  what each still owes (``payments.record_receipt``, so statements, receipt
  PDFs and emails are the same as for a payment taken at the office);
- whatever is left (the bill was paid at the office meanwhile, or paid
  twice) as **credit**: an accounting payment on the family's contact with
  no invoice. Staff apply it to bills (``apply_credit``) or refund it
  through the gateway (``online_payments.services.confirm.refund_credit``,
  which calls ``undo_fee_credit`` here).

Voiding a receipt made online does not lose the money: the gateway still
holds it, so its amount becomes credit on the payment it came from
(``credit_from_void``).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from api.v1.accounting import services as accounting
from api.v1.accounting.models import Payment, PaymentState
from api.v1.accounting.schemas import PaymentCreate, ResetOrCancelInput
from api.v1.company.models import Company
from api.v1.online_payments.gateways import GatewayError
from api.v1.online_payments.models import (
    CreditState,
    OpayTransaction,
    StartedVia,
    TxnStatus,
)
from api.v1.online_payments.purposes import Booking, Purpose, register_purpose
from api.v1.online_payments.schemas import PayerStatus, StartOut, clean_email
from api.v1.online_payments.services import transactions as opay
from api.v1.online_payments.services.common import (
    find_settings,
    is_ready,
    test_mode,
)
from api.v1.online_payments.services.confirm import (
    company_day,
    confirm,
    mark_credit,
)
from api.v1.school.models import SchStudent
from api.v1.tenants.accounts import school_shut
from core.config import config
from core.security import secret_key
from core.validators import field_error

from .models import BillStatus, FeeBill, FeeReceipt, ReceiptStatus
from .services.bills import open_bills
from .services.common import (
    STUDENT_RES_MODEL,
    ZERO,
    bill_balance,
    bill_number,
    conflict,
    currency,
    fmt_day,
    fmt_money,
    get_settings_row,
    is_overdue,
    post_note,
    primary_guardian,
    q2,
    today,
)

PURPOSE = "fee_bills"
PAY_LINK_SALT = "fee-pay-link"
PAY_LINK_DAYS = 60


# ── Schemas ───────────────────────────────────────────────────────────────────


class PayableBill(BaseModel):
    id: UUID
    number: str
    description: str
    #: A date: the portal formats it in the company's way, as its other pages do.
    due_date: date | None
    owed: float
    overdue: bool


class PayOptions(BaseModel):
    #: False: online payment is off or not set up; nothing else is filled.
    available: bool
    currency: str
    bills: list[PayableBill]
    total_owed: float
    minimum: float
    payer_bears_charge: bool
    charge_percent: float
    test_mode: bool
    #: A payment for this child started in the last half hour, unfinished.
    pending: PayerStatus | None


class PayIn(BaseModel):
    #: Empty: every open bill, oldest due first.
    bill_ids: list[UUID] = Field(default_factory=list, max_length=50)
    amount: Decimal = Field(..., gt=0, le=Decimal("9999999999.99"), decimal_places=2)


class PayLinkIn(BaseModel):
    amount: Decimal = Field(..., gt=0, le=Decimal("9999999999.99"), decimal_places=2)
    #: For the gateway's receipt; blank = the primary guardian's.
    email: str | None = Field(None, max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, value):
        return clean_email(value) if isinstance(value, str) else value


class PayLinkInfo(BaseModel):
    #: ``open`` (can be paid), ``paid``, ``cancelled`` or ``unavailable``
    #: (online payment switched off).
    state: str
    school: str
    logo_url: str | None
    student: str
    bill_number: str
    description: str
    due_date: str | None
    owed: float
    currency: str
    minimum: float
    payer_bears_charge: bool
    charge_percent: float
    test_mode: bool


class ApplyCreditIn(BaseModel):
    bill_ids: list[UUID] = Field(default_factory=list, max_length=50)
    amount: Decimal = Field(..., gt=0, le=Decimal("9999999999.99"), decimal_places=2)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _describe_bill(bill: FeeBill) -> str:
    what = "Extra bill" if bill.kind.value == "extra" else "School fees"
    if bill.term is not None:
        year = bill.term.academic_year.name if bill.term.academic_year else ""
        return f"{what}, {bill.term.name} {year}".strip()
    return what


def _payable(db: Session, bills: list[FeeBill], company_id: UUID) -> list[PayableBill]:
    on = today(db, company_id)
    return [
        PayableBill(
            id=b.id,
            number=bill_number(b),
            description=_describe_bill(b),
            due_date=b.invoice.due_date,
            owed=float(bill_balance(b)),
            overdue=is_overdue(b, on),
        )
        for b in bills
    ]


def _chosen(db: Session, student: SchStudent, bill_ids: list[UUID], company_id: UUID):
    from .services.payments import _chosen_bills

    return _chosen_bills(db, student, bill_ids, company_id=company_id)


def _guardian_email(db: Session, student_id: UUID) -> str | None:
    link = primary_guardian(db, student_id)
    partner = link.partner if link is not None else None
    return (getattr(partner, "email", None) or "").strip().lower() or None


def _online_journal(db: Session, company_id: UUID):
    from api.v1.online_payments.services.common import get_settings_row as opay_settings

    settings = opay_settings(db, company_id)
    if settings.journal is None:
        raise conflict("The Online payments journal is not set.")
    return settings.journal


def _ar_account(db: Session, company_id: UUID, bill: FeeBill | None):
    """The receivable a credit sits against: the fee bills' own."""
    settings = get_settings_row(db, company_id)
    if (
        settings.sales_journal is not None
        and settings.sales_journal.default_debit_account_id
    ):
        return settings.sales_journal.default_debit_account_id
    if (
        bill is not None
        and bill.invoice is not None
        and bill.invoice.journal is not None
    ):
        return bill.invoice.journal.default_debit_account_id
    return None


def _credit_partner(db: Session, txn: OpayTransaction, student_id: UUID) -> UUID | None:
    for bill_id in (txn.context or {}).get("bill_ids") or []:
        bill = db.get(FeeBill, UUID(bill_id))
        if bill is not None and bill.invoice is not None:
            return bill.invoice.partner_id
    link = primary_guardian(db, student_id)
    return link.partner_id if link is not None else None


def _register_credit(
    db: Session,
    txn: OpayTransaction,
    amount: Decimal,
    *,
    on_date,
    student_id: UUID,
    bill: FeeBill | None = None,
) -> UUID:
    partner_id = _credit_partner(db, txn, student_id)
    if partner_id is None:
        raise conflict(
            "The student has no primary guardian to hold the credit for. Add one "
            "in School, then retry."
        )
    account_id = _ar_account(db, txn.company_id, bill)
    if account_id is None:
        raise conflict("Set the fees sales journal in Fees → Configuration → Settings.")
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


def _cancel_credit(db: Session, payment_id: UUID | None, company_id: UUID, reason: str):
    if payment_id is None:
        return
    payment = db.get(Payment, payment_id)
    if payment is None or payment.state == PaymentState.cancelled:
        return
    accounting.cancel_payment(
        db, payment_id, ResetOrCancelInput(reason=reason[:500]), company_id=company_id
    )


def _student(db: Session, txn: OpayTransaction) -> SchStudent:
    student_id = (txn.context or {}).get("student_id")
    student = db.get(SchStudent, UUID(student_id)) if student_id else None
    if student is None or student.company_id != txn.company_id:
        raise conflict("The student this payment was for no longer exists.")
    return student


# ── Booking (the purpose) ─────────────────────────────────────────────────────


def book_fee_payment(db: Session, txn: OpayTransaction) -> Booking:
    from .services.payments import record_receipt

    student = _student(db, txn)
    on_date = company_day(db, txn.company_id, txn.paid_at)
    amount = q2(txn.amount)
    how = f"Paid online, reference {txn.reference}."

    # A retry after a booking that stopped half way: the receipt is there.
    receipt = (
        db.query(FeeReceipt)
        .filter(
            FeeReceipt.online_transaction_id == txn.id,
            FeeReceipt.status == ReceiptStatus.posted,
        )
        .first()
    )
    to_bills = q2(receipt.amount) if receipt is not None else ZERO
    if receipt is None:
        chosen = []
        for bill_id in (txn.context or {}).get("bill_ids") or []:
            bill = db.get(FeeBill, UUID(bill_id))
            if (
                bill is not None
                and bill.company_id == txn.company_id
                and bill.student_id == student.id
                and bill.status == BillStatus.posted
                and bill_balance(bill) > ZERO
            ):
                chosen.append(bill)
        if not (txn.context or {}).get("bill_ids"):
            chosen = open_bills(db, student.id, company_id=txn.company_id)
        chosen.sort(
            key=lambda b: (
                b.invoice.due_date is None,
                b.invoice.due_date,
                b.invoice.date,
                b.created_at,
            )
        )
        owed = sum((bill_balance(b) for b in chosen), ZERO)
        to_bills = min(amount, owed)
        if to_bills > ZERO:
            out = record_receipt(
                db,
                student=student,
                bills=chosen,
                amount=to_bills,
                journal=_online_journal(db, txn.company_id),
                on_date=on_date,
                reference=txn.reference,
                payer_name=txn.payer_name or txn.payer_email,
                company_id=txn.company_id,
                actor_id=None,
                online_transaction_id=txn.id,
                how=how,
            )
            receipt = db.get(FeeReceipt, out.id)
    credit = q2(amount - to_bills)
    credit_payment_id = None
    if credit > ZERO:
        credit_payment_id = _register_credit(
            db, txn, credit, on_date=on_date, student_id=student.id
        )
        post_note(
            db,
            res_model=STUDENT_RES_MODEL,
            res_id=student.id,
            company_id=txn.company_id,
            actor_id=None,
            body=(
                f"Online payment {txn.reference}: {fmt_money(credit, txn.currency)} "
                "could not be applied to a bill and is held as credit."
            ),
        )
    return Booking(
        result_model="fee_receipts" if receipt is not None else None,
        result_id=receipt.id if receipt is not None else None,
        result_label=receipt.number if receipt is not None else None,
        credit_amount=credit,
        credit_payment_id=credit_payment_id,
        note=(
            f"Receipt {receipt.number} made for {student.full_name}."
            if receipt is not None
            else f"No bill of {student.full_name}'s was left to pay."
        ),
    )


def undo_fee_credit(db: Session, txn: OpayTransaction, actor_id: UUID | None) -> None:
    """Refunded: the credit payment goes (Dr receivable / Cr clearing), as
    the money leaves the gateway's balance."""
    _cancel_credit(
        db,
        txn.credit_payment_id,
        txn.company_id,
        f"Refunded through the gateway ({txn.reference}).",
    )
    student_id = (txn.context or {}).get("student_id")
    if student_id:
        post_note(
            db,
            res_model=STUDENT_RES_MODEL,
            res_id=UUID(student_id),
            company_id=txn.company_id,
            actor_id=actor_id,
            body=(
                f"Credit of {fmt_money(txn.refund_amount, txn.currency)} from online "
                f"payment {txn.reference} refunded."
            ),
        )
    return None


def restore_fee_credit(db: Session, txn: OpayTransaction) -> None:
    """The gateway couldn't make the refund: hold the credit again."""
    student = _student(db, txn)
    payment_id = _register_credit(
        db,
        txn,
        q2(txn.refund_amount or txn.credit_amount),
        on_date=today(db, txn.company_id),
        student_id=student.id,
    )
    txn = db.get(OpayTransaction, txn.id)
    txn.credit_payment_id = payment_id
    db.commit()


def receipt_path(db: Session, txn: OpayTransaction) -> str | None:
    if txn.result_model == "fee_receipts" and txn.result_id:
        return f"/fees/receipts/{txn.result_id}"
    return None


register_purpose(
    Purpose(
        key=PURPOSE,
        label="School fees",
        app="fees",
        on_paid=book_fee_payment,
        on_refund=undo_fee_credit,
        on_refund_failed=restore_fee_credit,
        result_path=receipt_path,
    )
)


# ── Paying: options, the portal, the pay link ─────────────────────────────────


def credit_held(db: Session, student_id: UUID, *, company_id: UUID) -> Decimal:
    rows = (
        db.query(OpayTransaction)
        .filter(
            OpayTransaction.company_id == company_id,
            OpayTransaction.purpose == PURPOSE,
            OpayTransaction.subject_id == student_id,
            OpayTransaction.credit_state == CreditState.open,
        )
        .all()
    )
    return sum((q2(r.credit_amount) for r in rows), ZERO)


def online_available(db: Session, company_id: UUID) -> bool:
    return is_ready(db, company_id)


def pay_options(db: Session, student: SchStudent, *, company_id: UUID) -> PayOptions:
    cur = currency(db, company_id)
    settings = find_settings(db, company_id)
    if not is_ready(db, company_id) or settings is None:
        return PayOptions(
            available=False,
            currency=cur,
            bills=[],
            total_owed=0,
            minimum=0,
            payer_bears_charge=False,
            charge_percent=0,
            test_mode=False,
            pending=None,
        )
    bills = open_bills(db, student.id, company_id=company_id)
    pending = opay.recent_pending(db, company_id, PURPOSE, student.id)
    return PayOptions(
        available=True,
        currency=cur,
        bills=_payable(db, bills, company_id),
        total_owed=float(sum((bill_balance(b) for b in bills), ZERO)),
        minimum=float(q2(settings.minimum_amount)),
        payer_bears_charge=settings.payer_bears_charge,
        charge_percent=float(settings.charge_percent or 0),
        test_mode=test_mode(db, settings),
        pending=opay.payer_status(db, pending) if pending else None,
    )


def _start(
    db: Session,
    *,
    student: SchStudent,
    bills: list[FeeBill],
    amount: Decimal,
    email: str,
    via: StartedVia,
    user_id: UUID | None,
    return_url_for,
) -> StartOut:
    company_id = student.company_id
    cur = currency(db, company_id)
    owed = sum((bill_balance(b) for b in bills), ZERO)
    if owed <= ZERO:
        raise field_error("amount", f"{student.full_name} owes nothing.")
    if amount > owed:
        raise field_error(
            "amount",
            f"That is more than is owed on the chosen bills: {fmt_money(owed, cur)}.",
        )
    numbers = ", ".join(bill_number(b) for b in bills[:3])
    if len(bills) > 3:
        numbers += f" and {len(bills) - 3} more"
    return opay.start(
        db,
        company_id=company_id,
        purpose=PURPOSE,
        context={
            "student_id": str(student.id),
            "bill_ids": [str(b.id) for b in bills],
        },
        subject_id=student.id,
        subject_label=f"{student.full_name} ({student.student_number})",
        description=f"School fees for {student.full_name} ({numbers})",
        amount=amount,
        payer_email=email,
        started_via=via,
        started_by_id=user_id,
        return_url_for=return_url_for,
    )


def start_from_portal(
    db: Session, student: SchStudent, data: PayIn, *, user
) -> StartOut:
    bills = _chosen(db, student, data.bill_ids, student.company_id)
    email = (user.email or "").strip().lower() or _guardian_email(db, student.id)
    if not email:
        raise conflict("Your account has no email address for the payment receipt.")
    base = config.FRONTEND_URL.rstrip("/")
    return _start(
        db,
        student=student,
        bills=bills,
        amount=q2(data.amount),
        email=email,
        via=StartedVia.portal,
        user_id=user.id,
        return_url_for=lambda ref: f"{base}/portal/payments/{ref}?student={student.id}",
    )


def portal_payment(db: Session, reference: str, student_ids: set[UUID]) -> PayerStatus:
    """A payment as the family sees it on the return page, confirmed with
    the gateway if still pending. 404 unless it is for one of their
    children."""
    txn = opay.by_reference(db, reference[:40])
    if txn is None or txn.purpose != PURPOSE or txn.subject_id not in student_ids:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found.")
    return _status_confirmed(db, txn)


def _status_confirmed(db: Session, txn: OpayTransaction) -> PayerStatus:
    if txn.status == TxnStatus.pending:
        try:
            txn = confirm(db, txn)
        except GatewayError:
            db.rollback()
            txn = db.get(OpayTransaction, txn.id)
    return opay.payer_status(db, txn)


# ── Pay links ─────────────────────────────────────────────────────────────────


def make_pay_token(bill: FeeBill) -> str:
    return URLSafeTimedSerializer(secret_key).dumps(
        {"b": str(bill.id), "c": str(bill.company_id)}, salt=PAY_LINK_SALT
    )


def pay_link_url(bill: FeeBill) -> str:
    return f"{config.FRONTEND_URL.rstrip('/')}/pay/{make_pay_token(bill)}"


def pay_links_on(db: Session, company_id: UUID) -> bool:
    settings = find_settings(db, company_id)
    return bool(settings and settings.pay_links_in_emails and is_ready(db, company_id))


def bill_from_token(db: Session, token: str) -> FeeBill:
    try:
        data = URLSafeTimedSerializer(secret_key).loads(
            token, salt=PAY_LINK_SALT, max_age=PAY_LINK_DAYS * 24 * 3600
        )
        bill_id, company_id = UUID(str(data["b"])), UUID(str(data["c"]))
    except SignatureExpired:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This pay link has expired. Use the link in the latest email from the "
            "school, or sign in to the family portal.",
        ) from None
    except (BadSignature, KeyError, ValueError, TypeError):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This pay link isn't valid."
        ) from None
    bill = db.get(FeeBill, bill_id)
    if bill is None or bill.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This bill no longer exists.")
    if school_shut(db, company_id):
        # A switched-off school answers nothing in public (Phase 15).
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "This pay link isn't available now."
        )
    return bill


def pay_link_info(db: Session, token: str) -> PayLinkInfo:
    bill = bill_from_token(db, token)
    company = db.get(Company, bill.company_id)
    settings = find_settings(db, bill.company_id)
    owed = bill_balance(bill)
    if bill.status == BillStatus.cancelled:
        state = "cancelled"
    elif owed <= ZERO:
        state = "paid"
    elif not is_ready(db, bill.company_id):
        state = "unavailable"
    else:
        state = "open"
    logo_url = (company.logo if company else None) or None
    return PayLinkInfo(
        state=state,
        school=(company.company_name if company else None) or "",
        logo_url=logo_url,
        student=bill.student.full_name,
        bill_number=bill_number(bill),
        description=_describe_bill(bill),
        due_date=fmt_day(bill.invoice.due_date, company)
        if bill.invoice and bill.invoice.due_date
        else None,
        owed=float(owed),
        currency=currency(db, bill.company_id),
        minimum=float(q2(settings.minimum_amount)) if settings else 0,
        payer_bears_charge=bool(settings and settings.payer_bears_charge),
        charge_percent=float(settings.charge_percent or 0) if settings else 0,
        test_mode=bool(settings and test_mode(db, settings)),
    )


def start_from_link(db: Session, token: str, data: PayLinkIn) -> StartOut:
    bill = bill_from_token(db, token)
    if bill.status != BillStatus.posted or bill_balance(bill) <= ZERO:
        raise conflict("This bill has nothing left to pay.")
    email = data.email or _guardian_email(db, bill.student_id)
    if not email:
        raise field_error("email", "Enter an email address for the payment receipt.")
    base = config.FRONTEND_URL.rstrip("/")
    return _start(
        db,
        student=bill.student,
        bills=[bill],
        amount=q2(data.amount),
        email=email,
        via=StartedVia.pay_link,
        user_id=None,
        return_url_for=lambda ref: f"{base}/pay/{token}/done?reference={ref}",
    )


def link_payment(db: Session, token: str, reference: str) -> PayerStatus:
    bill = bill_from_token(db, token)
    txn = opay.by_reference(db, reference[:40], company_id=bill.company_id)
    if (
        txn is None
        or txn.purpose != PURPOSE
        or str(bill.id) not in ((txn.context or {}).get("bill_ids") or [])
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found.")
    return _status_confirmed(db, txn)


# ── Credit ────────────────────────────────────────────────────────────────────


def apply_credit(
    db: Session,
    txn_id: UUID,
    data: ApplyCreditIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
):
    """Put held credit on the student's bills: the credit payment is
    cancelled, a receipt is made for the chosen bills from it, and any rest
    is held again as a new credit."""
    from .services.payments import record_receipt

    txn = opay.get_row(db, txn_id, company_id=company_id)
    if txn.purpose != PURPOSE:
        raise conflict("Only school fee payments hold credit for bills.")
    if txn.credit_state != CreditState.open or q2(txn.credit_amount) <= ZERO:
        raise conflict("There is no credit held on this payment.")
    credit = q2(txn.credit_amount)
    amount = q2(data.amount)
    cur = txn.currency
    if amount > credit:
        raise field_error(
            "amount", f"That is more than the credit held: {fmt_money(credit, cur)}."
        )
    student = _student(db, txn)
    bills = _chosen(db, student, data.bill_ids, company_id)
    owed = sum((bill_balance(b) for b in bills), ZERO)
    if owed <= ZERO:
        raise field_error("bill_ids", f"{student.full_name} owes nothing.")
    if amount > owed:
        raise field_error(
            "amount",
            f"That is more than is owed on the chosen bills: {fmt_money(owed, cur)}.",
        )
    on_date = today(db, company_id)
    old_payment = txn.credit_payment_id
    _cancel_credit(db, old_payment, company_id, "Credit applied to fee bills.")
    try:
        receipt = record_receipt(
            db,
            student=student,
            bills=bills,
            amount=amount,
            journal=_online_journal(db, company_id),
            on_date=on_date,
            reference=txn.reference,
            payer_name=txn.payer_name or txn.payer_email,
            company_id=company_id,
            actor_id=actor_id,
            online_transaction_id=txn.id,
            how=f"From credit held on online payment {txn.reference}.",
        )
    except HTTPException:
        db.rollback()
        txn = opay.get_row(db, txn_id, company_id=company_id)
        txn.credit_payment_id = _register_credit(
            db, txn, credit, on_date=on_date, student_id=student.id
        )
        db.commit()
        raise
    remaining = credit - amount
    new_payment = None
    if remaining > ZERO:
        new_payment = _register_credit(
            db, txn, remaining, on_date=on_date, student_id=student.id
        )
    txn = opay.get_row(db, txn_id, company_id=company_id)
    mark_credit(
        db,
        txn,
        remaining=remaining,
        payment_id=new_payment,
        note=(
            f"{fmt_money(amount, cur)} of the credit applied: receipt "
            f"{receipt.number}."
            + (f" {fmt_money(remaining, cur)} still held." if remaining > ZERO else "")
        ),
        actor_id=actor_id,
    )
    return opay.txn_out(db, opay.get_row(db, txn_id, company_id=company_id))


def credit_from_void(
    db: Session, receipt: FeeReceipt, *, actor_id: UUID | None
) -> None:
    """A receipt made online was voided: the gateway still holds the money,
    so it becomes credit on the payment it came from."""
    if receipt.online_transaction_id is None:
        return
    txn = db.get(OpayTransaction, receipt.online_transaction_id)
    if txn is None:
        return
    amount = q2(receipt.amount)
    on_date = today(db, txn.company_id)
    # One credit payment per transaction: fold any open one in.
    held = q2(txn.credit_amount) if txn.credit_state == CreditState.open else ZERO
    if held > ZERO:
        _cancel_credit(db, txn.credit_payment_id, txn.company_id, "Credit merged.")
    payment_id = _register_credit(
        db, txn, held + amount, on_date=on_date, student_id=receipt.student_id
    )
    txn = db.get(OpayTransaction, txn.id)
    txn.credit_amount = held + amount
    txn.credit_payment_id = payment_id
    txn.credit_state = CreditState.open
    db.commit()
    post_note(
        db,
        res_model=OpayTransaction.__chatter_model__,
        res_id=txn.id,
        company_id=txn.company_id,
        actor_id=actor_id,
        body=(
            f"Receipt {receipt.number} voided: {fmt_money(amount, txn.currency)} "
            "is held as credit again, to apply to a bill or refund."
        ),
    )


def student_credit_note(db: Session, student_id: UUID, company_id: UUID) -> str | None:
    held = credit_held(db, student_id, company_id=company_id)
    if held <= ZERO:
        return None
    return (
        f"{fmt_money(held, currency(db, company_id))} credit held from online payments"
    )


__all__ = [
    "ApplyCreditIn",
    "PayIn",
    "PayLinkIn",
    "PayLinkInfo",
    "PayOptions",
    "apply_credit",
    "credit_from_void",
    "credit_held",
    "link_payment",
    "make_pay_token",
    "online_available",
    "pay_link_info",
    "pay_link_url",
    "pay_links_on",
    "pay_options",
    "portal_payment",
    "start_from_link",
    "start_from_portal",
]
