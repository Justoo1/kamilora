"""Invoice ↔ payment/credit-note reconciliation: pairing, matching codes.

Two layers (spec 3.2):

- A **pure** layer (``pair_lines``) that only knows about balances and dates —
  no DB, unit-testable with plain fixtures.
- A **service** layer (``reconcile``, ``unreconcile``, ``get_group``) that
  locks nothing more than the rest of this module already does, derives every
  line's ``amount_residual``/``reconciled``/``matching_number`` from the
  ``AccPartialReconcile`` rows that exist (never decrements a residual in
  place), and keeps the touched invoice's own ``amount_residual``/``status``
  in step so there is exactly one number a user ever sees for "how much is
  still open" (CLAUDE.md CB-19/CB-24 apply to every write here: a specific
  error per rule, and an append-only log entry per action).

Worked example for the residual formula (the one thing in this file that is
not allowed to be subtly backwards): an invoice posts its own AR line with
balance +100 (debit 100, credit 0). A payment settles it in full: the
payment's move carries a credit line on the same AR account, balance -100.
Reconciling the two creates one partial: ``debit_line_id`` = the invoice's
line, ``credit_line_id`` = the payment's line, ``amount`` = 100.

    invoice line  (debit_line_id in that partial): residual = balance(100)  - Σ(amount as debit_line_id)(100) = 0
    payment line  (credit_line_id in that partial): residual = balance(-100) + Σ(amount as credit_line_id)(100) = 0

So for any line: ``residual = balance − Σ(amount where this line is the
debit side) + Σ(amount where this line is the credit side)``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date as date_type
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session, joinedload

from api.v1.partners.models import Partner
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort

from .models import (
    AccFullReconcile,
    Account,
    AccountMove,
    AccountMoveLine,
    AccountType,
    AccPartialReconcile,
    AccReconciliationLog,
    Invoice,
    InvoiceStatus,
    Journal,
    MoveState,
    ReconciliationAction,
)

_ZERO = Decimal("0")


def _err(code_status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=code_status, detail={"code": code, "message": message}
    )


# ── Pure layer (no DB) ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PairingLine:
    """What the pairing algorithm needs to know about one journal item."""

    id: UUID
    balance: Decimal  # debit - credit, signed
    date_maturity: date_type | None
    date: date_type


@dataclass(frozen=True)
class Partial:
    debit_line_id: UUID
    credit_line_id: UUID
    amount: Decimal


class _Working:
    __slots__ = ("id", "residual")

    def __init__(self, line_id: UUID, residual: Decimal) -> None:
        self.id = line_id
        self.residual = residual


def pair_lines(
    lines: list[PairingLine], *, amount_limit: Decimal | None = None
) -> list[Partial]:
    """Pair debit lines against credit lines, smallest-first exhaustion.

    Sort key is ``(date_maturity or date, id)`` -- the id is a deliberate
    tie-breaker Odoo's own sort (a currency recordset as part of the key) does
    not have, which makes its result order-dependent on dict/set iteration.
    Zero-balance lines are the caller's responsibility to exclude; this
    function does not special-case them beyond simply never selecting them
    (a zero residual exhausts on the first comparison).
    """
    ordered = sorted(lines, key=lambda line: (line.date_maturity or line.date, line.id))
    debits = [_Working(line.id, line.balance) for line in ordered if line.balance > 0]
    credits = [_Working(line.id, -line.balance) for line in ordered if line.balance < 0]

    partials: list[Partial] = []
    remaining_limit = amount_limit
    di = ci = 0
    while di < len(debits) and ci < len(credits):
        if remaining_limit is not None and remaining_limit <= _ZERO:
            break
        debit, credit = debits[di], credits[ci]
        amount = min(debit.residual, credit.residual)
        if remaining_limit is not None:
            amount = min(amount, remaining_limit)
        if amount <= _ZERO:
            break
        partials.append(
            Partial(debit_line_id=debit.id, credit_line_id=credit.id, amount=amount)
        )
        debit.residual -= amount
        credit.residual -= amount
        if remaining_limit is not None:
            remaining_limit -= amount
        if debit.residual == _ZERO:
            di += 1
        if credit.residual == _ZERO:
            ci += 1
    return partials


# ── Service layer ─────────────────────────────────────────────────────────────


@dataclass
class ReconcileResult:
    partials: list[AccPartialReconcile]
    full_reconcile: AccFullReconcile | None
    group: list[AccountMoveLine]


def _load_and_validate(
    db: Session, line_ids: list[UUID], *, company_id: UUID
) -> list[AccountMoveLine]:
    unique_ids = set(line_ids)
    if len(unique_ids) < 2:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "not_enough_lines",
            "Select at least two journal items to reconcile.",
        )
    lines = (
        db.query(AccountMoveLine)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .options(joinedload(AccountMoveLine.move))
        .filter(
            AccountMoveLine.id.in_(unique_ids), AccountMoveLine.company_id == company_id
        )
        .all()
    )
    found = {line.id for line in lines}
    missing = unique_ids - found
    if missing:
        raise _err(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            "Journal item(s) not found: " + ", ".join(str(m) for m in missing),
        )

    account_ids = {line.account_id for line in lines}
    if len(account_ids) > 1:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "account_mismatch",
            "All selected journal items must be on the same account.",
        )
    account = db.query(Account).filter(Account.id == account_ids.pop()).first()
    if account is None or not account.is_reconcilable:
        name = account.name if account else "This account"
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "account_not_reconcilable",
            f"{name} is not marked as reconcilable.",
        )

    for line in lines:
        if line.move.state != MoveState.posted:
            raise _err(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "not_posted",
                "Only posted journal items can be reconciled.",
            )
        if line.reconciled:
            raise _err(
                status.HTTP_409_CONFLICT,
                "already_reconciled",
                "One of the selected journal items is already fully reconciled.",
            )
    return lines


def _sums_for_line(
    db: Session, line_id: UUID, *, company_id: UUID
) -> tuple[Decimal, Decimal]:
    debit_sum = (
        db.query(func.coalesce(func.sum(AccPartialReconcile.amount), 0))
        .filter(
            AccPartialReconcile.debit_line_id == line_id,
            AccPartialReconcile.company_id == company_id,
        )
        .scalar()
    )
    credit_sum = (
        db.query(func.coalesce(func.sum(AccPartialReconcile.amount), 0))
        .filter(
            AccPartialReconcile.credit_line_id == line_id,
            AccPartialReconcile.company_id == company_id,
        )
        .scalar()
    )
    return Decimal(debit_sum), Decimal(credit_sum)


def _sync_residual(db: Session, line: AccountMoveLine, *, company_id: UUID) -> bool:
    """Recompute ``amount_residual``/``reconciled`` from the partials that
    exist and set a provisional ``matching_number`` ('P' or None -- the
    caller overwrites it with the real code if the group turns out to be
    fully matched). Returns whether the line has any partial at all.
    """
    debit_sum, credit_sum = _sums_for_line(db, line.id, company_id=company_id)
    line.amount_residual = (line.debit - line.credit) - debit_sum + credit_sum
    line.reconciled = line.amount_residual == _ZERO
    has_partial = debit_sum != _ZERO or credit_sum != _ZERO
    line.matching_number = "P" if has_partial else None
    return has_partial


def get_group(
    db: Session, *, company_id: UUID, line_ids: set[UUID]
) -> list[AccountMoveLine]:
    """Every line transitively connected to ``line_ids`` through a partial."""
    seen = set(line_ids)
    frontier = list(line_ids)
    while frontier:
        rows = (
            db.query(
                AccPartialReconcile.debit_line_id, AccPartialReconcile.credit_line_id
            )
            .filter(
                AccPartialReconcile.company_id == company_id,
                or_(
                    AccPartialReconcile.debit_line_id.in_(frontier),
                    AccPartialReconcile.credit_line_id.in_(frontier),
                ),
            )
            .all()
        )
        next_frontier: list[UUID] = []
        for debit_id, credit_id in rows:
            for line_id in (debit_id, credit_id):
                if line_id not in seen:
                    seen.add(line_id)
                    next_frontier.append(line_id)
        frontier = next_frontier
    if not seen:
        return []
    return db.query(AccountMoveLine).filter(AccountMoveLine.id.in_(seen)).all()


def _group_partials(
    db: Session, *, company_id: UUID, line_ids: set[UUID]
) -> list[AccPartialReconcile]:
    """Every partial with at least one endpoint in ``line_ids``.

    Since ``line_ids`` is already the closure of a connected component, a
    partial reaching one of them has its other endpoint in the set too -- this
    returns exactly the group's internal edges, nothing dangling outside it.
    """
    return (
        db.query(AccPartialReconcile)
        .filter(
            AccPartialReconcile.company_id == company_id,
            or_(
                AccPartialReconcile.debit_line_id.in_(line_ids),
                AccPartialReconcile.credit_line_id.in_(line_ids),
            ),
        )
        .all()
    )


def _next_matching_code(db: Session) -> str:
    n = db.execute(text("SELECT nextval('acc_matching_code_seq')")).scalar()
    return f"A{n}"


def _recompute_invoice_status(
    db: Session, lines: list[AccountMoveLine], *, company_id: UUID
) -> None:
    move_ids = {line.move_id for line in lines}
    if not move_ids:
        return
    invoices = (
        db.query(Invoice)
        .filter(Invoice.company_id == company_id, Invoice.move_id.in_(move_ids))
        .all()
    )
    lines_by_move = {line.move_id: line for line in lines}
    for invoice in invoices:
        settlement_line = lines_by_move.get(invoice.move_id)
        if settlement_line is None:
            continue
        invoice.amount_residual = abs(settlement_line.amount_residual)
        if invoice.amount_residual == _ZERO:
            invoice.status = InvoiceStatus.paid
        elif invoice.status in (InvoiceStatus.paid, InvoiceStatus.reversed):
            # Unreconciling reopened it. `reversed` is reached the same way as
            # `paid` -- a credit note's settlement line pairs against this
            # one's through this engine too (services.post_credit_note) -- so
            # undoing that pairing reopens it exactly like a cash payment
            # would. services.py decides whether a now-`posted` invoice should
            # actually read `reversed` again (a credit note still fully
            # covering it); this function only ever knows about `paid`.
            invoice.status = InvoiceStatus.posted


def _write_log(
    db: Session,
    *,
    company_id: UUID,
    action: ReconciliationAction,
    line_ids: list[UUID],
    partial_ids: list[UUID],
    matching_code: str | None,
    amount: Decimal,
    user_id: UUID | None,
    reason: str | None = None,
) -> None:
    db.add(
        AccReconciliationLog(
            company_id=company_id,
            action=action,
            line_ids=[str(i) for i in line_ids],
            partial_ids=[str(i) for i in partial_ids],
            matching_code=matching_code,
            amount=amount,
            reason=reason,
            user_id=user_id,
        )
    )


def resolve_matching_code(
    db: Session, code: str, *, company_id: UUID
) -> list[AccountMoveLine]:
    """Every line stamped with this matching code (spec 6.3)."""
    full = (
        db.query(AccFullReconcile)
        .filter(
            AccFullReconcile.company_id == company_id, AccFullReconcile.name == code
        )
        .first()
    )
    if full is None:
        raise _err(status.HTTP_404_NOT_FOUND, "not_found", "No such matching code.")
    return (
        db.query(AccountMoveLine)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.full_reconcile_id == full.id,
        )
        .all()
    )


def list_log(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
    matching_code: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[AccReconciliationLog]:
    query = db.query(AccReconciliationLog).filter(
        AccReconciliationLog.company_id == company_id
    )
    if user_id is not None:
        query = query.filter(AccReconciliationLog.user_id == user_id)
    if matching_code is not None:
        query = query.filter(AccReconciliationLog.matching_code == matching_code)
    return (
        query.order_by(AccReconciliationLog.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


def consistency_check(db: Session, *, company_id: UUID) -> list[dict]:
    """Nightly review list (spec 6.4): never auto-corrects, only reports.

    Checks, each independent of the others:
    - a matching code on an account that isn't reconcilable;
    - ``reconciled`` with no ``full_reconcile_id``;
    - a full reconcile whose member lines don't net to zero;
    - a line whose partials add up to more than its own balance.
    """
    findings: list[dict] = []

    stray_codes = (
        db.query(AccountMoveLine)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.matching_number.isnot(None),
            Account.is_reconcilable.is_(False),
        )
        .all()
    )
    for line in stray_codes:
        findings.append(
            {
                "kind": "matching_code_on_non_reconcilable_account",
                "line_id": line.id,
                "account_id": line.account_id,
                "matching_number": line.matching_number,
            }
        )

    # A single line can be fully consumed (its own residual is zero, so it is
    # individually `reconciled`) while the rest of its group is still open --
    # that's the normal "P" in-progress state, not a bug. The real invariant
    # is group-level: once *every* line in a connected group has residual
    # zero, the group as a whole should have been stamped with a full
    # reconcile; if it wasn't, the engine missed it.
    candidates = (
        db.query(AccountMoveLine.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.reconciled.is_(True),
            AccountMoveLine.full_reconcile_id.is_(None),
        )
        .all()
    )
    checked_groups: set[frozenset] = set()
    for (line_id,) in candidates:
        group = get_group(db, company_id=company_id, line_ids={line_id})
        group_key = frozenset(line.id for line in group)
        if group_key in checked_groups:
            continue
        checked_groups.add(group_key)
        if (
            group
            and all(line.reconciled for line in group)
            and not any(line.full_reconcile_id for line in group)
        ):
            findings.append(
                {
                    "kind": "reconciled_group_with_no_full_reconcile",
                    "line_ids": [line.id for line in group],
                }
            )

    full_reconciles = (
        db.query(AccFullReconcile)
        .filter(AccFullReconcile.company_id == company_id)
        .all()
    )
    for full in full_reconciles:
        total = (
            db.query(
                func.coalesce(
                    func.sum(AccountMoveLine.debit - AccountMoveLine.credit), 0
                )
            )
            .filter(AccountMoveLine.full_reconcile_id == full.id)
            .scalar()
        )
        if Decimal(total) != _ZERO:
            findings.append(
                {
                    "kind": "full_reconcile_does_not_net_to_zero",
                    "full_reconcile_id": full.id,
                    "matching_code": full.name,
                    "total": Decimal(total),
                }
            )

    lines = (
        db.query(AccountMoveLine).filter(AccountMoveLine.company_id == company_id).all()
    )
    for line in lines:
        debit_sum, credit_sum = _sums_for_line(db, line.id, company_id=company_id)
        matched = debit_sum + credit_sum
        if matched > abs(line.debit - line.credit):
            findings.append(
                {
                    "kind": "partials_exceed_line_balance",
                    "line_id": line.id,
                    "balance": line.debit - line.credit,
                    "matched": matched,
                }
            )

    return findings


def reconcile(
    db: Session,
    *,
    company_id: UUID,
    line_ids: list[UUID],
    user_id: UUID | None,
    amount_limit: Decimal | None = None,
) -> ReconcileResult:
    """Pair the selected journal items and stamp a matching code if they --
    together with anything already partially matched to them -- now net to
    zero. One transaction; the caller still owns ``safe_commit``'s outer
    boundary only in the sense that this function commits itself (matching
    every other write path in this module)."""
    lines = _load_and_validate(db, line_ids, company_id=company_id)
    # ``amount_residual``, not the line's raw balance: a line selected again in
    # a later call (the invoice's own term line, paired against a second,
    # separate payment) must offer only what an earlier reconcile() left open,
    # not its full original face value a second time.
    pairing_input = [
        PairingLine(
            id=line.id,
            balance=line.amount_residual,
            date_maturity=line.date_maturity,
            date=line.move.date,
        )
        for line in lines
        if line.amount_residual != _ZERO
    ]
    partials = pair_lines(pairing_input, amount_limit=amount_limit)
    if not partials:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "nothing_to_reconcile",
            "The selected journal items don't offset each other.",
        )

    max_date = max(line.move.date for line in lines)
    new_rows: list[AccPartialReconcile] = []
    for partial in partials:
        row = AccPartialReconcile(
            company_id=company_id,
            debit_line_id=partial.debit_line_id,
            credit_line_id=partial.credit_line_id,
            amount=partial.amount,
            max_date=max_date,
            created_by=user_id,
        )
        db.add(row)
        new_rows.append(row)
    safe_flush(db)

    group_ids = {line.id for line in lines}
    group = get_group(db, company_id=company_id, line_ids=group_ids)
    for line in group:
        _sync_residual(db, line, company_id=company_id)

    full_reconcile: AccFullReconcile | None = None
    if group and all(line.reconciled for line in group):
        code = _next_matching_code(db)
        full_reconcile = AccFullReconcile(company_id=company_id, name=code)
        db.add(full_reconcile)
        safe_flush(db)
        group_ids_full = {line.id for line in group}
        for line in group:
            line.full_reconcile_id = full_reconcile.id
            line.matching_number = code
        for partial in _group_partials(
            db, company_id=company_id, line_ids=group_ids_full
        ):
            partial.full_reconcile_id = full_reconcile.id

    _write_log(
        db,
        company_id=company_id,
        action=ReconciliationAction.reconcile,
        line_ids=[line.id for line in group],
        partial_ids=[row.id for row in new_rows],
        matching_code=full_reconcile.name if full_reconcile else None,
        amount=sum((p.amount for p in partials), _ZERO),
        user_id=user_id,
    )
    _recompute_invoice_status(db, lines, company_id=company_id)
    safe_commit(db)
    return ReconcileResult(
        partials=new_rows, full_reconcile=full_reconcile, group=group
    )


def unreconcile(
    db: Session,
    *,
    company_id: UUID,
    partial_ids: list[UUID] | None = None,
    line_ids: list[UUID] | None = None,
    full_reconcile_id: UUID | None = None,
    user_id: UUID | None,
    reason: str,
) -> None:
    """Delete the selected partials (or every partial of the given lines /
    full reconcile). Removing one partial of a full reconcile removes the
    *whole* full reconcile and its code -- the other partials in the group
    stay, now marked ``'P'`` (spec 1.6)."""
    if not reason or not reason.strip():
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "reason_required",
            "A reason is required to unreconcile.",
        )

    query = db.query(AccPartialReconcile).filter(
        AccPartialReconcile.company_id == company_id
    )
    if partial_ids:
        query = query.filter(AccPartialReconcile.id.in_(partial_ids))
    elif line_ids:
        query = query.filter(
            or_(
                AccPartialReconcile.debit_line_id.in_(line_ids),
                AccPartialReconcile.credit_line_id.in_(line_ids),
            )
        )
    elif full_reconcile_id:
        query = query.filter(AccPartialReconcile.full_reconcile_id == full_reconcile_id)
    else:
        raise _err(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "nothing_selected",
            "Nothing was selected to unreconcile.",
        )

    partials = query.all()
    if not partials:
        raise _err(
            status.HTTP_404_NOT_FOUND, "not_found", "No matching reconciliation found."
        )

    touched_full_ids = {p.full_reconcile_id for p in partials if p.full_reconcile_id}
    affected_line_ids = set()
    removed_partial_ids = [p.id for p in partials]
    removed_amount = sum((p.amount for p in partials), _ZERO)
    for p in partials:
        affected_line_ids.add(p.debit_line_id)
        affected_line_ids.add(p.credit_line_id)

    member_line_ids: set[UUID] = set()
    if touched_full_ids:
        member_line_ids = {
            row.id
            for row in db.query(AccountMoveLine.id).filter(
                AccountMoveLine.full_reconcile_id.in_(touched_full_ids)
            )
        }

    for p in partials:
        db.delete(p)
    safe_flush(db)

    if touched_full_ids:
        db.query(AccountMoveLine).filter(
            AccountMoveLine.full_reconcile_id.in_(touched_full_ids)
        ).update({"full_reconcile_id": None}, synchronize_session=False)
        db.query(AccPartialReconcile).filter(
            AccPartialReconcile.full_reconcile_id.in_(touched_full_ids)
        ).update({"full_reconcile_id": None}, synchronize_session=False)
        db.query(AccFullReconcile).filter(
            AccFullReconcile.id.in_(touched_full_ids)
        ).delete(synchronize_session=False)
        safe_flush(db)

    recompute_ids = affected_line_ids | member_line_ids
    lines = (
        db.query(AccountMoveLine).filter(AccountMoveLine.id.in_(recompute_ids)).all()
    )
    for line in lines:
        _sync_residual(db, line, company_id=company_id)

    _write_log(
        db,
        company_id=company_id,
        action=ReconciliationAction.unreconcile,
        line_ids=list(recompute_ids),
        partial_ids=removed_partial_ids,
        matching_code=None,
        amount=removed_amount,
        user_id=user_id,
        reason=reason,
    )
    _recompute_invoice_status(db, lines, company_id=company_id)
    safe_commit(db)


# ── Journal Items list ────────────────────────────────────────────────────────

JOURNAL_ITEM_SORT_COLUMNS = {
    "date": AccountMove.date,
    "due_date": AccountMoveLine.date_maturity,
    "journal": func.lower(Journal.name),
    "account": func.lower(Account.code),
    "partner": func.lower(Partner.name),
    "name": func.lower(AccountMoveLine.name),
    "debit": AccountMoveLine.debit,
    "credit": AccountMoveLine.credit,
    "balance": AccountMoveLine.debit - AccountMoveLine.credit,
    "amount_residual": AccountMoveLine.amount_residual,
    "matching_number": func.lower(AccountMoveLine.matching_number),
}


def list_journal_items(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    account_id: UUID | None = None,
    partner_id: UUID | None = None,
    journal_id: UUID | None = None,
    state: str | None = None,  # "posted" (default) | "draft" | "all"
    matching: str | None = None,  # "A123" | "P" | "any" | "none"
    unreconciled: bool = False,
    receivable: bool = False,
    payable: bool = False,
    overdue: bool = False,
    q: str | None = None,
    sort: str | None = None,
) -> list[AccountMoveLine]:
    """Every journal item matching the filters, enriched for the list (spec 5).

    Loads the full filtered set (matching every other list endpoint in this
    module, e.g. ``list_payments``/``list_invoices``, which paginate an
    in-memory list rather than push LIMIT/OFFSET to SQL) -- a safeguard for
    very large filtered sets is future work, not a gap introduced here.
    """
    query = (
        db.query(AccountMoveLine)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .join(Journal, Journal.id == AccountMove.journal_id)
        .outerjoin(Partner, Partner.id == AccountMoveLine.partner_id)
        .options(joinedload(AccountMoveLine.move), joinedload(AccountMoveLine.account))
        .filter(AccountMoveLine.company_id == company_id)
    )

    if state in (None, "posted"):
        query = query.filter(AccountMove.state == MoveState.posted)
    elif state == "draft":
        query = query.filter(AccountMove.state == MoveState.draft)
    # "all" -- no state filter.

    if date_from:
        query = query.filter(AccountMove.date >= date_from)
    if date_to:
        query = query.filter(AccountMove.date <= date_to)
    if account_id:
        query = query.filter(AccountMoveLine.account_id == account_id)
    if partner_id:
        query = query.filter(AccountMoveLine.partner_id == partner_id)
    if journal_id:
        query = query.filter(AccountMove.journal_id == journal_id)

    if matching == "none":
        query = query.filter(AccountMoveLine.matching_number.is_(None))
    elif matching == "any":
        query = query.filter(AccountMoveLine.matching_number.isnot(None))
    elif matching == "P":
        query = query.filter(AccountMoveLine.matching_number == "P")
    elif matching:
        query = query.filter(AccountMoveLine.matching_number == matching)

    # Odoo's own "Unreconciled" ignores partial matches (a half-paid line
    # looks settled); this definition doesn't (spec 5.2/9.2).
    if unreconciled:
        query = query.filter(
            AccountMoveLine.reconciled.is_(False), AccountMoveLine.amount_residual != 0
        )

    # Account.type is the closest this schema has to Odoo's receivable/payable
    # split (no dedicated internal_type column yet) -- a reconcilable asset
    # account is a receivable-style control account, a reconcilable liability
    # one is payable-style.
    if receivable:
        query = query.filter(
            Account.type == AccountType.asset, Account.is_reconcilable.is_(True)
        )
    if payable:
        query = query.filter(
            Account.type == AccountType.liability, Account.is_reconcilable.is_(True)
        )

    if overdue:
        from core.validators import company_today

        today = company_today(db, company_id)
        query = query.filter(
            AccountMoveLine.date_maturity.isnot(None),
            AccountMoveLine.date_maturity < today,
            AccountMoveLine.reconciled.is_(False),
        )

    cond = ilike_any(
        q,
        AccountMove.name,
        AccountMove.ref,
        AccountMoveLine.name,
        Partner.name,
        Account.code,
        Account.name,
    )
    if cond is not None:
        query = query.filter(cond)

    query = apply_sort(
        query,
        sort,
        JOURNAL_ITEM_SORT_COLUMNS,
        default=[AccountMove.date.desc()],
        tiebreak=AccountMoveLine.id,
    )
    lines = query.all()

    journal_ids = {line.move.journal_id for line in lines}
    journal_map: dict[UUID, str] = {}
    if journal_ids:
        journal_map = dict(
            db.query(Journal.id, Journal.name).filter(Journal.id.in_(journal_ids)).all()
        )

    partner_ids = {line.partner_id for line in lines if line.partner_id}
    partner_map: dict[UUID, str] = {}
    if partner_ids:
        partner_map = dict(
            db.query(Partner.id, Partner.name).filter(Partner.id.in_(partner_ids)).all()
        )

    for line in lines:
        _attach_list_fields(line, journal_map=journal_map, partner_map=partner_map)

    return lines


def _attach_list_fields(
    line: AccountMoveLine,
    *,
    journal_map: dict[UUID, str],
    partner_map: dict[UUID, str],
) -> None:
    """Flattens move/account/partner/journal names onto the line for
    ``JournalItemResponse`` -- ``AccountMoveLine`` has a relationship to its
    move and account, but not to its journal (that's the move's) or its
    partner (no relationship defined; resolved in bulk by the caller)."""
    line.move_name = line.move.name
    line.move_state = line.move.state
    line.journal_id = line.move.journal_id
    line.journal_name = journal_map.get(line.move.journal_id) or "—"
    line.ref = line.move.ref
    line.date = line.move.date
    line.due_date = line.date_maturity
    line.account_code = line.account.code
    line.account_name = line.account.name
    line.partner_name = partner_map.get(line.partner_id) if line.partner_id else None
    line.balance = line.debit - line.credit


def get_journal_item(
    db: Session, line_id: UUID, *, company_id: UUID
) -> AccountMoveLine:
    line = (
        db.query(AccountMoveLine)
        .options(joinedload(AccountMoveLine.move), joinedload(AccountMoveLine.account))
        .filter(AccountMoveLine.id == line_id, AccountMoveLine.company_id == company_id)
        .first()
    )
    if line is None:
        raise _err(status.HTTP_404_NOT_FOUND, "not_found", "Journal item not found.")
    partner_map: dict[UUID, str] = {}
    if line.partner_id:
        name = db.query(Partner.name).filter(Partner.id == line.partner_id).scalar()
        if name:
            partner_map[line.partner_id] = name
    journal_map = dict(
        db.query(Journal.id, Journal.name)
        .filter(Journal.id == line.move.journal_id)
        .all()
    )
    _attach_list_fields(line, journal_map=journal_map, partner_map=partner_map)
    return line
