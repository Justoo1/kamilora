"""Confirming payments with the gateway and booking them; refunds of credit;
the sweep the beat job runs.

``confirm`` is called from four places (webhook, the payer's return page,
staff "Check", the sweep), possibly at once. It never trusts what it was
told: it asks the gateway. A success is claimed with one compare-and-set
(pending/failed/abandoned → processing), committed, and only the caller
that moved the row books it, so a payment is never booked twice. Booking
calls the purpose's ``on_paid``; an error there leaves the row needing
attention, money taken but not booked, for staff to "Retry recording".
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.db import safe_commit
from core.loggers import logger

from ..gateways import GatewayError, from_minor, to_minor
from ..models import CreditState, OpayTransaction, TxnStatus
from ..purposes import book, get_purpose
from .common import (
    ZERO,
    clearing_account_id,
    conflict,
    fmt_money,
    gateway_for,
    get_settings_row,
    post_note,
    q2,
    unavailable,
)

RES_MODEL = OpayTransaction.__chatter_model__
CLAIMABLE = (TxnStatus.pending, TxnStatus.failed, TxnStatus.abandoned)

#: The sweep asks about payments pending longer than this…
CHECK_AFTER = timedelta(minutes=10)
#: …and gives up on them after this.
ABANDON_AFTER = timedelta(days=2)
#: A booking taking longer than this was interrupted.
STUCK_AFTER = timedelta(minutes=10)


def _now() -> datetime:
    return datetime.now(UTC)


def company_day(db: Session, company_id: UUID, when: datetime | None) -> date:
    company = db.get(Company, company_id)
    when = when or _now()
    try:
        zone = ZoneInfo((company.timezone if company else None) or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name is UTC
        zone = ZoneInfo("UTC")
    return when.astimezone(zone).date()


def _note(db: Session, txn: OpayTransaction, body: str, actor_id=None) -> None:
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=txn.id,
        company_id=txn.company_id,
        actor_id=actor_id,
        body=body,
    )


def _reload(db: Session, txn_id: UUID) -> OpayTransaction:
    db.expire_all()
    return db.get(OpayTransaction, txn_id)


# ── Confirming ────────────────────────────────────────────────────────────────


def confirm(
    db: Session, txn: OpayTransaction, *, actor_id: UUID | None = None
) -> OpayTransaction:
    """Ask the gateway how the payment stands and act on it. Raises
    ``GatewayError`` when the gateway can't be asked."""
    if txn.status not in CLAIMABLE:
        return txn
    settings = get_settings_row(db, txn.company_id)
    gateway = gateway_for(db, settings)
    result = gateway.verify(txn.reference)
    txn.checked_at = _now()
    txn.gateway_status = result.raw_status[:30] if result.raw_status else None
    if result.outcome == "pending":
        safe_commit(db)
        return txn
    if result.outcome == "failed":
        was = txn.status
        if was == TxnStatus.pending:
            txn.status = TxnStatus.failed
        safe_commit(db)
        if was == TxnStatus.pending:
            _note(
                db,
                txn,
                f"{gateway.label} says the payment did not go through "
                f"({result.raw_status or 'failed'}).",
                actor_id,
            )
        return txn

    problem = None
    if result.amount_minor is not None and result.amount_minor != to_minor(txn.total):
        problem = (
            f"{gateway.label} says {fmt_money(from_minor(result.amount_minor), txn.currency)} "
            f"was paid, not {fmt_money(txn.total, txn.currency)}. Nothing was "
            "recorded: check the payment in the gateway's dashboard."
        )
    elif result.currency and result.currency != txn.currency:
        problem = (
            f"{gateway.label} says it was paid in {result.currency}, not "
            f"{txn.currency}. Nothing was recorded."
        )
    claimed = (
        db.query(OpayTransaction)
        .filter(OpayTransaction.id == txn.id, OpayTransaction.status.in_(CLAIMABLE))
        .update(
            {
                OpayTransaction.status: TxnStatus.processing,
                OpayTransaction.processing_started_at: _now(),
                OpayTransaction.paid_at: result.paid_at or _now(),
                OpayTransaction.provider_txn_id: result.provider_txn_id,
                OpayTransaction.channel: result.channel,
                OpayTransaction.gateway_fee: from_minor(result.fee_minor)
                if result.fee_minor is not None
                else None,
                OpayTransaction.payer_name: (result.payer_name or "")[:120] or None,
                OpayTransaction.checked_at: _now(),
                OpayTransaction.gateway_status: (result.raw_status or "")[:30] or None,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    txn = _reload(db, txn.id)
    if not claimed:
        return txn
    if problem:
        txn.status = TxnStatus.needs_attention
        txn.attention = problem[:500]
        safe_commit(db)
        _note(db, txn, f"Paid, but not recorded: {problem}", actor_id)
        return txn
    return _book(db, txn, actor_id)


def _book(db: Session, txn: OpayTransaction, actor_id: UUID | None) -> OpayTransaction:
    txn_id = txn.id
    try:
        booking = book(db, txn)
        txn = _reload(db, txn_id)
        _book_charge(db, txn)
        txn.result_model = booking.result_model
        txn.result_id = booking.result_id
        txn.result_label = (booking.result_label or "")[:200] or None
        credit = q2(booking.credit_amount)
        if credit > ZERO:
            txn.credit_amount = credit
            txn.credit_state = CreditState.open
            txn.credit_payment_id = booking.credit_payment_id
            txn.credit_move_id = booking.credit_move_id
        txn.status = TxnStatus.paid
        txn.attention = None
        txn.booked_at = _now()
        safe_commit(db)
    except Exception as exc:  # noqa: BLE001 - any failure leaves it for staff
        db.rollback()
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        logger.exception("Booking online payment %s failed", txn_id)
        txn = _reload(db, txn_id)
        txn.status = TxnStatus.needs_attention
        txn.attention = f"Paid, but recording it failed: {detail}"[:500]
        safe_commit(db)
        _note(db, txn, txn.attention, actor_id)
        return txn
    text = (
        f"Paid by {txn.channel.replace('_', ' ') if txn.channel else 'the payer'}"
        f"{f' ({txn.payer_name})' if txn.payer_name else ''}: "
        f"{fmt_money(txn.total, txn.currency)}."
    )
    if booking.note:
        text += f" {booking.note}"
    if txn.credit_state == CreditState.open:
        text += (
            f" {fmt_money(txn.credit_amount, txn.currency)} could not be applied "
            "and is held as credit, to apply to a bill or refund."
        )
    _note(db, txn, text, actor_id)
    return txn


def _book_charge(db: Session, txn: OpayTransaction) -> None:
    """A charge the payer paid on top: Dr clearing / Cr gateway charges, so
    the charges account nets the gateway's fee when the payout is booked."""
    if q2(txn.charge) <= ZERO or txn.charge_move_id is not None:
        return
    settings = get_settings_row(db, txn.company_id)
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
                q2(txn.charge),
                "Charge paid by the payer",
            ),
            (
                settings.charges_account_id,
                "credit",
                q2(txn.charge),
                "Charge paid by the payer",
            ),
        ],
    )
    txn.charge_move_id = move.id


