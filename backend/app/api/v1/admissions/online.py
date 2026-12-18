"""The application fee, paid online (Kamilora Phase 10): the
``application_fee`` purpose.

When the school charges a fee (Admissions settings), an application sent
from the website records it as unpaid, and the family's status page offers
"Pay application fee". The gateway sends the payer back to the status page,
which confirms the payment. Booking it posts Dr clearing / Cr the settings'
application fees account and marks the application paid.

A payment for an application already paid or waived (a second tab, say) is
booked the same way, but held as credit on the payment, for staff to refund
(``refund_duplicate``: Dr application fees / Cr clearing).

Applications the office enters are not charged: the office takes any fee
itself. Staff with ``decide`` may waive an unpaid fee, with a reason.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.online_payments.gateways import GatewayError
from api.v1.online_payments.models import OpayTransaction, StartedVia, TxnStatus
from api.v1.online_payments.purposes import Booking, Purpose, register_purpose
from api.v1.online_payments.schemas import StartOut
from api.v1.online_payments.services import transactions as opay
from api.v1.online_payments.services.common import (
    clearing_account_id,
    currency,
    fmt_money,
    is_ready,
    q2,
    test_mode,
)
from api.v1.online_payments.services.common import (
    find_settings as opay_find_settings,
)
from api.v1.online_payments.services.common import (
    get_settings_row as opay_settings,
)
from api.v1.online_payments.services.confirm import (
    company_day,
    confirm,
    manual_entry,
    undo_entry,
)
from api.v1.website.models import WebSite
from api.v1.website.services.common import site_url
from core.db import safe_commit

from .models import AdmApplication, AdmSettings, ApplicationSource, FeeState
from .schemas import PublicFee, PublicPayIn, WaiveFeeIn

PURPOSE = "application_fee"
ZERO = Decimal("0")


def _now() -> datetime:
    return datetime.now(UTC)


def _note(db: Session, row: AdmApplication, actor_id, body: str) -> None:
    from .services.applications import note

    note(db, row, actor_id, body)


def fee_for_new(settings: AdmSettings | None, source: ApplicationSource):
    """(state, amount) for an application being made."""
    fee = (
        q2(settings.application_fee) if settings and settings.application_fee else ZERO
    )
    if source != ApplicationSource.online or fee <= ZERO:
        return FeeState.not_required, None
    return FeeState.unpaid, fee


def review_blocked(db: Session, row: AdmApplication) -> str | None:
    """Why an unpaid fee keeps this application from review, or None."""
    if row.fee_state != FeeState.unpaid:
        return None
    from .services.applications import find_settings

    settings = find_settings(db, row.company_id)
    if settings is None or not settings.fee_before_review:
        return None
    return (
        "The application fee hasn't been paid. Waive it, or wait for the family "
        "to pay it."
    )


# ── Booking (the purpose) ─────────────────────────────────────────────────────


def _application(db: Session, txn: OpayTransaction) -> AdmApplication | None:
    app_id = (txn.context or {}).get("application_id")
    row = db.get(AdmApplication, UUID(app_id)) if app_id else None
    if row is None or row.company_id != txn.company_id:
        return None
    return row


def _income_account(db: Session, company_id: UUID):
    from .services.applications import find_settings

    settings = find_settings(db, company_id)
    account = settings.fee_income_account_id if settings else None
    if account is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Set the application fees income account in Admissions → Settings.",
        )
    return account


def book_application_fee(db: Session, txn: OpayTransaction) -> Booking:
    row = _application(db, txn)
    settings = opay_settings(db, txn.company_id)
    income = _income_account(db, txn.company_id)
    amount = q2(txn.amount)
    move = manual_entry(
        db,
        company_id=txn.company_id,
        journal_id=settings.journal_id,
        day=company_day(db, txn.company_id, txn.paid_at),
        ref=txn.reference,
        lines=[
            (
                clearing_account_id(settings),
                "debit",
                amount,
                f"Application fee {txn.reference}",
            ),
            (income, "credit", amount, f"Application fee {txn.reference}"),
        ],
    )
    db.flush()
    if row is not None and row.fee_state == FeeState.unpaid:
        row.fee_state = FeeState.paid
        row.fee_paid_at = txn.paid_at or _now()
        row.fee_transaction_id = txn.id
        row.fee_move_id = move.id
        safe_commit(db)
        _note(
            db,
            row,
            None,
            f"Application fee of {fmt_money(amount, txn.currency)} paid online "
            f"(reference {txn.reference}, journal entry {move.name}).",
        )
        return Booking(
            result_model="adm_applications",
            result_id=row.id,
            result_label=row.reference,
            note=f"Application {row.reference} marked paid (entry {move.name}).",
        )
    safe_commit(db)
    why = (
        "the application no longer exists"
        if row is None
        else f"its fee was already {row.fee_state.value.replace('_', ' ')}"
    )
    if row is not None:
        _note(
            db,
            row,
            None,
            f"A second application fee payment ({txn.reference}, "
            f"{fmt_money(amount, txn.currency)}) arrived; it is held for a refund.",
        )
    return Booking(
        result_model="adm_applications" if row is not None else None,
        result_id=row.id if row is not None else None,
        result_label=row.reference if row is not None else None,
        credit_amount=amount,
        credit_move_id=move.id,
        note=f"Booked to income (entry {move.name}), but {why}.",
    )


def refund_duplicate(db: Session, txn: OpayTransaction, actor_id) -> UUID | None:
    """The refunded money leaves the gateway: Dr application fees / Cr
    clearing."""
    settings = opay_settings(db, txn.company_id)
    income = _income_account(db, txn.company_id)
    amount = q2(txn.refund_amount or txn.credit_amount)
    move = manual_entry(
        db,
        company_id=txn.company_id,
        journal_id=settings.journal_id,
        day=company_day(db, txn.company_id, None),
        ref=f"{txn.reference} refund",
        lines=[
            (income, "debit", amount, f"Application fee refunded {txn.reference}"),
            (
                clearing_account_id(settings),
                "credit",
                amount,
                f"Application fee refunded {txn.reference}",
            ),
        ],
    )
    db.flush()
    return move.id


def restore_duplicate(db: Session, txn: OpayTransaction) -> None:
    undo_entry(
        db,
        txn.refund_move_id,
        company_id=txn.company_id,
        reason=f"The gateway could not refund {txn.reference}.",
    )


def application_path(db: Session, txn: OpayTransaction) -> str | None:
    if txn.result_model == "adm_applications" and txn.result_id:
        return f"/admissions/applications/{txn.result_id}"
    return None


register_purpose(
    Purpose(
        key=PURPOSE,
        label="Application fee",
        app="admissions",
        on_paid=book_application_fee,
        on_refund=refund_duplicate,
        on_refund_failed=restore_duplicate,
        result_path=application_path,
    )
)


# ── The family's status page ──────────────────────────────────────────────────


def _find(db: Session, site: WebSite, reference: str, token: str) -> AdmApplication:
    from .services.applications import token_matches

    row = (
        db.query(AdmApplication)
        .filter(
            AdmApplication.company_id == site.company_id,
            func.upper(AdmApplication.reference) == reference.strip().upper(),
        )
        .first()
    )
    if row is None or not token_matches(row, token):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "We couldn't find that application. Check the link in the email the "
            "school sent you.",
        )
    return row


def public_fee(
    db: Session, row: AdmApplication, payment_reference: str | None = None
) -> PublicFee | None:
    if row.fee_state == FeeState.not_required or row.fee_amount is None:
        return None
    payment = None
    if payment_reference:
        txn = opay.by_reference(db, payment_reference[:40], company_id=row.company_id)
        if (
            txn is not None
            and txn.purpose == PURPOSE
            and (txn.context or {}).get("application_id") == str(row.id)
        ):
            if txn.status == TxnStatus.pending:
                try:
                    txn = confirm(db, txn)
                except GatewayError:
                    db.rollback()
                    txn = db.get(OpayTransaction, txn.id)
            payment = opay.payer_status(db, txn)
            db.refresh(row)
    settings = opay_find_settings(db, row.company_id)
    ready = is_ready(db, row.company_id)
    return PublicFee(
        state=row.fee_state,
        amount=float(q2(row.fee_amount)),
        currency=currency(db, row.company_id),
        can_pay_online=ready
        and row.fee_state == FeeState.unpaid
        and row.status.value not in ("withdrawn", "declined", "enrolled"),
        test_mode=bool(settings and ready and test_mode(db, settings)),
        payer_bears_charge=bool(settings and settings.payer_bears_charge),
        charge_percent=float(settings.charge_percent or 0) if settings else 0,
        payment=payment,
    )


def start_public(db: Session, site: WebSite, data: PublicPayIn) -> StartOut:
    from .services.notices import status_path

    row = _find(db, site, data.ref, data.token)
    if row.fee_state != FeeState.unpaid or row.fee_amount is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There is no application fee to pay."
        )
    if row.status.value in ("withdrawn", "declined", "enrolled"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This application is closed; its fee can't be paid any more.",
        )
    email = data.email or (row.contact_email or "").strip().lower()
    if not email:
        from core.validators import field_error

        raise field_error("email", "Enter an email address for the payment receipt.")
    base = status_path(row)

    def back(ref: str) -> str:
        return site_url(db, row.company_id, f"{base}&payment={ref}") or ""

    return opay.start(
        db,
        company_id=row.company_id,
        purpose=PURPOSE,
        context={"application_id": str(row.id)},
        subject_id=row.id,
        subject_label=f"{row.reference} · {row.child_name}",
        description=f"Application fee for {row.child_name} ({row.reference})",
        amount=q2(row.fee_amount),
        payer_email=email,
        started_via=StartedVia.admissions,
        started_by_id=None,
        return_url_for=back,
    )


# ── Staff ─────────────────────────────────────────────────────────────────────


def waive_fee(
    db: Session, row: AdmApplication, data: WaiveFeeIn, *, actor_id: UUID
) -> None:
    if row.fee_state != FeeState.unpaid:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only an unpaid application fee can be waived."
        )
    row.fee_state = FeeState.waived
    row.fee_waived_reason = data.reason
    safe_commit(db)
    _note(
        db,
        row,
        actor_id,
        f"Application fee of {fmt_money(row.fee_amount, currency(db, row.company_id))} "
        f"waived. Reason: {data.reason}",
    )


def fee_reference(db: Session, row: AdmApplication) -> str | None:
    if row.fee_transaction_id is None:
        return None
    txn = db.get(OpayTransaction, row.fee_transaction_id)
    return txn.reference if txn is not None else None


def online_ready(db: Session, company_id: UUID) -> bool:
    return is_ready(db, company_id)
