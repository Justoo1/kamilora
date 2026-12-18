"""Gateway payouts: the report that matches each payout with our payments,
and recording one in the books.

Recording a payout posts, in the Online payments journal: Dr the bank
account (what arrived) and Dr gateway charges (what the gateway kept) / Cr
the clearing account (both). The amounts are the bursar's to confirm: they
are filled in from the payout, but the bank statement is the truth, and a
difference stays visible as the clearing account's balance.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import (
    Account,
    AccountMove,
    AccountMoveLine,
    Journal,
    JournalType,
    MoveState,
)
from core.db import safe_commit
from core.validators import company_today, field_error

from ..gateways import GatewayError, from_minor
from ..models import OpaySettlement, OpayTransaction, SettlementStatus
from ..schemas import (
    PayoutOut,
    PayoutReport,
    PayoutTxnOut,
    RecordedOut,
    RecordSettlementIn,
    Ref,
    SettlementListItem,
)
from .common import (
    ZERO,
    clearing_account_id,
    conflict,
    currency,
    fmt_money,
    gateway_for,
    get_settings_row,
    post_note,
    q2,
    unavailable,
)
from .confirm import manual_entry, undo_entry
from .transactions import user_name

RES_MODEL = OpaySettlement.__chatter_model__
#: The longest range one report asks the gateway about.
MAX_DAYS = 92


def clearing_balance(db: Session, company_id: UUID, account_id: UUID | None) -> Decimal:
    if account_id is None:
        return ZERO
    total = (
        db.query(
            func.coalesce(func.sum(AccountMoveLine.debit - AccountMoveLine.credit), 0)
        )
        .join(AccountMove, AccountMove.id == AccountMoveLine.move_id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
            AccountMoveLine.account_id == account_id,
        )
        .scalar()
    )
    return q2(total)


def _recorded_out(row: OpaySettlement) -> RecordedOut:
    return RecordedOut(
        id=row.id,
        date=row.date,
        amount_received=float(q2(row.amount_received)),
        charges=float(q2(row.charges)),
        bank_journal=Ref(id=row.bank_journal.id, name=row.bank_journal.name),
        move_id=row.move_id,
        move_name=row.move.name if row.move is not None else None,
        recorded_by=user_name(row.recorded_by),
        recorded_at=row.created_at,
    )


def payout_report(
    db: Session, *, company_id: UUID, date_from: date, date_to: date
) -> PayoutReport:
    if date_to < date_from:
        raise field_error("date_to", "To must be on or after From.")
    if (date_to - date_from).days > MAX_DAYS:
        raise field_error("date_to", f"Pick at most {MAX_DAYS} days at a time.")
    settings = get_settings_row(db, company_id)
    try:
        gateway = gateway_for(db, settings)
        payouts = gateway.payouts(date_from, date_to)
    except GatewayError as exc:
        raise unavailable(str(exc)) from exc
    refs = {t.reference for p in payouts for t in p.transactions}
    ours = {
        t.reference: t
        for t in db.query(OpayTransaction).filter(
            OpayTransaction.company_id == company_id,
            OpayTransaction.reference.in_(refs or {""}),
        )
    }
    recorded = {
        s.provider_settlement_id: s
        for s in db.query(OpaySettlement).filter(
            OpaySettlement.company_id == company_id,
            OpaySettlement.status == SettlementStatus.recorded,
            OpaySettlement.provider_settlement_id.in_(
                [p.provider_id for p in payouts] or [""]
            ),
        )
    }
    out = []
    for payout in payouts:
        rows = []
        for t in payout.transactions:
            mine = ours.get(t.reference)
            rows.append(
                PayoutTxnOut(
                    reference=t.reference,
                    amount=float(from_minor(t.amount_minor)),
                    fee=float(from_minor(t.fee_minor)),
                    txn_id=mine.id if mine else None,
                    description=mine.description if mine else None,
                    status=mine.status if mine else None,
                )
            )
        gross = sum((from_minor(t.amount_minor) for t in payout.transactions), ZERO)
        charges = sum((from_minor(t.fee_minor) for t in payout.transactions), ZERO)
        found = recorded.get(payout.provider_id)
        out.append(
            PayoutOut(
                provider_id=payout.provider_id,
                settled_on=payout.settled_on,
                status=payout.status,
                currency=payout.currency,
                paid=float(from_minor(payout.paid_minor))
                if payout.paid_minor is not None
                else None,
                gross=float(q2(gross)),
                charges=float(q2(charges)),
                net=float(q2(gross - charges)),
                transactions=rows,
                unknown_count=sum(1 for r in rows if r.txn_id is None),
                recorded=_recorded_out(found) if found else None,
            )
        )
    clearing = clearing_account_id(settings)
    account = db.get(Account, clearing) if clearing else None
    return PayoutReport(
        date_from=date_from,
        date_to=date_to,
        provider_label=gateway.label,
        currency=currency(db, company_id),
        payouts=out,
        clearing_balance=float(clearing_balance(db, company_id, clearing)),
        clearing_account=Ref(id=account.id, name=f"{account.code} {account.name}")
        if account
        else None,
    )


def _bank_account(
    db: Session, journal_id: UUID, company_id: UUID
) -> tuple[Journal, UUID]:
    journal = (
        db.query(Journal)
        .filter(Journal.id == journal_id, Journal.company_id == company_id)
        .first()
    )
    if journal is None:
        raise field_error("bank_journal_id", "Journal not found.")
    if journal.type != JournalType.bank:
        raise field_error("bank_journal_id", "Pick a bank journal.")
    account_id = journal.default_debit_account_id
    if account_id is None:
        raise field_error(
            "bank_journal_id",
            f"The {journal.name} journal has no bank account set in Accounting.",
        )
    return journal, account_id


def record_settlement(
    db: Session, data: RecordSettlementIn, *, company_id: UUID, actor_id: UUID | None
) -> SettlementListItem:
    settings = get_settings_row(db, company_id)
    clearing = clearing_account_id(settings)
    if clearing is None or settings.charges_account_id is None:
        raise conflict(
            "Set the Online payments journal and the gateway charges account in "
            "Fees → Configuration → Online payments first."
        )
    if data.date > company_today(db, company_id):
        raise field_error("date", "Date can't be in the future.")
    if data.amount_received + data.charges <= ZERO:
        raise field_error("amount_received", "Amount received can't be zero.")
    journal, bank_account = _bank_account(db, data.bank_journal_id, company_id)
    if journal.id == settings.journal_id:
        raise field_error(
            "bank_journal_id",
            "Pick the bank the money arrived in, not the Online payments journal.",
        )
    taken = (
        db.query(OpaySettlement)
        .filter(
            OpaySettlement.company_id == company_id,
            OpaySettlement.provider_settlement_id == data.provider_settlement_id,
            OpaySettlement.status == SettlementStatus.recorded,
        )
        .first()
    )
    if taken is not None:
        raise conflict(
            f"Payout {data.provider_settlement_id} was already recorded on "
            f"{taken.date.isoformat()}."
        )
    cur = currency(db, company_id)
    received = q2(data.amount_received)
    charges = q2(data.charges)
    name = f"Payout {data.provider_settlement_id}"
    lines = []
    if received > ZERO:
        lines.append((bank_account, "debit", received, f"{name} received"))
    if charges > ZERO:
        lines.append((settings.charges_account_id, "debit", charges, f"{name} charges"))
    lines.append((clearing, "credit", received + charges, name))
    move = manual_entry(
        db,
        company_id=company_id,
        journal_id=settings.journal_id,
        day=data.date,
        ref=name,
        lines=lines,
    )
    row = OpaySettlement(
        company_id=company_id,
        provider=settings.provider,
        provider_settlement_id=data.provider_settlement_id,
        settled_on=data.settled_on,
        date=data.date,
        bank_journal_id=journal.id,
        amount_received=received,
        charges=charges,
        move_id=move.id,
        status=SettlementStatus.recorded,
        recorded_by_id=actor_id,
    )
    db.add(row)
    db.flush()
    _link_transactions(db, row, data.references, company_id)
    safe_commit(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=row.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Recorded as journal entry {move.name}: {fmt_money(received, cur)} "
            f"received in {journal.name}, {fmt_money(charges, cur)} gateway charges."
        ),
    )
    return settlement_item(db, row)


def _link_transactions(
    db: Session, row: OpaySettlement, refs: list[str], company_id: UUID
) -> None:
    """Point the payout's transactions (as the report listed them) at it."""
    refs = [r for r in dict.fromkeys(refs) if r]
    if refs:
        db.query(OpayTransaction).filter(
            OpayTransaction.company_id == company_id,
            OpayTransaction.reference.in_(refs),
        ).update({OpayTransaction.settlement_id: row.id}, synchronize_session=False)