def manual_entry(db: Session, *, company_id, journal_id, day, ref, lines):
    """A posted journal entry; ``lines`` are (account, side, amount, name[, partner])."""
    from api.v1.accounting.schemas import JournalEntryCreate, JournalEntryLineCreate
    from api.v1.accounting.services import create_manual_journal_entry

    return create_manual_journal_entry(
        db,
        JournalEntryCreate(
            journal_id=journal_id,
            date=day,
            ref=ref,
            lines=[
                JournalEntryLineCreate(
                    account_id=line[0],
                    name=line[3][:255],
                    debit=line[2] if line[1] == "debit" else ZERO,
                    credit=line[2] if line[1] == "credit" else ZERO,
                    partner_id=line[4] if len(line) > 4 else None,
                )
                for line in lines
            ],
        ),
        company_id=company_id,
    )


def undo_entry(db: Session, move_id: UUID | None, *, company_id: UUID, reason: str):
    """Remove a posted entry the way accounting undoes one."""
    if move_id is None:
        return None
    from api.v1.accounting.models import AccountMove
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


def retry(
    db: Session, txn: OpayTransaction, *, actor_id: UUID | None
) -> OpayTransaction:
    """Staff: book a payment that needs attention, after asking the gateway
    again. Refused when it was already booked or the gateway disagrees."""
    if txn.status != TxnStatus.needs_attention or txn.booked_at is not None:
        raise conflict("Only a payment that was taken but not recorded can be retried.")
    settings = get_settings_row(db, txn.company_id)
    try:
        result = gateway_for(db, settings).verify(txn.reference)
    except GatewayError as exc:
        raise unavailable(str(exc)) from exc
    if result.outcome != "success":
        raise conflict(
            f"The gateway now says this payment is {result.raw_status or 'not paid'}; "
            "nothing was recorded."
        )
    if result.amount_minor is not None and result.amount_minor != to_minor(txn.total):
        raise conflict(
            "The gateway still reports a different amount "
            f"({fmt_money(from_minor(result.amount_minor), txn.currency)}). Check it "
            "in the gateway's dashboard; it can't be recorded here."
        )
    claimed = (
        db.query(OpayTransaction)
        .filter(
            OpayTransaction.id == txn.id,
            OpayTransaction.status == TxnStatus.needs_attention,
            OpayTransaction.booked_at.is_(None),
        )
        .update(
            {
                OpayTransaction.status: TxnStatus.processing,
                OpayTransaction.processing_started_at: _now(),
            },
            synchronize_session=False,
        )
    )
    db.commit()
    txn = _reload(db, txn.id)
    if not claimed:
        return txn
    _note(db, txn, "Recording retried.", actor_id)
    return _book(db, txn, actor_id)


