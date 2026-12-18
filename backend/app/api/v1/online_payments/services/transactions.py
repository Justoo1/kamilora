"""Starting a payment, and the transactions as staff and payers see them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..gateways import GatewayError, to_minor
from ..models import (
    CreditState,
    OpaySettlement,
    OpayTransaction,
    StartedVia,
    TxnStatus,
)
from ..purposes import get_purpose, purpose_label
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    PayerStatus,
    PaymentQuote,
    SettlementBrief,
    StartOut,
    TxnActions,
    TxnListItem,
    TxnOut,
)
from .common import (
    ZERO,
    charge_for,
    conflict,
    currency,
    find_settings,
    fmt_money,
    gateway_for,
    new_reference,
    post_note,
    q2,
    setup_problems,
    test_mode,
    unavailable,
)

RES_MODEL = OpayTransaction.__chatter_model__

TXN_SORT_COLUMNS = {
    "reference": func.lower(OpayTransaction.reference),
    "created_at": OpayTransaction.created_at,
    "paid_at": OpayTransaction.paid_at,
    "purpose": OpayTransaction.purpose,
    "subject": func.lower(func.coalesce(OpayTransaction.subject_label, "")),
    "payer": func.lower(OpayTransaction.payer_email),
    "total": OpayTransaction.total,
    "amount": OpayTransaction.amount,
    "status": OpayTransaction.status,
    "credit": OpayTransaction.credit_amount,
}

#: Payments that never took money and may be deleted.
DELETABLE = frozenset({TxnStatus.failed, TxnStatus.abandoned})
#: How long a started payment is "in progress" for the warning before a
#: second one.
RECENT_MINUTES = 30

NOT_AVAILABLE = (
    "Paying online isn't available at the moment. Please pay at the school or "
    "contact it."
)


def _now() -> datetime:
    return datetime.now(UTC)


def user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    if profile is not None and getattr(profile, "full_name", None):
        return profile.full_name
    return user.email


# ── Starting ──────────────────────────────────────────────────────────────────


def ready_settings(db: Session, company_id: UUID):
    """The settings, or a 409 a payer can read."""
    row = find_settings(db, company_id)
    if row is None or not row.enabled or setup_problems(db, row):
        raise conflict(NOT_AVAILABLE)
    return row


def quote(db: Session, company_id: UUID, amount: Decimal) -> PaymentQuote:
    row = ready_settings(db, company_id)
    amount = q2(amount)
    charge = charge_for(row, amount)
    return PaymentQuote(
        amount=float(amount),
        charge=float(charge),
        total=float(amount + charge),
        currency=currency(db, company_id),
    )


def check_minimum(db: Session, company_id: UUID, amount: Decimal) -> None:
    row = ready_settings(db, company_id)
    if q2(amount) < q2(row.minimum_amount):
        raise field_error(
            "amount",
            "The smallest amount you can pay online is "
            f"{fmt_money(row.minimum_amount, currency(db, company_id))}.",
        )


def start(
    db: Session,
    *,
    company_id: UUID,
    purpose: str,
    context: dict,
    subject_id: UUID | None,
    subject_label: str | None,
    description: str,
    amount: Decimal,
    payer_email: str,
    started_via: StartedVia,
    started_by_id: UUID | None,
    return_url_for: Callable[[str], str],
    cancel_url_for: Callable[[str], str] | None = None,
) -> StartOut:
    """Record a pending payment and ask the gateway for its payment page."""
    if get_purpose(purpose) is None:
        raise LookupError(f"No purpose '{purpose}' is registered.")
    row = ready_settings(db, company_id)
    amount = q2(amount)
    check_minimum(db, company_id, amount)
    charge = charge_for(row, amount)
    total = amount + charge
    cur = currency(db, company_id)
    reference = new_reference()
    return_url = return_url_for(reference)
    cancel_url = cancel_url_for(reference) if cancel_url_for else return_url
    txn = OpayTransaction(
        company_id=company_id,
        reference=reference,
        purpose=purpose,
        context=context,
        subject_id=subject_id,
        subject_label=(subject_label or "")[:200] or None,
        description=description[:255],
        status=TxnStatus.pending,
        provider=row.provider,
        amount=amount,
        charge=charge,
        total=total,
        currency=cur,
        payer_email=payer_email,
        started_via=started_via,
        started_by_id=started_by_id,
        return_url=return_url[:1000],
    )
    db.add(txn)
    safe_commit(db)
    db.refresh(txn)
    try:
        gateway = gateway_for(db, row)
        result = gateway.start(
            reference=reference,
            amount_minor=to_minor(total),
            currency=cur,
            email=payer_email,
            return_url=return_url,
            cancel_url=cancel_url,
            description=description,
        )
    except GatewayError as exc:
        txn.status = TxnStatus.failed
        txn.gateway_status = "not_started"
        safe_commit(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=txn.id,
            company_id=company_id,
            actor_id=started_by_id,
            body=f"The payment page could not be opened: {exc}",
        )
        raise unavailable(
            f"The payment page could not be opened. {exc}"
            if "secret key" not in str(exc)
            else NOT_AVAILABLE
        ) from exc
    charge_text = (
        f" ({fmt_money(amount, cur)} and a {fmt_money(charge, cur)} charge)"
        if charge > ZERO
        else ""
    )
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=txn.id,
        company_id=company_id,
        actor_id=started_by_id,
        body=(
            f"Payment of {fmt_money(total, cur)}{charge_text} started from the "
            f"{_via_label(started_via)} for {description}; the payer was sent "
            "to the payment page."
        ),
    )
    return StartOut(reference=reference, redirect_url=result.redirect_url)


def _via_label(via: StartedVia) -> str:
    from ..models import STARTED_VIA_LABELS

    return STARTED_VIA_LABELS[via.value].lower()


def recent_pending(
    db: Session, company_id: UUID, purpose: str, subject_id: UUID
) -> OpayTransaction | None:
    """A payment for the same thing started in the last half hour and not
    finished: the payer may be about to pay twice."""
    since = _now() - timedelta(minutes=RECENT_MINUTES)
    return (
        db.query(OpayTransaction)
        .filter(
            OpayTransaction.company_id == company_id,
            OpayTransaction.purpose == purpose,
            OpayTransaction.subject_id == subject_id,
            OpayTransaction.status == TxnStatus.pending,
            OpayTransaction.created_at >= since,
        )
        .order_by(OpayTransaction.created_at.desc())
        .first()
    )


# ── Finding ───────────────────────────────────────────────────────────────────


def by_reference(
    db: Session, reference: str, *, company_id: UUID | None = None
) -> OpayTransaction | None:
    query = db.query(OpayTransaction).filter(OpayTransaction.reference == reference)
    if company_id is not None:
        query = query.filter(OpayTransaction.company_id == company_id)
    return query.first()


def get_row(db: Session, txn_id: UUID, *, company_id: UUID) -> OpayTransaction:
    from fastapi import HTTPException, status

    row = (
        db.query(OpayTransaction)
        .filter(OpayTransaction.id == txn_id, OpayTransaction.company_id == company_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Online payment not found."
        )
    return row


def transactions_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    status: TxnStatus | None = None,
    purpose: str | None = None,
    attention: bool = False,
    subject_id: UUID | None = None,
    date_from=None,
    date_to=None,
    sort: str | None = None,
):
    query = db.query(OpayTransaction).filter(OpayTransaction.company_id == company_id)
    if status is not None:
        query = query.filter(OpayTransaction.status == status)
    if purpose:
        query = query.filter(OpayTransaction.purpose == purpose)
    if attention:
        query = query.filter(
            or_(
                OpayTransaction.status == TxnStatus.needs_attention,
                OpayTransaction.credit_state.in_(
                    [CreditState.open, CreditState.refund_pending]
                ),
            )
        )
    if subject_id is not None:
        query = query.filter(OpayTransaction.subject_id == subject_id)
    if date_from:
        query = query.filter(func.date(OpayTransaction.created_at) >= date_from)
    if date_to:
        query = query.filter(func.date(OpayTransaction.created_at) <= date_to)
    cond = ilike_any(
        q,
        OpayTransaction.reference,
        OpayTransaction.subject_label,
        OpayTransaction.description,
        OpayTransaction.payer_email,
        OpayTransaction.payer_name,
        OpayTransaction.result_label,
    )
    if cond is not None:
        query = query.filter(cond)
    return apply_sort(
        query,
        sort,
        TXN_SORT_COLUMNS,
        default=[OpayTransaction.created_at.desc()],
        tiebreak=OpayTransaction.id,
    )


def list_item(row: OpayTransaction) -> TxnListItem:
    return TxnListItem(
        id=row.id,
        reference=row.reference,
        created_at=row.created_at,
        purpose=row.purpose,
        purpose_label=purpose_label(row.purpose),
        subject_id=row.subject_id,
        subject_label=row.subject_label,
        description=row.description,
        payer_email=row.payer_email,
        payer_name=row.payer_name,
        amount=float(q2(row.amount)),
        charge=float(q2(row.charge)),
        total=float(q2(row.total)),
        currency=row.currency,
        status=row.status,
        credit_amount=float(q2(row.credit_amount)),
        credit_state=row.credit_state,
        channel=row.channel,
        paid_at=row.paid_at,
        started_via=row.started_via,
        result_label=row.result_label,
    )


def actions(row: OpayTransaction) -> TxnActions:
    purpose = get_purpose(row.purpose)
    return TxnActions(
        check=row.status in (TxnStatus.pending, TxnStatus.failed, TxnStatus.abandoned)
        or row.credit_state == CreditState.refund_pending,
        retry=row.status == TxnStatus.needs_attention and row.booked_at is None,
        apply_credit=row.credit_state == CreditState.open
        and row.credit_payment_id is not None
        and purpose is not None
        and purpose.key == "fee_bills",
        refund=row.credit_state == CreditState.open and q2(row.credit_amount) > ZERO,
        delete=row.status in DELETABLE,
    )


def txn_out(db: Session, row: OpayTransaction) -> TxnOut:
    db.refresh(row)
    settings = find_settings(db, row.company_id)
    purpose = get_purpose(row.purpose)
    settlement: OpaySettlement | None = row.settlement
    path = None
    if purpose is not None and purpose.result_path is not None:
        path = purpose.result_path(db, row)
    return TxnOut(
        **list_item(row).model_dump(),
        provider=row.provider,
        provider_txn_id=row.provider_txn_id,
        gateway_status=row.gateway_status,
        gateway_fee=float(q2(row.gateway_fee)) if row.gateway_fee is not None else None,
        checked_at=row.checked_at,
        booked_at=row.booked_at,
        attention=row.attention,
        started_by=user_name(row.started_by),
        result_model=row.result_model,
        result_id=row.result_id,
        result_path=path,
        refund_amount=float(q2(row.refund_amount))
        if row.refund_amount is not None
        else None,
        refund_reason=row.refund_reason,
        refund_requested_at=row.refund_requested_at,
        refund_requested_by=user_name(row.refund_requested_by),
        refund_done_at=row.refund_done_at,
        settlement=SettlementBrief(
            id=settlement.id,
            provider_settlement_id=settlement.provider_settlement_id,
            date=settlement.date,
        )
        if settlement is not None and settlement.status.value == "recorded"
        else None,
        test_mode=bool(settings and test_mode(db, settings)),
        actions=actions(row),
    )


def payer_status(db: Session, row: OpayTransaction) -> PayerStatus:
    settings = find_settings(db, row.company_id)
    shown = {
        TxnStatus.pending: "pending",
        TxnStatus.processing: "pending",
        TxnStatus.paid: "paid",
        TxnStatus.failed: "failed",
        TxnStatus.abandoned: "abandoned",
        TxnStatus.needs_attention: "problem",
    }[row.status]
    return PayerStatus(
        reference=row.reference,
        status=shown,
        description=row.description,
        amount=float(q2(row.amount)),
        charge=float(q2(row.charge)),
        total=float(q2(row.total)),
        currency=row.currency,
        paid_at=row.paid_at,
        result_label=row.result_label if row.status == TxnStatus.paid else None,
        credit_amount=float(q2(row.credit_amount)),
        test_mode=bool(settings and test_mode(db, settings)),
    )


# ── Deleting ──────────────────────────────────────────────────────────────────

CANT_DELETE = "Only failed and abandoned payments can be deleted; they took no money."


def delete(db: Session, txn_id: UUID, *, company_id: UUID) -> None:
    row = get_row(db, txn_id, company_id=company_id)
    if row.status not in DELETABLE:
        raise conflict(CANT_DELETE)
    db.delete(row)
    safe_commit(db)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkDeleteResult:
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for txn_id in dict.fromkeys(ids):
        row = (
            db.query(OpayTransaction)
            .filter(
                OpayTransaction.id == txn_id, OpayTransaction.company_id == company_id
            )
            .first()
        )
        if row is None:
            failed.append(BulkDeleteFailure(id=txn_id, label="", reason="Not found."))
            continue
        if row.status not in DELETABLE:
            failed.append(
                BulkDeleteFailure(id=row.id, label=row.reference, reason=CANT_DELETE)
            )
            continue
        db.delete(row)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)