def get_settlement(
    db: Session, settlement_id: UUID, *, company_id: UUID
) -> OpaySettlement:
    row = (
        db.query(OpaySettlement)
        .filter(
            OpaySettlement.id == settlement_id, OpaySettlement.company_id == company_id
        )
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Payout not found."
        )
    return row


def undo_settlement(
    db: Session,
    settlement_id: UUID,
    reason: str,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> SettlementListItem:
    row = get_settlement(db, settlement_id, company_id=company_id)
    if row.status != SettlementStatus.recorded:
        raise conflict("This payout was already undone.")
    name = undo_entry(
        db, row.move_id, company_id=company_id, reason=f"Payout undone: {reason}"
    )
    row = get_settlement(db, settlement_id, company_id=company_id)
    row.status = SettlementStatus.undone
    row.undo_reason = reason
    row.undone_at = datetime.now(UTC)
    row.undone_by_id = actor_id
    row.move_id = None
    db.query(OpayTransaction).filter(
        OpayTransaction.company_id == company_id,
        OpayTransaction.settlement_id == row.id,
    ).update({OpayTransaction.settlement_id: None}, synchronize_session=False)
    safe_commit(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=row.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Undone{f' (journal entry {name} removed)' if name else ''}. "
            f"Reason: {reason}"
        ),
    )
    return settlement_item(db, row)


def settlement_item(db: Session, row: OpaySettlement) -> SettlementListItem:
    db.refresh(row)
    return SettlementListItem(
        id=row.id,
        provider_settlement_id=row.provider_settlement_id,
        settled_on=row.settled_on,
        date=row.date,
        bank_journal=Ref(id=row.bank_journal.id, name=row.bank_journal.name),
        amount_received=float(q2(row.amount_received)),
        charges=float(q2(row.charges)),
        status=row.status.value,
        move_name=row.move.name if row.move is not None else None,
        recorded_by=user_name(row.recorded_by),
        created_at=row.created_at,
    )


def bank_journals(db: Session, company_id: UUID) -> list[Ref]:
    settings = get_settings_row(db, company_id)
    rows = (
        db.query(Journal)
        .filter(
            Journal.company_id == company_id,
            Journal.type == JournalType.bank,
            Journal.default_debit_account_id.isnot(None),
        )
        .order_by(Journal.name)
        .all()
    )
    return [Ref(id=j.id, name=j.name) for j in rows if j.id != settings.journal_id]