def check(
    db: Session, txn: OpayTransaction, *, actor_id: UUID | None
) -> OpayTransaction:
    """Staff "Check with the gateway": a payment and any pending refund."""
    try:
        if txn.status in CLAIMABLE:
            txn = confirm(db, txn, actor_id=actor_id)
        if txn.credit_state == CreditState.refund_pending:
            txn = check_refund(db, txn)
    except GatewayError as exc:
        raise unavailable(str(exc)) from exc
    return txn


# ── Refunding credit ──────────────────────────────────────────────────────────


def refund_credit(
    db: Session, txn: OpayTransaction, reason: str, *, actor_id: UUID | None
) -> OpayTransaction:
    """Give the open credit back through the gateway, and take it out of
    the books (the purpose's ``on_refund``)."""
    if txn.credit_state != CreditState.open or q2(txn.credit_amount) <= ZERO:
        raise conflict("There is no credit held on this payment to refund.")
    purpose = get_purpose(txn.purpose)
    if purpose is None:
        raise conflict("Nothing books payments of this kind any more.")
    settings = get_settings_row(db, txn.company_id)
    amount = q2(txn.credit_amount)
    try:
        result = gateway_for(db, settings).refund(
            txn.reference, to_minor(amount), reason
        )
    except GatewayError as exc:
        raise unavailable(str(exc)) from exc
    if result.outcome == "failed":
        raise conflict("The gateway refused the refund. Nothing was changed.")
    txn.refund_provider_id = result.provider_refund_id
    txn.refund_amount = amount
    txn.refund_reason = reason
    txn.refund_requested_at = _now()
    txn.refund_requested_by_id = actor_id
    txn.credit_state = (
        CreditState.refunded
        if result.outcome == "processed"
        else CreditState.refund_pending
    )
    if result.outcome == "processed":
        txn.refund_done_at = _now()
    safe_commit(db)
    txn_id = txn.id
    try:
        move_id = purpose.on_refund(db, txn, actor_id)
        txn = _reload(db, txn_id)
        txn.refund_move_id = move_id
        safe_commit(db)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        logger.exception("Booking refund of online payment %s failed", txn_id)
        txn = _reload(db, txn_id)
        txn.attention = (
            f"Refunded through the gateway, but the books were not updated: {detail}"
        )[:500]
        safe_commit(db)
    state = (
        "refunded" if txn.credit_state == CreditState.refunded else "refund requested"
    )
    _note(
        db,
        txn,
        f"Credit of {fmt_money(amount, txn.currency)} {state}. Reason: {reason}",
        actor_id,
    )
    return txn


def check_refund(db: Session, txn: OpayTransaction) -> OpayTransaction:
    if txn.credit_state != CreditState.refund_pending or not txn.refund_provider_id:
        return txn
    settings = get_settings_row(db, txn.company_id)
    result = gateway_for(db, settings).refund_status(txn.refund_provider_id)
    if result.outcome == "processed":
        txn.credit_state = CreditState.refunded
        txn.refund_done_at = _now()
        safe_commit(db)
        _note(db, txn, "The gateway finished the refund.")
    elif result.outcome == "failed":
        purpose = get_purpose(txn.purpose)
        txn_id = txn.id
        if purpose is not None:
            purpose.on_refund_failed(db, txn)
        txn = _reload(db, txn_id)
        txn.credit_state = CreditState.open
        txn.refund_move_id = None
        txn.refund_done_at = None
        safe_commit(db)
        _note(
            db,
            txn,
            "The gateway could not make the refund; the credit is held again.",
        )
    return txn


def mark_credit(
    db: Session,
    txn: OpayTransaction,
    *,
    remaining,
    payment_id: UUID | None,
    note: str,
    actor_id: UUID | None,
) -> None:
    """After a purpose applied some or all of the credit."""
    remaining = q2(remaining)
    txn.credit_amount = remaining
    txn.credit_payment_id = payment_id if remaining > ZERO else None
    txn.credit_state = CreditState.open if remaining > ZERO else CreditState.applied
    safe_commit(db)
    _note(db, txn, note, actor_id)


# ── Webhook and sweep ─────────────────────────────────────────────────────────


def handle_event(db: Session, txn: OpayTransaction, event: str) -> None:
    try:
        if event.startswith("charge."):
            confirm(db, txn)
        elif event.startswith("refund."):
            check_refund(db, txn)
    except GatewayError:
        logger.warning("Gateway unreachable confirming %s", txn.reference)


def sweep(db: Session) -> int:
    """Beat job: ask about payments left pending, give up on old ones, flag
    interrupted bookings, follow pending refunds. Returns rows touched."""
    now = _now()
    touched = 0
    pending = (
        db.query(OpayTransaction)
        .filter(
            OpayTransaction.status == TxnStatus.pending,
            OpayTransaction.created_at <= now - CHECK_AFTER,
        )
        .order_by(OpayTransaction.created_at)
        .limit(500)
        .all()
    )
    for txn in pending:
        try:
            txn = confirm(db, txn)
        except GatewayError:
            db.rollback()
            continue
        except Exception:  # noqa: BLE001 - one bad row never stops the sweep
            db.rollback()
            logger.exception("Sweep: confirming %s failed", txn.reference)
            continue
        touched += 1
        if txn.status == TxnStatus.pending and txn.created_at <= now - ABANDON_AFTER:
            txn.status = TxnStatus.abandoned
            safe_commit(db)
            _note(db, txn, "Never finished at the payment page; marked abandoned.")

    stuck = (
        db.query(OpayTransaction)
        .filter(
            OpayTransaction.status == TxnStatus.processing,
            OpayTransaction.processing_started_at <= now - STUCK_AFTER,
        )
        .all()
    )
    for txn in stuck:
        txn.status = TxnStatus.needs_attention
        txn.attention = (
            "Recording was interrupted. Check whether a receipt was made, then "
            "use Retry recording."
        )
        safe_commit(db)
        _note(db, txn, txn.attention)
        touched += 1

    refunds = (
        db.query(OpayTransaction)
        .filter(OpayTransaction.credit_state == CreditState.refund_pending)
        .limit(200)
        .all()
    )
    for txn in refunds:
        try:
            check_refund(db, txn)
            touched += 1
        except GatewayError:
            db.rollback()
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("Sweep: refund check of %s failed", txn.reference)
    return touched
