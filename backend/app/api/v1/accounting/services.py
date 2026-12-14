"""Accounting service layer — double-entry bookkeeping business logic.

Every financial operation (posting an invoice, bill, or credit note) calls
_build_move() which:
  1. Creates an AccountMove and its AccountMoveLine records.
  2. Asserts that total debits == total credits before flushing.
  3. Raises HTTP 422 if the entry would be unbalanced (hard guarantee).

Numbering conventions
---------------------
  Customer Invoices     : {seq:03d}{doy:03d}{y:02d}  e.g. 00817226  (resets daily)
  Vendor Bills          : BILL/{year}/{seq:04d}                      (resets yearly)
  Customer Credit Notes : RINV/{year}/{seq:05d}                      (resets yearly)
  Vendor Credit Notes   : RBILL/{year}/{seq:05d}                     (resets yearly)
  Payments              : PAY/{year}/{sequence:05d}

  Invoice/credit-note suffix = day-of-year (%(doy)s, 3 digits) + year-without-century (%(y)s, 2 digits).

Journal entry directions
------------------------
  Customer Invoice (out_invoice):
    DR Accounts Receivable      /  CR Revenue (per line)
  Vendor Bill (in_invoice):
    DR Expense (per line)       /  CR Accounts Payable
  Customer Credit Note (out_refund):
    DR Revenue (per line)       /  CR Accounts Receivable
  Vendor Credit Note (in_refund):
    DR Accounts Payable         /  CR Expense (per line)
  Invoice Payment:
    DR Cash / Bank              /  CR Accounts Receivable
  Bill Payment:
    DR Accounts Payable         /  CR Cash / Bank
"""

import csv
import io
import logging
import re
from collections.abc import Callable
from datetime import date as date_type
from decimal import ROUND_DOWN, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import String, cast, extract, func, or_
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.sql.elements import ColumnElement

from api.v1.partners.models import Partner
from api.v1.sequences import services as sequences_services
from core.db import register_constraint_message, safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.tax_utils import compute_line_taxes as _compute_line_taxes_util
from core.validators import FieldValueError, field_error, name_taken

from . import audit, outstanding, reconciliation
from .models import (
    AccBudgetLine,
    Account,
    AccountMove,
    AccountMoveLine,
    AccountType,
    AccPartialReconcile,
    BankStatement,
    BankStatementLine,
    BankStatementLineMove,
    BankStatementState,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    InvoiceType,
    Journal,
    JournalType,
    MoveState,
    MoveType,
    Payment,
    PaymentState,
    Tax,
    TaxAmountType,
    TaxGroup,
    TaxType,
)
from .schemas import (
    MAX_AMOUNT,
    AccountCreate,
    AccountUpdate,
    AutoMatchResponse,
    BankStatementCreate,
    BankStatementLineCreate,
    BankStatementLineUpdate,
    BankStatementUpdate,
    BillCreate,
    CreditNoteCreate,
    InvoiceCreate,
    InvoiceUpdate,
    JournalCreate,
    JournalEntryCreate,
    JournalUpdate,
    PaymentCreate,
    ReconcileInput,
    ReconcilePaymentInput,
    ResetOrCancelInput,
    ReverseInvoiceInput,
    TaxCreate,
    TaxGroupCreate,
    TaxGroupUpdate,
    TaxUpdate,
    check_document_dates,
    check_tax_amount,
)

# ── Constraint backstops (CB-19) ──────────────────────────────────────────────
# The services check these before writing and name the conflicting record; the
# registered wording is what a race past those checks reads instead of the
# generic "A conflicting record already exists."

for _name, _message in {
    "uq_account_code_per_company": "That account code is already used by another account.",
    "uq_journal_code_per_company": "That journal code is already used by another journal.",
    "uq_tax_group_name_per_company": "A tax group with that name already exists.",
    "uq_invoices_one_live_per_po": "This purchase order already has a bill.",
    "ck_invoice_line_qty_positive": "Quantity must be greater than zero.",
    "ck_invoice_line_price_non_negative": "Unit price can't be negative.",
    "ck_payment_amount_positive": "Amount must be greater than zero.",
    "ck_move_line_debit_non_negative": "Debit can't be negative.",
    "ck_move_line_credit_non_negative": "Credit can't be negative.",
    "ck_move_line_not_both_debit_and_credit": (
        "A journal item can't carry both a debit and a credit."
    ),
}.items():
    register_constraint_message(_name, _message)


# ── Internal helpers ──────────────────────────────────────────────────────────


def _line_journal_name(line: InvoiceLine, max_len: int = 240) -> str:
    """Return a short plain-text label for a journal entry line.

    Priority:
      1. line.product.name — when products are implemented, use that field here
      2. plain-text of line.description (HTML stripped + truncated)
    """
    # TODO: replace with `line.product.name` once products are implemented
    product_name: str | None = None

    if product_name:
        return product_name[:max_len]

    plain = re.sub(r"<[^>]+>", " ", line.description or "").strip()
    plain = re.sub(r"\s+", " ", plain)
    return plain[:max_len] if plain else "/"


logger = logging.getLogger(__name__)

_ZERO = Decimal("0")
_TOLERANCE = Decimal("0.01")
_Q6 = Decimal("0.000001")


def _compute_line_taxes(
    taxes: list[Tax], quantity: Decimal, price_unit: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    return _compute_line_taxes_util(taxes, quantity, price_unit)


def _line_tax_breakdown(line: InvoiceLine, is_refund: bool = False) -> dict:
    """Compute per-tax-account amounts for journal entry posting.

    Returns:
      base_amount  — revenue/expense credit/debit (subtotal + taxes without account)
      tax_lines    — list of {"account_id", "amount", "name"} for taxes that have
                     a dedicated account configured
    """
    if not line.taxes:
        return {"base_amount": line.subtotal, "tax_lines": []}

    tax_accounts: dict[str, dict] = {}
    no_account_tax = _ZERO
    running_base = line.subtotal

    for tax in sorted(line.taxes, key=lambda t: t.sequence):
        amt = Decimal(str(tax.amount))
        if tax.amount_type == TaxAmountType.percent:
            t = running_base * amt / 100
        elif tax.amount_type == TaxAmountType.fixed:
            t = amt * line.quantity
        elif tax.amount_type == TaxAmountType.division:
            r = amt / 100
            t = running_base * r / (1 - r) if r < 1 else _ZERO
        else:
            t = _ZERO
        t = t.quantize(_Q6, rounding=ROUND_DOWN)

        if tax.include_base_amount:
            running_base += t

        acct_id = tax.refund_account_id if is_refund else tax.account_id
        if acct_id:
            key = str(acct_id)
            if key in tax_accounts:
                tax_accounts[key]["amount"] += t
            else:
                tax_accounts[key] = {
                    "account_id": acct_id,
                    "amount": t,
                    "name": f"Tax: {tax.name}",
                }
        else:
            no_account_tax += t

    return {
        "base_amount": line.subtotal + no_account_tax,
        "tax_lines": list(tax_accounts.values()),
    }


def _assert_balanced(lines: list[AccountMoveLine]) -> None:
    """Raise 422 if the journal entry is not balanced (debits ≠ credits)."""
    total_debit = sum(ln.debit for ln in lines)
    total_credit = sum(ln.credit for ln in lines)
    if abs(total_debit - total_credit) > _TOLERANCE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Journal entry is not balanced: "
                f"debits={total_debit}, credits={total_credit}"
            ),
        )


def _require_account(
    db: Session, account_id: UUID, company_id: UUID, label: str
) -> Account:
    acc = (
        db.query(Account)
        .filter(Account.id == account_id, Account.company_id == company_id)
        .first()
    )
    if not acc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} account not found.",
        )
    return acc


def _require_journal(db: Session, journal_id: UUID, company_id: UUID) -> Journal:
    journal = (
        db.query(Journal)
        .options(
            joinedload(Journal.default_debit_account),
            joinedload(Journal.default_credit_account),
        )
        .filter(Journal.id == journal_id, Journal.company_id == company_id)
        .first()
    )
    if not journal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Journal not found.",
        )
    return journal


def _seq_suffix(d: date_type) -> tuple[int, int]:
    """Return (day_of_year, year_without_century) for the given date."""
    return d.timetuple().tm_yday, d.year % 100


def _next_invoice_ref(db: Session, company_id: UUID, year: int) -> str:
    """Auto-generate a sequential customer-invoice reference (REF/{year}/{n}).

    Used when a customer invoice is created without an explicit reference, so
    every invoice carries a systematic, sequential reference. Counts existing
    customer invoices for the company/year (across all statuses, since the ref
    is assigned at draft creation time) to derive the next number.
    """
    count = (
        db.query(func.count(Invoice.id))
        .filter(
            Invoice.company_id == company_id,
            extract("year", Invoice.date) == year,
            Invoice.invoice_type == InvoiceType.out_invoice,
        )
        .scalar()
    ) or 0
    return f"REF/{year}/{str(count + 1).zfill(5)}"


def _build_move(
    db: Session,
    *,
    company_id: UUID,
    journal_id: UUID,
    partner_id: UUID | None,
    entry_date: date_type,
    move_type: MoveType,
    name: str,
    ref: str | None,
    debit_lines: list[dict],  # [{"account_id": UUID, "amount": Decimal, "name": str}]
    credit_lines: list[dict],  # same shape
) -> AccountMove:
    """Create a posted AccountMove with balanced AccountMoveLine records."""
    move = AccountMove(
        company_id=company_id,
        journal_id=journal_id,
        partner_id=partner_id,
        date=entry_date,
        state=MoveState.posted,
        move_type=move_type,
        name=name,
        ref=ref,
    )
    db.add(move)
    db.flush()  # populate move.id

    aml_records: list[AccountMoveLine] = []

    for item in debit_lines:
        aml = AccountMoveLine(
            company_id=company_id,
            move_id=move.id,
            account_id=item["account_id"],
            partner_id=item.get("partner_id") or partner_id,
            name=item["name"],
            debit=item["amount"],
            credit=_ZERO,
            # Starts equal to balance (no partials yet exist for a brand-new
            # line); reconciliation.py takes over from here and never
            # decrements this in place (spec 1.5).
            amount_residual=item["amount"],
            date_maturity=item.get("date_maturity"),
        )
        db.add(aml)
        aml_records.append(aml)

    for item in credit_lines:
        aml = AccountMoveLine(
            company_id=company_id,
            move_id=move.id,
            account_id=item["account_id"],
            partner_id=item.get("partner_id") or partner_id,
            name=item["name"],
            debit=_ZERO,
            credit=item["amount"],
            amount_residual=-item["amount"],
            date_maturity=item.get("date_maturity"),
        )
        db.add(aml)
        aml_records.append(aml)

    _assert_balanced(aml_records)
    return move


def _build_invoice_lines(
    db: Session,
    invoice: Invoice,
    line_data_list,
    company_id: UUID,
) -> tuple[Decimal, Decimal, Decimal]:
    """Create InvoiceLine records and return (amount_untaxed, amount_tax, amount_total)."""
    total_untaxed = _ZERO
    total_tax = _ZERO

    # Document lines must use a P&L account. A customer document (invoice /
    # customer credit note) books revenue, so only income accounts apply. A
    # vendor document (bill / vendor credit note) books cost but may also net
    # against revenue, so income *and* expense accounts are allowed. Either way,
    # balance-sheet/control accounts (Accounts Receivable/Payable, Cash, Bank,
    # …) are posted automatically by the journal; using one on a line yields a
    # self-cancelling entry that silently drops out of the P&L, so reject it.
    customer_doc = invoice.invoice_type in (
        InvoiceType.out_invoice,
        InvoiceType.out_refund,
    )
    allowed_types = (
        {AccountType.income}
        if customer_doc
        else {AccountType.income, AccountType.expense}
    )

    for index, line_data in enumerate(line_data_list):
        row = f"Row {index + 1}: "
        account = _require_account(db, line_data.account_id, company_id, "Line account")
        if not account.is_active:
            # Archived records can't be used in new transactions (CB-27).
            raise field_error(
                f"lines.{index}.account_id",
                f"{row}Account '{account.code} {account.name}' is archived and "
                "can't be used on a document.",
            )
        if account.type not in allowed_types:
            allowed_label = " or ".join(sorted(t.value for t in allowed_types))
            raise field_error(
                f"lines.{index}.account_id",
                f"{row}Account '{account.name}' is a(n) {account.type.value} "
                f"account; {'customer' if customer_doc else 'vendor'} document "
                f"lines must use a(n) {allowed_label} account.",
            )
        discount = getattr(line_data, "discount", _ZERO) or _ZERO
        discount_factor = (1 - discount / 100).quantize(_Q6, rounding=ROUND_DOWN)
        discounted_price = (line_data.price_unit * discount_factor).quantize(
            _Q6, rounding=ROUND_DOWN
        )
        # Each factor is bounded by the schema, but their product still has to
        # fit the Numeric(18, 6) subtotal column (CB-07) — a 422, not a 500.
        if line_data.quantity * line_data.price_unit > MAX_AMOUNT:
            raise field_error(
                f"lines.{index}.price_unit",
                f"{row}Line total is too large. Lower the quantity or price.",
            )
        tax_ids = getattr(line_data, "tax_ids", []) or []
        taxes = (
            db.query(Tax)
            .filter(Tax.id.in_(tax_ids), Tax.company_id == company_id)
            .all()
            if tax_ids
            else []
        )
        if tax_ids and len(taxes) != len(set(tax_ids)):
            raise HTTPException(status_code=404, detail="One or more taxes not found.")
        archived = [t.name for t in taxes if not t.active]
        if archived:
            raise field_error(
                f"lines.{index}.tax_ids",
                f"{row}Tax '{archived[0]}' is archived and can't be used on a document.",
            )

        # net_base is tax-exclusive (inclusive taxes stripped out of discounted price).
        # price_total = net_base + price_tax regardless of inclusive/exclusive.
        net_base, price_tax, price_total = _compute_line_taxes(
            taxes, line_data.quantity, discounted_price
        )
        subtotal = net_base

        line = InvoiceLine(
            company_id=company_id,
            invoice_id=invoice.id,
            account_id=line_data.account_id,
            product_id=getattr(line_data, "product_id", None),
            description=line_data.description,
            sequence=index,
            quantity=line_data.quantity,
            price_unit=line_data.price_unit,
            discount=discount,
            subtotal=subtotal,
            price_tax=price_tax,
            price_total=price_total,
            # Set when the bill is raised from a purchase order, so the PO's
            # qty_billed rollup can find this line.
            purchase_order_line_id=getattr(line_data, "purchase_order_line_id", None),
        )
        db.add(line)
        db.flush()
        line.taxes = taxes

        # NAP-141 — which receipts or deliveries this line settles. Validated
        # here rather than at posting time so an over-billed quantity is caught
        # while the document is still a draft someone can fix.
        links = getattr(line_data, "settlements", None)
        if links:
            from api.v1.inventory.settlement import replace_settlements

            replace_settlements(
                db,
                company_id,
                line,
                links,
                credit_note=invoice.invoice_type
                in (InvoiceType.out_refund, InvoiceType.in_refund),
            )

        total_untaxed += subtotal
        total_tax += price_tax

    return total_untaxed, total_tax, total_untaxed + total_tax


# ── Accounts ──────────────────────────────────────────────────────────────────


def _account_code_taken(
    db: Session, code: str, company_id: UUID, exclude_id: UUID | None = None
) -> Account | None:
    """Codes are compared upper-cased, so ``ar-01`` and ``AR-01`` are one code (CB-13)."""
    query = db.query(Account).filter(
        Account.company_id == company_id,
        func.upper(func.trim(Account.code)) == code.strip().upper(),
    )
    if exclude_id is not None:
        query = query.filter(Account.id != exclude_id)
    return query.first()


def create_account(db: Session, data: AccountCreate, *, company_id: UUID) -> Account:
    existing = _account_code_taken(db, data.code, company_id)
    if existing:
        raise field_error(
            "code",
            f"An account with code '{existing.code}' already exists ({existing.name}).",
            status_code=status.HTTP_409_CONFLICT,
        )
    account = Account(company_id=company_id, **data.model_dump())
    db.add(account)
    safe_commit(db)
    db.refresh(account)
    return account


def delete_account(db: Session, account_id: UUID, *, company_id: UUID) -> None:
    account = _require_account(db, account_id, company_id, "Account")

    entry_count = (
        db.query(func.count(AccountMoveLine.id))
        .filter(AccountMoveLine.account_id == account_id)
        .scalar()
    ) or 0
    if entry_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This account is used by {entry_count} journal item(s) and can't "
                "be deleted. Archive it instead."
            ),
        )

    line_count = (
        db.query(func.count(InvoiceLine.id))
        .filter(InvoiceLine.account_id == account_id)
        .scalar()
    ) or 0
    if line_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This account is used on {line_count} invoice or bill line(s) and "
                "can't be deleted. Archive it instead."
            ),
        )

    budget_count = (
        db.query(func.count(func.distinct(AccBudgetLine.budget_id)))
        .filter(AccBudgetLine.account_id == account_id)
        .scalar()
    ) or 0
    if budget_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This account is used on {budget_count} budget(s) and can't be "
                "deleted. Archive it instead."
            ),
        )

    journal = (
        db.query(Journal)
        .filter(
            Journal.company_id == company_id,
            (Journal.default_debit_account_id == account_id)
            | (Journal.default_credit_account_id == account_id),
        )
        .first()
    )
    if journal:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This account is the default account of journal '{journal.name}' "
                "and can't be deleted. Update the journal first."
            ),
        )

    db.delete(account)
    safe_commit(db)


def update_account(
    db: Session, account_id: UUID, data: AccountUpdate, *, company_id: UUID
) -> Account:
    account = _require_account(db, account_id, company_id, "Account")
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "name" and value is None:
            continue  # name is required; an explicit null leaves it as is
        setattr(account, field, value)
    safe_commit(db)
    db.refresh(account)
    return account


def list_accounts(
    db: Session,
    *,
    company_id: UUID,
    active: bool | None = None,
    q: str | None = None,
) -> list[Account]:
    query = db.query(Account).filter(Account.company_id == company_id)
    if active is not None:
        query = query.filter(Account.is_active == active)
    cond = ilike_any(q, Account.code, Account.name)
    if cond is not None:
        query = query.filter(cond)
    accounts = query.order_by(Account.code.asc(), Account.id).all()

    # Net balance (debit - credit) per account over posted move lines.
    balances = dict(
        db.query(
            AccountMoveLine.account_id,
            func.coalesce(func.sum(AccountMoveLine.debit - AccountMoveLine.credit), 0),
        )
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMove.state == MoveState.posted,
        )
        .group_by(AccountMoveLine.account_id)
        .all()
    )
    for acct in accounts:
        acct.balance = balances.get(acct.id, _ZERO)
    return accounts


def get_account(db: Session, account_id: UUID, *, company_id: UUID) -> Account:
    return _require_account(db, account_id, company_id, "Account")


# ── Journals ──────────────────────────────────────────────────────────────────


def _check_journal_name(
    db: Session, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        Journal.name,
        name,
        scope=(Journal.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=Journal.id,
    ):
        raise field_error(
            "name",
            f"A journal named '{name}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def create_journal(db: Session, data: JournalCreate, *, company_id: UUID) -> Journal:
    existing = (
        db.query(Journal)
        .filter(
            Journal.company_id == company_id,
            func.upper(func.trim(Journal.code)) == data.code.upper(),
        )
        .first()
    )
    if existing:
        raise field_error(
            "code",
            f"Journal code '{existing.code}' already exists ({existing.name}).",
            status_code=status.HTTP_409_CONFLICT,
        )
    _check_journal_name(db, data.name, company_id)
    payload = data.model_dump()
    for field in ("default_debit_account_id", "default_credit_account_id"):
        acct_id = payload.get(field)
        if acct_id:
            _require_account(db, acct_id, company_id, "Default")

    journal = Journal(company_id=company_id, **payload)
    db.add(journal)
    safe_commit(db)
    db.refresh(journal)
    return journal


def delete_journal(db: Session, journal_id: UUID, *, company_id: UUID) -> None:
    journal = _require_journal(db, journal_id, company_id)
    uses = [
        (
            db.query(func.count(Invoice.id))
            .filter(Invoice.journal_id == journal_id)
            .scalar(),
            "invoice(s), bill(s) or credit note(s)",
        ),
        (
            db.query(func.count(AccountMove.id))
            .filter(AccountMove.journal_id == journal_id)
            .scalar(),
            "journal entr(ies)",
        ),
        (
            db.query(func.count(Payment.id))
            .filter(Payment.journal_id == journal_id)
            .scalar(),
            "payment(s)",
        ),
        (
            db.query(func.count(BankStatement.id))
            .filter(BankStatement.journal_id == journal_id)
            .scalar(),
            "bank statement(s)",
        ),
    ]
    for count, what in uses:
        if count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Journal '{journal.name}' is used by {count} {what} and can't "
                    "be deleted."
                ),
            )
    db.delete(journal)
    safe_commit(db)


def update_journal(
    db: Session, journal_id: UUID, data: JournalUpdate, *, company_id: UUID
) -> Journal:
    journal = _require_journal(db, journal_id, company_id)
    update_data = data.model_dump(exclude_unset=True)
    if update_data.get("name"):
        _check_journal_name(db, update_data["name"], company_id, exclude_id=journal.id)
    elif "name" in update_data:
        update_data.pop("name")  # explicit null: name is required, keep it
    for field in ("default_debit_account_id", "default_credit_account_id"):
        if field in update_data and update_data[field] is not None:
            _require_account(db, update_data[field], company_id, "Default")
    for field, value in update_data.items():
        setattr(journal, field, value)
    safe_commit(db)
    db.refresh(journal)
    return journal


def list_journals(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[Journal]:
    query = db.query(Journal).filter(Journal.company_id == company_id)
    cond = ilike_any(q, Journal.name, Journal.code)
    if cond is not None:
        query = query.filter(cond)
    journals = query.order_by(Journal.code.asc(), Journal.id).all()

    # Turnover per journal: SUM(debit) over posted move lines (equals SUM(credit)
    # for balanced entries, so this is the journal's total activity, not a net of 0).
    turnover = dict(
        db.query(
            AccountMove.journal_id,
            func.coalesce(func.sum(AccountMoveLine.debit), 0),
        )
        .join(AccountMoveLine, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMove.company_id == company_id,
            AccountMove.state == MoveState.posted,
        )
        .group_by(AccountMove.journal_id)
        .all()
    )
    for journal in journals:
        journal.balance = turnover.get(journal.id, _ZERO)
    return journals


# ── Tax Groups ────────────────────────────────────────────────────────────────


def _check_tax_group_name(
    db: Session, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        TaxGroup.name,
        name,
        scope=(TaxGroup.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=TaxGroup.id,
    ):
        raise field_error(
            "name",
            f"A tax group named '{name}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def create_tax_group(
    db: Session, data: TaxGroupCreate, *, company_id: UUID
) -> TaxGroup:
    _check_tax_group_name(db, data.name, company_id)
    group = TaxGroup(company_id=company_id, **data.model_dump())
    db.add(group)
    safe_commit(db)
    db.refresh(group)
    return group


def get_tax_group(db: Session, group_id: UUID, *, company_id: UUID) -> TaxGroup:
    group = (
        db.query(TaxGroup)
        .filter(TaxGroup.id == group_id, TaxGroup.company_id == company_id)
        .first()
    )
    if not group:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tax group not found"
        )
    return group


def list_tax_groups(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[TaxGroup]:
    query = db.query(TaxGroup).filter(TaxGroup.company_id == company_id)
    cond = ilike_any(q, TaxGroup.name)
    if cond is not None:
        query = query.filter(cond)
    return query.order_by(
        TaxGroup.sequence.asc(), TaxGroup.name.asc(), TaxGroup.id
    ).all()


def update_tax_group(
    db: Session, group_id: UUID, data: TaxGroupUpdate, *, company_id: UUID
) -> TaxGroup:
    group = get_tax_group(db, group_id, company_id=company_id)
    update_data = data.model_dump(exclude_unset=True)
    if update_data.get("name"):
        _check_tax_group_name(db, update_data["name"], company_id, exclude_id=group.id)
    for field, value in update_data.items():
        if value is None and field in ("name", "sequence"):
            continue  # required columns: an explicit null leaves them as is
        setattr(group, field, value)
    safe_commit(db)
    db.refresh(group)
    return group


def delete_tax_group(db: Session, group_id: UUID, *, company_id: UUID) -> None:
    group = get_tax_group(db, group_id, company_id=company_id)
    count = (
        db.query(func.count(Tax.id)).filter(Tax.tax_group_id == group_id).scalar()
    ) or 0
    if count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Tax group '{group.name}' is used by {count} tax(es) and can't be "
                "deleted. Move those taxes to another group first."
            ),
        )
    db.delete(group)
    safe_commit(db)


# ── Taxes ─────────────────────────────────────────────────────────────────────


def _require_tax(db: Session, tax_id: UUID, company_id: UUID) -> Tax:
    tax = db.query(Tax).filter(Tax.id == tax_id, Tax.company_id == company_id).first()
    if not tax:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tax not found."
        )
    return tax


_TAX_USE_LABELS = {
    TaxType.sale: "sales",
    TaxType.purchase: "purchase",
    TaxType.none: "other",
}


def _check_tax_name(
    db: Session,
    name: str,
    type_tax_use: TaxType,
    company_id: UUID,
    exclude_id: UUID | None = None,
) -> None:
    """Tax names are unique per use, ignoring case and spacing (BUG-47 / CB-13).

    Scoped by ``type_tax_use`` as in Odoo: a "VAT 15%" sales tax and a
    "VAT 15%" purchase tax are two different taxes posting to different
    accounts; two "VAT 15%" sales taxes are a duplicate.
    """
    if name_taken(
        db,
        Tax.name,
        name,
        scope=(Tax.company_id == company_id, Tax.type_tax_use == type_tax_use),
        exclude_id=exclude_id,
        id_column=Tax.id,
    ):
        use = _TAX_USE_LABELS.get(type_tax_use, "other")
        raise field_error(
            "name",
            f"A {use} tax named '{name}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def create_tax(db: Session, data: TaxCreate, *, company_id: UUID) -> Tax:
    payload = data.model_dump()
    _check_tax_name(db, data.name, data.type_tax_use, company_id)
    if payload.get("tax_group_id"):
        get_tax_group(db, payload["tax_group_id"], company_id=company_id)
    for field in ("account_id", "refund_account_id"):
        if payload.get(field):
            _require_account(db, payload[field], company_id, "Tax")
    tax = Tax(company_id=company_id, **payload)
    db.add(tax)
    safe_commit(db)
    db.refresh(tax)
    return tax


def get_tax(db: Session, tax_id: UUID, *, company_id: UUID) -> Tax:
    return _require_tax(db, tax_id, company_id)


def list_taxes(
    db: Session,
    *,
    company_id: UUID,
    active_only: bool = True,
    q: str | None = None,
) -> list[Tax]:
    query = db.query(Tax).filter(Tax.company_id == company_id)
    if active_only:
        query = query.filter(Tax.active.is_(True))
    cond = ilike_any(q, Tax.name, Tax.description)
    if cond is not None:
        query = query.filter(cond)
    return query.order_by(Tax.sequence.asc(), Tax.name.asc(), Tax.id).all()


def update_tax(db: Session, tax_id: UUID, data: TaxUpdate, *, company_id: UUID) -> Tax:
    tax = _require_tax(db, tax_id, company_id)
    update_data = data.model_dump(exclude_unset=True)
    for field in (
        "name",
        "type_tax_use",
        "amount_type",
        "amount",
        "sequence",
        "active",
    ):
        if field in update_data and update_data[field] is None:
            update_data.pop(field)  # required columns: explicit null keeps the value

    # Compare the merged values (payload over the stored row), so renaming a
    # tax or moving it between sales and purchase both hit the duplicate check
    # and the rate bound.
    merged_name = update_data.get("name", tax.name)
    merged_use = update_data.get("type_tax_use", tax.type_tax_use)
    if "name" in update_data or "type_tax_use" in update_data:
        _check_tax_name(db, merged_name, merged_use, company_id, exclude_id=tax.id)
    if "amount" in update_data or "amount_type" in update_data:
        try:
            check_tax_amount(
                update_data.get("amount_type", tax.amount_type),
                Decimal(str(update_data.get("amount", tax.amount))),
            )
        except FieldValueError as exc:
            raise field_error(exc.field, str(exc)) from exc

    if update_data.get("tax_group_id"):
        get_tax_group(db, update_data["tax_group_id"], company_id=company_id)
    for field in ("account_id", "refund_account_id"):
        if update_data.get(field):
            _require_account(db, update_data[field], company_id, "Tax")
    for field, value in update_data.items():
        setattr(tax, field, value)
    safe_commit(db)
    db.refresh(tax)
    return tax


def delete_tax(db: Session, tax_id: UUID, *, company_id: UUID) -> None:
    tax = _require_tax(db, tax_id, company_id)
    count = len(tax.invoice_lines)
    if count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Tax '{tax.name}' is used on {count} invoice or bill line(s) and "
                "can't be deleted. Archive it instead."
            ),
        )
    db.delete(tax)
    safe_commit(db)


# ── Invoices (Customer Invoices) ──────────────────────────────────────────────

# Click-a-heading sort keys for the invoice / bill / credit-note lists. Text
# columns sort case-insensitively (SR-BUG-27).
INVOICE_SORT_COLUMNS = {
    "number": func.lower(Invoice.number),
    "ref": func.lower(Invoice.ref),
    "partner": func.lower(Partner.name),
    "date": Invoice.date,
    "due_date": Invoice.due_date,
    "amount_total": Invoice.amount_total,
    "amount_residual": Invoice.amount_residual,
    "status": Invoice.status,
    "invoice_type": Invoice.invoice_type,
}

_DOC_DATE_LABELS = {
    InvoiceType.out_invoice: "Invoice date",
    InvoiceType.in_invoice: "Bill date",
    InvoiceType.out_refund: "Credit note date",
    InvoiceType.in_refund: "Credit note date",
}


def _require_partner(
    db: Session, partner_id: UUID, company_id: UUID, *, field: str = "partner_id"
) -> Partner:
    """The partner must be this company's, and not archived (CB-27)."""
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if partner is None:
        raise field_error(field, "The selected partner doesn't exist.")
    if not partner.is_active:
        raise field_error(
            field,
            f"Partner '{partner.name}' is archived and can't be used on a new "
            "document.",
        )
    return partner


def _check_due_date(doc: Invoice) -> None:
    """CB-01 on the merged values — a PATCH may move only one of the two dates."""
    try:
        check_document_dates(
            doc.date, doc.due_date, _DOC_DATE_LABELS.get(doc.invoice_type, "Date")
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc


def _apply_document_update(
    db: Session, doc: Invoice, data: InvoiceUpdate, *, company_id: UUID, what: str
) -> Invoice:
    """Shared PATCH for a draft invoice, bill or credit note.

    Posted, paid and reversed documents are read-only (CB-27): their journal
    entry is already in the ledger, and the way to change one is a credit
    note.
    """
    if doc.status != InvoiceStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only draft {what}s can be updated. This one is {doc.status.value}.",
        )

    lines_update = data.lines
    update_data = data.model_dump(exclude_unset=True)
    update_data.pop("lines", None)
    # Required columns: an explicit null leaves the stored value alone rather
    # than reaching the database as a NOT NULL violation.
    for field in ("partner_id", "journal_id", "date", "currency"):
        if field in update_data and update_data[field] is None:
            update_data.pop(field)

    if "journal_id" in update_data:
        _require_journal(db, update_data["journal_id"], company_id)
    if "partner_id" in update_data and update_data["partner_id"] != doc.partner_id:
        _require_partner(db, update_data["partner_id"], company_id)
    for field, value in update_data.items():
        setattr(doc, field, value)
    _check_due_date(doc)

    if lines_update is not None:
        before = audit.snapshot_lines(doc)
        total_before = doc.amount_total
        for line in list(doc.lines):
            db.delete(line)
        db.flush()
        untaxed, tax, total = _build_invoice_lines(db, doc, lines_update, company_id)
        doc.amount_untaxed = untaxed
        doc.amount_tax = tax
        doc.amount_total = total
        doc.amount_residual = total
        db.flush()
        db.expire(doc, ["lines"])
        audit.log_lines_updated(db, doc, before, total_before)

    safe_commit(db)
    db.refresh(doc)
    return doc


def _delete_draft_document(db: Session, doc: Invoice, *, what: str) -> None:
    if doc.status != InvoiceStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Only draft {what}s can be deleted. This one is {doc.status.value}; "
                "reverse it with a credit note instead."
            ),
        )
    audit.log_deleted(db, doc)
    db.delete(doc)
    safe_commit(db)


# ── Reset to Draft / Cancel (Odoo 17's button_draft / button_cancel) ──────────
#
# account.move in Odoo 17 (addons/account/models/account_move.py) is both the
# draft content and the posted ledger entry in one row, so button_draft just
# flips `state` back after calling `remove_move_reconcile()` (unlink every
# matched_debit_ids/matched_credit_ids on its lines) and button_cancel is a
# shortcut that resets to draft first, then flips to `cancel`, if already
# posted. Here, Invoice (draft content) and AccountMove (the posted ledger
# entry) are two tables, so "reset to draft" means retiring the move outright
# -- after the same unreconcile step -- so a later re-post builds a fresh one.
# The number is kept either way, same as Odoo's `name` is left untouched.

#: A study_radar-style module registers a guard here (raising on violation) to
#: block Reset to Draft / Cancel when its own data depends on this document's
#: posted state -- e.g. a customer advance applied to an invoice. accounting
#: must never import study_radar (CLAUDE.md), so this is the one door the
#: other direction goes through, the same shape as outstanding.py's
#: candidate-filter/assign-validator hooks.
_predraft_guards: list[Callable[[Session, Invoice, UUID], None]] = []


def register_predraft_guard(fn: Callable[[Session, Invoice, UUID], None]) -> None:
    _predraft_guards.append(fn)


def _unreconcile_and_delete_move(
    db: Session,
    move: AccountMove,
    *,
    company_id: UUID,
    reason: str = "Reset to draft / cancelled.",
) -> None:
    """Unreconciles *every* one of ``move``'s own lines from anything they were
    matched to -- both GL-to-GL (``AccPartialReconcile``) and bank-statement
    matches (``BankStatementLineMove``) -- then deletes it.

    Must walk all of ``move.lines``, not just the first reconcilable one: a
    move can carry more than one reconcilable line, and ``account_move_lines``
    is an ``ON DELETE CASCADE`` child of ``account_moves`` -- any line left
    unmatched here would otherwise have its ``AccPartialReconcile``/
    ``BankStatementLineMove`` rows silently cascade-deleted out from under it
    the moment the move itself is deleted below, with no error and no audit
    trail (2026-10 cross-module delete audit). Reuses the same cleanup a user
    unmatching by hand would trigger -- ``reconciliation.unreconcile`` and this
    module's own ``undo_reconciliation`` -- rather than re-deriving it, so a
    locked/reconciled bank statement still blocks this with the normal 409
    instead of being silently bypassed. ``reconciliation.unreconcile`` also
    has the final say on recomputing any settled invoice's own
    ``amount_residual``/status, so undoing a payment reopens the invoice it
    paid the same way undoing any other reconciliation does.

    Shared by ``_undo_posting`` (invoices/bills/credit notes going back to
    draft or being cancelled) and ``cancel_payment`` (a payment's only undo
    path, since it has no draft phase of its own) -- one place deletes a
    posted move, so neither can drift from the other's safety checks.
    """
    line_ids = [line.id for line in move.lines]

    if line_ids:
        has_partial = (
            db.query(AccPartialReconcile.id)
            .filter(
                AccPartialReconcile.company_id == company_id,
                or_(
                    AccPartialReconcile.debit_line_id.in_(line_ids),
                    AccPartialReconcile.credit_line_id.in_(line_ids),
                ),
            )
            .first()
            is not None
        )
        if has_partial:
            reconciliation.unreconcile(
                db,
                company_id=company_id,
                line_ids=line_ids,
                user_id=None,
                reason=reason,
            )

        statement_line_ids = {
            row[0]
            for row in db.query(BankStatementLineMove.statement_line_id)
            .filter(BankStatementLineMove.move_line_id.in_(line_ids))
            .distinct()
            .all()
        }
        for statement_line_id in statement_line_ids:
            undo_reconciliation(db, statement_line_id, company_id=company_id)

    db.refresh(move)
    db.delete(move)


def _undo_posting(db: Session, doc: Invoice, *, company_id: UUID) -> None:
    """A no-op for a document that was never posted (nothing to undo);
    otherwise unreconciles and deletes its move -- see
    ``_unreconcile_and_delete_move``."""
    if doc.move_id is None:
        return

    move = db.query(AccountMove).filter(AccountMove.id == doc.move_id).first()
    if move is None:
        doc.move_id = None
        doc.amount_residual = _ZERO
        return

    _unreconcile_and_delete_move(db, move, company_id=company_id)
    doc.move_id = None
    doc.amount_residual = _ZERO


_RESETTABLE = (
    InvoiceStatus.posted,
    InvoiceStatus.paid,
    InvoiceStatus.reversed,
    InvoiceStatus.cancelled,
)


def _reset_document_to_draft(
    db: Session, doc: Invoice, data: ResetOrCancelInput, *, company_id: UUID, what: str
) -> Invoice:
    if doc.status not in _RESETTABLE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This {what} is already draft.",
        )
    for guard in _predraft_guards:
        guard(db, doc, company_id)

    was = doc.status
    _undo_posting(db, doc, company_id=company_id)
    doc.status = InvoiceStatus.draft
    audit.log_reset_to_draft(db, doc, reason=data.reason, was=was)
    safe_commit(db)
    db.refresh(doc)
    return doc


def _cancel_document(
    db: Session, doc: Invoice, data: ResetOrCancelInput, *, company_id: UUID, what: str
) -> Invoice:
    if doc.status == InvoiceStatus.cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This {what} is already cancelled.",
        )
    for guard in _predraft_guards:
        guard(db, doc, company_id)

    if doc.status != InvoiceStatus.draft:
        _undo_posting(db, doc, company_id=company_id)
    doc.status = InvoiceStatus.cancelled
    doc.amount_residual = _ZERO
    audit.log_cancelled(db, doc, reason=data.reason)
    safe_commit(db)
    db.refresh(doc)
    return doc


def _document_rows(
    query, *, q: str | None = None, sort: str | None = None
) -> list[Invoice]:
    """Search, sort and partner-name a document query (CB-15 / list sorting)."""
    query = query.outerjoin(Partner, Partner.id == Invoice.partner_id).add_columns(
        Partner.name
    )
    cond = ilike_any(q, Invoice.number, Invoice.ref, Partner.name)
    if cond is not None:
        query = query.filter(cond)
    query = apply_sort(
        query,
        sort,
        INVOICE_SORT_COLUMNS,
        default=Invoice.date.desc(),
        tiebreak=Invoice.id,
    )
    docs: list[Invoice] = []
    for doc, partner_name in query.all():
        doc.partner_name = partner_name
        docs.append(doc)
    return docs


def create_invoice(db: Session, data: InvoiceCreate, *, company_id: UUID) -> Invoice:
    """Create a draft customer invoice with its lines."""
    _require_journal(db, data.journal_id, company_id)
    _require_partner(db, data.partner_id, company_id)

    # Auto-generate a sequential reference when none is supplied; an explicit
    # (non-blank) ref from the caller always takes precedence.
    ref = (data.ref or "").strip() or _next_invoice_ref(db, company_id, data.date.year)

    invoice = Invoice(
        company_id=company_id,
        partner_id=data.partner_id,
        journal_id=data.journal_id,
        date=data.date,
        due_date=data.due_date,
        invoice_type=InvoiceType.out_invoice,
        currency=data.currency,
        ref=ref,
        po_number=data.po_number,
        study_number=data.study_number,
        note=data.note,
        status=InvoiceStatus.draft,
        number="/",
    )
    db.add(invoice)
    db.flush()

    untaxed, tax, total = _build_invoice_lines(db, invoice, data.lines, company_id)
    invoice.amount_untaxed = untaxed
    invoice.amount_tax = tax
    invoice.amount_total = total
    invoice.amount_residual = total
    audit.log_created(db, invoice, line_count=len(data.lines))

    safe_commit(db)
    db.refresh(invoice)
    return invoice


def get_invoice(db: Session, invoice_id: UUID, *, company_id: UUID) -> Invoice:
    invoice = (
        db.query(Invoice)
        .options(joinedload(Invoice.lines))
        .filter(Invoice.id == invoice_id, Invoice.company_id == company_id)
        .first()
    )
    if not invoice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found"
        )
    return invoice


def delete_invoice(db: Session, invoice_id: UUID, *, company_id: UUID) -> None:
    invoice = get_invoice(db, invoice_id, company_id=company_id)
    _delete_draft_document(db, invoice, what="invoice")


def reset_invoice_to_draft(
    db: Session, invoice_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    invoice = get_invoice(db, invoice_id, company_id=company_id)
    return _reset_document_to_draft(
        db, invoice, data, company_id=company_id, what="invoice"
    )


def cancel_invoice(
    db: Session, invoice_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    invoice = get_invoice(db, invoice_id, company_id=company_id)
    return _cancel_document(db, invoice, data, company_id=company_id, what="invoice")


def update_invoice(
    db: Session, invoice_id: UUID, data: InvoiceUpdate, *, company_id: UUID
) -> Invoice:
    invoice = get_invoice(db, invoice_id, company_id=company_id)
    return _apply_document_update(
        db, invoice, data, company_id=company_id, what="invoice"
    )


def list_invoices(
    db: Session,
    *,
    company_id: UUID,
    status_filter: InvoiceStatus | None = None,
    partner_id: UUID | None = None,
    invoice_type: InvoiceType | None = None,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[Invoice]:
    query = db.query(Invoice).filter(Invoice.company_id == company_id)
    if status_filter:
        query = query.filter(Invoice.status == status_filter)
    if partner_id:
        query = query.filter(Invoice.partner_id == partner_id)
    if invoice_type:
        query = query.filter(Invoice.invoice_type == invoice_type)
    if date_from:
        query = query.filter(Invoice.date >= date_from)
    if date_to:
        query = query.filter(Invoice.date <= date_to)
    return _document_rows(query, q=q, sort=sort)


def _invoice_cost_of_sales(db: Session, invoice: Invoice) -> tuple[list, list]:
    """The cost half of a customer invoice (NAP-141).

    Dr Stock Expense / Cr Stock Output for whatever the invoice's lines settle:
    the delivery parked the cost in Stock Output, and this is where it finally
    reaches the P&L, alongside the revenue that earned it.

    Returns ``(debits, credits)`` — a self-balancing pair, empty when no line
    settles anything, which is what leaves unlinked invoices untouched.
    """
    from api.v1.inventory.settlement import settlement_postings

    debits: list[dict] = []
    credits: list[dict] = []

    for line in invoice.lines:
        split = settlement_postings(db, line, vendor=False)
        if not split["clearing"]:
            continue

        for account_id, amount in split["clearing"].items():
            credits.append(
                {
                    "account_id": account_id,
                    "amount": amount,
                    "name": f"Stock delivered — {line.description}",
                }
            )

        expense_account = _cost_of_sales_account(line)
        debits.append(
            {
                "account_id": expense_account,
                "amount": split["settled_value"],
                "name": f"Cost of goods sold — {line.description}",
            }
        )

    return debits, credits


def _credit_note_cost_reversal(db: Session, cn: Invoice) -> tuple[list, list]:
    """The cost half of a customer credit note: Dr Stock Output / Cr Stock
    Expense for whatever its lines settle — the customer return parked the cost
    back in Stock Output, and this takes it off the cost of sale.

    Returns ``(debits, credits)``, empty when no line settles a return.
    """
    from api.v1.inventory.settlement import settlement_postings

    debits: list[dict] = []
    credits: list[dict] = []
    for line in cn.lines:
        split = settlement_postings(db, line, vendor=False)
        if not split["clearing"]:
            continue
        for account_id, amount in split["clearing"].items():
            debits.append(
                {
                    "account_id": account_id,
                    "amount": amount,
                    "name": f"Stock returned — {line.description}",
                }
            )
        credits.append(
            {
                "account_id": _cost_of_sales_account(line),
                "amount": split["settled_value"],
                "name": f"Cost of goods sold reversed — {line.description}",
            }
        )
    return debits, credits


def _vendor_credit_note_postings(db: Session, cn: Invoice) -> list[tuple]:
    """Signed (account_id, amount, name) triples for a vendor credit note's
    credit side — the mirror of ``_bill_line_postings``.

    Positive is a credit, negative a debit. A line linked to a vendor return
    credits Stock Input at what the return posted, with the difference between
    the refund and that value on the price-difference account; anything not
    settled posts to the line's own account as before, which leaves unlinked
    credit notes unchanged.
    """
    from api.v1.inventory.settlement import settlement_postings

    signed: list[tuple] = []
    for line in cn.lines:
        bd = _line_tax_breakdown(line, is_refund=True)
        split = settlement_postings(db, line, vendor=True)

        for account_id, amount in split["clearing"].items():
            signed.append((account_id, amount, f"Stock returned — {line.description}"))

        if split["variance"]:
            signed.append(
                (
                    _price_difference_account(db, cn.company_id, split),
                    split["variance"],
                    f"Price difference — {line.description}",
                )
            )

        remainder = bd["base_amount"] - split["settled_value"] - split["variance"]
        if remainder or not split["clearing"]:
            signed.append((line.account_id, remainder, line.description))

        for tax_line in bd["tax_lines"]:
            signed.append(
                (tax_line["account_id"], tax_line["amount"], tax_line["name"])
            )

    return signed


def _cost_of_sales_account(line) -> UUID:
    """The expense account the settled products' category points at."""
    for settlement in line.settlements:
        category = settlement.stock_move.product.template.category
        if category is not None and category.stock_expense_account_id:
            return category.stock_expense_account_id
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            "This invoice settles delivered stock, but the product category "
            "has no Stock Expense account set, so the cost of sale has nowhere "
            "to go."
        ),
    )


def post_invoice(db: Session, invoice_id: UUID, *, company_id: UUID) -> Invoice:
    """Post a customer invoice: DR AR / CR Revenue (per line).

    A line linked to a delivery also moves that delivery's cost from Stock
    Output to cost of goods sold, so the cost lands in the same period as the
    revenue (NAP-141).
    """
    invoice = get_invoice(db, invoice_id, company_id=company_id)

    if invoice.invoice_type != InvoiceType.out_invoice:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This endpoint only posts customer invoices; use /bills/{id}/post for vendor bills",
        )
    if invoice.status != InvoiceStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice is already '{invoice.status}' — only draft invoices can be posted",
        )
    if not invoice.lines:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot post an invoice without at least one line",
        )

    journal = _require_journal(db, invoice.journal_id, company_id)
    if not journal.default_debit_account_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The sales journal must have a default debit account "
                "(Accounts Receivable) configured before invoices can be posted"
            ),
        )

    amount_total = invoice.amount_total
    if invoice.number and invoice.number != "/":
        # Re-posting after Reset to Draft keeps the number it already had --
        # Odoo's own button_draft never touches `name` either.
        number = invoice.number
    else:
        draw = sequences_services.next_by_code(
            db, company_id, "invoice", draw_date=invoice.date
        )
        if draw is None:
            raise HTTPException(
                status_code=422,
                detail="No sequence configured for invoices. Please configure invoice numbering in settings.",
            )
        number = draw.formatted

    # DR Accounts Receivable = full amount including tax
    debit_lines = [
        {
            "account_id": journal.default_debit_account_id,
            "amount": amount_total,
            "name": f"Receivable — {number}",
            "date_maturity": invoice.due_date,
        }
    ]
    # CR Revenue (net base) per line + CR Tax for each tax with a dedicated account.
    # Taxes without a configured account are folded into the line's base credit.
    credit_lines = []
    for line in invoice.lines:
        bd = _line_tax_breakdown(line, is_refund=False)
        credit_lines.append(
            {
                "account_id": line.account_id,
                "amount": bd["base_amount"],
                "name": line.description,
            }
        )
        credit_lines.extend(bd["tax_lines"])

    # The cost side (NAP-141). A line linked to a delivery moves what that
    # delivery parked in Stock Output on to cost of goods sold — which is the
    # whole point of routing deliveries through Output rather than straight to
    # COGS: the cost is recognised in the period the revenue is, not whenever
    # the van happened to leave.
    #
    # It's a self-balancing pair added to the same entry, so the invoice stays
    # balanced whether or not any line is linked.
    cost_debits, cost_credits = _invoice_cost_of_sales(db, invoice)
    debit_lines.extend(cost_debits)
    credit_lines.extend(cost_credits)

    move = _build_move(
        db,
        company_id=company_id,
        journal_id=invoice.journal_id,
        partner_id=invoice.partner_id,
        entry_date=invoice.date,
        move_type=MoveType.out_invoice,
        name=number,
        ref=invoice.ref,
        debit_lines=debit_lines,
        credit_lines=credit_lines,
    )

    invoice.status = InvoiceStatus.posted
    invoice.number = number
    invoice.move_id = move.id
    invoice.amount_residual = amount_total

    safe_commit(db)
    db.refresh(invoice)

    return invoice


# ── Vendor Bills ──────────────────────────────────────────────────────────────


def create_bill(db: Session, data: BillCreate, *, company_id: UUID) -> Invoice:
    """Create a draft vendor bill with its lines."""
    _require_journal(db, data.journal_id, company_id)
    _require_partner(db, data.partner_id, company_id)

    bill = Invoice(
        company_id=company_id,
        partner_id=data.partner_id,
        journal_id=data.journal_id,
        date=data.date,
        due_date=data.due_date,
        invoice_type=InvoiceType.in_invoice,
        currency=data.currency,
        ref=data.ref,
        po_number=data.po_number,
        study_number=data.study_number,
        note=data.note,
        status=InvoiceStatus.draft,
        number="/",
        purchase_order_id=data.purchase_order_id,
    )
    db.add(bill)
    # safe_flush, not a bare flush: a second bill against a PO that already
    # has a live one violates uq_invoices_one_live_per_po right here, and a
    # bare flush would let that IntegrityError escape as a raw 500 instead of
    # the 409 the constraint already has a message registered for.
    safe_flush(db)

    untaxed, tax, total = _build_invoice_lines(db, bill, data.lines, company_id)
    bill.amount_untaxed = untaxed
    bill.amount_tax = tax
    bill.amount_total = total
    bill.amount_residual = total
    audit.log_created(db, bill, line_count=len(data.lines))

    safe_commit(db)
    db.refresh(bill)
    return bill


def get_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> Invoice:
    bill = (
        db.query(Invoice)
        .options(joinedload(Invoice.lines))
        .filter(
            Invoice.id == bill_id,
            Invoice.company_id == company_id,
            Invoice.invoice_type == InvoiceType.in_invoice,
        )
        .first()
    )
    if not bill:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Vendor bill not found"
        )
    return bill


def delete_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> None:
    bill = get_bill(db, bill_id, company_id=company_id)
    _delete_draft_document(db, bill, what="bill")


def reset_bill_to_draft(
    db: Session, bill_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    bill = get_bill(db, bill_id, company_id=company_id)
    return _reset_document_to_draft(db, bill, data, company_id=company_id, what="bill")


def cancel_bill(
    db: Session, bill_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    bill = get_bill(db, bill_id, company_id=company_id)
    return _cancel_document(db, bill, data, company_id=company_id, what="bill")


def update_bill(
    db: Session, bill_id: UUID, data: InvoiceUpdate, *, company_id: UUID
) -> Invoice:
    bill = get_bill(db, bill_id, company_id=company_id)
    return _apply_document_update(db, bill, data, company_id=company_id, what="bill")


def list_bills(
    db: Session,
    *,
    company_id: UUID,
    status_filter: InvoiceStatus | None = None,
    partner_id: UUID | None = None,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[Invoice]:
    return list_invoices(
        db,
        company_id=company_id,
        status_filter=status_filter,
        partner_id=partner_id,
        invoice_type=InvoiceType.in_invoice,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )


def _price_difference_account(db: Session, company_id: UUID, split: dict) -> UUID:
    """Where a bill's price variance lands (NAP-141).

    The category's own account if it has one, otherwise the seeded Purchase
    Price Difference. Falling back rather than refusing is deliberate: a
    variance is ordinary, and blocking a bill because nobody picked an account
    for something most tenants never think about would be the wrong trade. It
    only raises if the fallback is missing too, which means the chart was never
    seeded.
    """
    if split.get("variance_account_id"):
        return split["variance_account_id"]

    account = (
        db.query(Account)
        .filter(Account.company_id == company_id, Account.code == "5050")
        .first()
    )
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This bill's price differs from the cost the receipt "
                "capitalised, but there is no Purchase Price Difference "
                "account to post the difference to. Set one on the product "
                "category, or restart the application to seed account 5050."
            ),
        )
    return account.id


def _bill_line_postings(db: Session, bill: Invoice) -> list[tuple]:
    """Signed (account_id, amount, name) triples for a bill's debit side.

    Positive is a debit, negative a credit. Splitting by sign is left to the
    caller — see the comment in ``post_bill`` for why a signed accumulator is
    needed at all.
    """
    from api.v1.inventory.settlement import settlement_postings

    signed: list[tuple] = []
    for line in bill.lines:
        bd = _line_tax_breakdown(line, is_refund=False)
        split = settlement_postings(db, line, vendor=True)

        for account_id, amount in split["clearing"].items():
            signed.append((account_id, amount, f"Stock settled — {line.description}"))

        if split["variance"]:
            signed.append(
                (
                    _price_difference_account(db, bill.company_id, split),
                    split["variance"],
                    f"Price difference — {line.description}",
                )
            )

        # Whatever the settlement didn't account for posts to the line's own
        # account exactly as it does today. A line with no settlement at all
        # lands here in full, which is what keeps unlinked bills unchanged.
        remainder = bd["base_amount"] - split["settled_value"] - split["variance"]
        if remainder or not split["clearing"]:
            signed.append((line.account_id, remainder, line.description))

        for tax_line in bd["tax_lines"]:
            signed.append(
                (tax_line["account_id"], tax_line["amount"], tax_line["name"])
            )

    return signed


def post_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> Invoice:
    """Post a vendor bill: DR Expense (per line) / CR Accounts Payable.

    A line linked to a receipt clears Stock Input instead of an expense
    account, with any price variance going to its own account (NAP-141).
    """
    bill = get_bill(db, bill_id, company_id=company_id)

    if bill.status != InvoiceStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Bill is already '{bill.status}' — only draft bills can be posted",
        )
    if not bill.lines:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot post a bill without at least one line",
        )

    journal = _require_journal(db, bill.journal_id, company_id)
    if not journal.default_credit_account_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The purchase journal must have a default credit account "
                "(Accounts Payable) configured before bills can be posted"
            ),
        )

    amount_total = bill.amount_total
    if bill.number and bill.number != "/":
        number = bill.number
    else:
        draw = sequences_services.next_by_code(
            db, company_id, "bill", draw_date=bill.date
        )
        if draw is None:
            raise HTTPException(
                status_code=422,
                detail="No sequence configured for bills. Please configure bill numbering in settings.",
            )
        number = draw.formatted

    # DR Expense (net base) per line + DR Tax for each tax with a dedicated account.
    #
    # A line that settles a receipt is the exception (NAP-141): the goods were
    # already capitalised when they arrived, so the debit clears Stock Input
    # instead of hitting an expense account a second time. Anything the bill
    # charges above or below what was capitalised is a price difference, not a
    # correction to the stock's value.
    #
    # Amounts are accumulated signed and split by sign at the end, because a
    # bill cheaper than the cost booked at receipt produces a negative variance
    # — which is a credit, not a negative debit the check constraint would
    # reject.
    signed = _bill_line_postings(db, bill)

    debit_lines = [
        {"account_id": account_id, "amount": amount, "name": name}
        for account_id, amount, name in signed
        if amount > 0
    ]
    credit_lines = [
        {
            "account_id": journal.default_credit_account_id,
            "amount": amount_total,
            "name": f"Payable — {number}",
            "date_maturity": bill.due_date,
        }
    ] + [
        {"account_id": account_id, "amount": -amount, "name": name}
        for account_id, amount, name in signed
        if amount < 0
    ]

    move = _build_move(
        db,
        company_id=company_id,
        journal_id=bill.journal_id,
        partner_id=bill.partner_id,
        entry_date=bill.date,
        move_type=MoveType.in_invoice,
        name=number,
        ref=bill.ref,
        debit_lines=debit_lines,
        credit_lines=credit_lines,
    )

    bill.status = InvoiceStatus.posted
    bill.number = number
    bill.move_id = move.id
    bill.amount_residual = amount_total

    safe_commit(db)
    db.refresh(bill)
    return bill


# ── Credit Notes ──────────────────────────────────────────────────────────────


def create_credit_note(
    db: Session, data: CreditNoteCreate, *, company_id: UUID
) -> Invoice:
    """Create a draft credit note (customer out_refund or vendor in_refund)."""
    _require_journal(db, data.journal_id, company_id)
    _require_partner(db, data.partner_id, company_id)

    # The source must be this company's, of the matching kind, and still open
    # to reversal: a draft has nothing posted to reverse, and a reversed one
    # has been cancelled already (CB-27).
    if data.source_invoice_id:
        src = (
            db.query(Invoice)
            .filter(
                Invoice.id == data.source_invoice_id,
                Invoice.company_id == company_id,
            )
            .first()
        )
        if not src:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Source document not found.",
            )
        _check_reversible(src, expected_type=_SOURCE_TYPE[data.invoice_type])

    credit_note = Invoice(
        company_id=company_id,
        partner_id=data.partner_id,
        journal_id=data.journal_id,
        date=data.date,
        due_date=data.due_date,
        invoice_type=data.invoice_type,
        source_invoice_id=data.source_invoice_id,
        currency=data.currency,
        ref=data.ref,
        po_number=data.po_number,
        study_number=data.study_number,
        note=data.note,
        status=InvoiceStatus.draft,
        number="/",
    )
    db.add(credit_note)
    db.flush()

    untaxed, tax, total = _build_invoice_lines(db, credit_note, data.lines, company_id)
    credit_note.amount_untaxed = untaxed
    credit_note.amount_tax = tax
    credit_note.amount_total = total
    credit_note.amount_residual = total
    audit.log_created(db, credit_note, line_count=len(data.lines))

    safe_commit(db)
    db.refresh(credit_note)
    return credit_note


def get_credit_note(db: Session, credit_note_id: UUID, *, company_id: UUID) -> Invoice:
    cn = (
        db.query(Invoice)
        .options(joinedload(Invoice.lines))
        .filter(
            Invoice.id == credit_note_id,
            Invoice.company_id == company_id,
            Invoice.invoice_type.in_([InvoiceType.out_refund, InvoiceType.in_refund]),
        )
        .first()
    )
    if not cn:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Credit note not found"
        )
    return cn


def delete_credit_note(db: Session, credit_note_id: UUID, *, company_id: UUID) -> None:
    cn = get_credit_note(db, credit_note_id, company_id=company_id)
    _delete_draft_document(db, cn, what="credit note")


def reset_credit_note_to_draft(
    db: Session, credit_note_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    cn = get_credit_note(db, credit_note_id, company_id=company_id)
    return _reset_document_to_draft(
        db, cn, data, company_id=company_id, what="credit note"
    )


def cancel_credit_note(
    db: Session, credit_note_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Invoice:
    cn = get_credit_note(db, credit_note_id, company_id=company_id)
    return _cancel_document(db, cn, data, company_id=company_id, what="credit note")


def update_credit_note(
    db: Session, credit_note_id: UUID, data: InvoiceUpdate, *, company_id: UUID
) -> Invoice:
    cn = get_credit_note(db, credit_note_id, company_id=company_id)
    return _apply_document_update(
        db, cn, data, company_id=company_id, what="credit note"
    )


def list_credit_notes(
    db: Session,
    *,
    company_id: UUID,
    status_filter: InvoiceStatus | None = None,
    partner_id: UUID | None = None,
    invoice_type: InvoiceType | None = None,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[Invoice]:
    query = db.query(Invoice).filter(
        Invoice.company_id == company_id,
        Invoice.invoice_type.in_([InvoiceType.out_refund, InvoiceType.in_refund]),
    )
    if invoice_type:
        query = query.filter(Invoice.invoice_type == invoice_type)
    if status_filter:
        query = query.filter(Invoice.status == status_filter)
    if partner_id:
        query = query.filter(Invoice.partner_id == partner_id)
    if date_from:
        query = query.filter(Invoice.date >= date_from)
    if date_to:
        query = query.filter(Invoice.date <= date_to)
    return _document_rows(query, q=q, sort=sort)


def post_credit_note(db: Session, credit_note_id: UUID, *, company_id: UUID) -> Invoice:
    """Post a credit note — generates a reverse journal entry.

    Customer Credit Note (out_refund):  DR Revenue (per line) / CR AR
    Vendor Credit Note   (in_refund):   DR AP                / CR Expense (per line)

    A line linked to a return settles it, the mirror of a bill or invoice
    settling a receipt or delivery: a vendor credit note credits Stock Input
    for goods sent back (any price difference to its own account), and a
    customer credit note adds Dr Stock Output / Cr Stock Expense, undoing the
    cost of sale the original invoice recognised.

    If source_invoice_id is set, reduces that invoice's outstanding balance.
    """
    cn = get_credit_note(db, credit_note_id, company_id=company_id)

    if cn.status != InvoiceStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Credit note is already '{cn.status}' — only draft credit notes can be posted",
        )
    if not cn.lines:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot post a credit note without at least one line",
        )

    journal = _require_journal(db, cn.journal_id, company_id)
    amount_total = cn.amount_total
    if cn.number and cn.number != "/":
        number = cn.number
    else:
        code = "rinv" if cn.invoice_type == InvoiceType.out_refund else "rbill"
        draw = sequences_services.next_by_code(db, company_id, code, draw_date=cn.date)
        if draw is None:
            raise HTTPException(
                status_code=422,
                detail="No sequence configured for credit notes. Please configure credit note numbering in settings.",
            )
        number = draw.formatted

    if cn.invoice_type == InvoiceType.out_refund:
        # Reverse of customer invoice: DR Revenue per line (net) + DR Tax / CR AR
        if not journal.default_debit_account_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Sales journal must have a default debit account (Accounts Receivable) configured",
            )
        debit_lines = []
        for line in cn.lines:
            bd = _line_tax_breakdown(line, is_refund=True)
            debit_lines.append(
                {
                    "account_id": line.account_id,
                    "amount": bd["base_amount"],
                    "name": line.description,
                }
            )
            debit_lines.extend(bd["tax_lines"])
        credit_lines = [
            {
                "account_id": journal.default_debit_account_id,
                "amount": amount_total,
                "name": f"AR Reversal — {number}",
            }
        ]
        # The cost half: what a customer return parked in Stock Output goes
        # back against the cost of sale (NAP-141, reversed).
        cost_debits, cost_credits = _credit_note_cost_reversal(db, cn)
        debit_lines.extend(cost_debits)
        credit_lines.extend(cost_credits)
        move_type = MoveType.out_refund
    else:  # in_refund — reverse of vendor bill: DR AP / CR Expense per line (net) + CR Tax
        if not journal.default_credit_account_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Purchase journal must have a default credit account (Accounts Payable) configured",
            )
        debit_lines = [
            {
                "account_id": journal.default_credit_account_id,
                "amount": amount_total,
                "name": f"AP Reversal — {number}",
            }
        ]
        # Signed, like a bill: a credit note refunding more than the returned
        # goods were carried at credits the price-difference account, less
        # debits it.
        credit_lines = []
        for account_id, amount, name in _vendor_credit_note_postings(db, cn):
            if amount > 0:
                credit_lines.append(
                    {"account_id": account_id, "amount": amount, "name": name}
                )
            elif amount < 0:
                debit_lines.append(
                    {"account_id": account_id, "amount": -amount, "name": name}
                )
        move_type = MoveType.in_refund

    move = _build_move(
        db,
        company_id=company_id,
        journal_id=cn.journal_id,
        partner_id=cn.partner_id,
        entry_date=cn.date,
        move_type=move_type,
        name=number,
        ref=cn.ref,
        debit_lines=debit_lines,
        credit_lines=credit_lines,
    )

    cn.status = InvoiceStatus.posted
    cn.number = number
    cn.move_id = move.id
    cn.amount_residual = (
        amount_total  # starts fully open; reduced below if offset applied
    )

    if cn.source_invoice_id:
        source = (
            db.query(Invoice)
            .filter(
                Invoice.id == cn.source_invoice_id, Invoice.company_id == company_id
            )
            .first()
        )
        if source:
            # A reversal that covers the source's full value flags it as
            # reversed — independent of payment state — so an invoice/bill that
            # was paid and then reversed reads as "reversed", not "paid".
            is_full_reversal = amount_total >= source.amount_total

            if source.status == InvoiceStatus.posted:
                # Offset the CN against the source through the same engine a
                # payment uses (reconciliation.py): the pairing gets a
                # matching code, appears in Journal Items like any other
                # reconciliation, and — the part a direct residual edit could
                # never give for free — Reset to Draft on either document
                # correctly reopens the other by unreconciling this exact
                # pairing, rather than needing its own reversal-of-a-reversal
                # math.
                paired = _try_pair_credit_note_with_source(
                    db, cn=cn, source=source, company_id=company_id
                )
                if paired:
                    db.refresh(source)
                    db.refresh(cn)
                    if cn.status == InvoiceStatus.paid:
                        # A credit note's own status never reads "paid" -- it's
                        # posted-and-open or posted-and-fully-applied, and the
                        # residual already says which (same as before this
                        # went through the engine: only the SOURCE's status
                        # ever changed here, never the credit note's own).
                        cn.status = InvoiceStatus.posted
                    if is_full_reversal and source.status == InvoiceStatus.paid:
                        # The engine only ever marks a fully-matched invoice
                        # "paid"; a reversal covering the whole original total
                        # reads differently from one cleared by cash.
                        source.status = InvoiceStatus.reversed
                else:
                    # The AR/AP account isn't marked reconcilable (or either
                    # document's settlement line is missing) -- fall back to
                    # the direct residual edit so offsetting never depends on
                    # that configuration being correct.
                    offset = min(amount_total, source.amount_residual)
                    source.amount_residual = max(_ZERO, source.amount_residual - offset)
                    cn.amount_residual = max(_ZERO, amount_total - offset)
                    if is_full_reversal or source.amount_residual == _ZERO:
                        source.status = InvoiceStatus.reversed
            elif source.status == InvoiceStatus.paid and is_full_reversal:
                # Source was already settled by cash; nothing to reconcile
                # (its line has no residual left) -- a full reversal still
                # flips it to reversed. The CN stands as an open payable whose
                # full amount awaits a separate refund payment.
                source.status = InvoiceStatus.reversed
            audit.log_reversed_by(db, source, cn)

    safe_commit(db)
    db.refresh(cn)
    return cn


def _try_pair_credit_note_with_source(
    db: Session, *, cn: Invoice, source: Invoice, company_id: UUID
) -> bool:
    """Settles a credit note against its source document through the same
    reconciliation engine a payment uses, so the pairing gets a matching code
    and the Journal Items list shows it like any other reconciliation.

    Returns ``False`` (doing nothing) when the AR/AP account isn't marked
    reconcilable or either document's settlement line can't be found, so the
    caller can fall back to a direct residual computation -- offsetting a
    credit note must never depend on that configuration being correct.
    """
    if cn.move_id is None or source.move_id is None:
        return False
    # This session is autoflush=False (core/db.py): the CN's own lines, added
    # moments ago by _build_move, aren't visible to a query until flushed --
    # same gotcha _try_pair_payment_with_invoice already has to work around.
    safe_flush(db)
    source_line = (
        db.query(AccountMoveLine)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .filter(
            AccountMoveLine.move_id == source.move_id, Account.is_reconcilable.is_(True)
        )
        .first()
    )
    if source_line is None:
        return False
    cn_line = (
        db.query(AccountMoveLine)
        .filter(
            AccountMoveLine.move_id == cn.move_id,
            AccountMoveLine.account_id == source_line.account_id,
        )
        .first()
    )
    if cn_line is None:
        return False
    try:
        reconciliation.reconcile(
            db,
            company_id=company_id,
            line_ids=[source_line.id, cn_line.id],
            user_id=None,
            amount_limit=cn.amount_total,
        )
        return True
    except HTTPException:
        logger.warning(
            "Credit note %s could not be auto-reconciled against source %s",
            cn.number,
            source.number,
            exc_info=True,
        )
        return False


# The document type a credit note of each kind may reverse.
_SOURCE_TYPE = {
    InvoiceType.out_refund: InvoiceType.out_invoice,
    InvoiceType.in_refund: InvoiceType.in_invoice,
}


def _check_reversible(source: Invoice, *, expected_type: InvoiceType) -> None:
    label = "invoice" if expected_type == InvoiceType.out_invoice else "bill"
    if source.invoice_type != expected_type:
        raise field_error(
            "source_invoice_id",
            f"A {'customer' if label == 'invoice' else 'vendor'} credit note can "
            f"only reverse a {'customer invoice' if label == 'invoice' else 'vendor bill'}.",
        )
    if source.status == InvoiceStatus.draft:
        raise field_error(
            "source_invoice_id",
            f"Post the {label} before creating a credit note for it.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if source.status == InvoiceStatus.reversed:
        raise field_error(
            "source_invoice_id",
            f"{label.capitalize()} {source.number} has already been fully reversed.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if source.status == InvoiceStatus.cancelled:
        raise field_error(
            "source_invoice_id",
            f"{label.capitalize()} {source.number} has been cancelled and can't be reversed.",
            status_code=status.HTTP_409_CONFLICT,
        )


def reverse_invoice(
    db: Session,
    invoice_id: UUID,
    data: ReverseInvoiceInput,
    *,
    company_id: UUID,
) -> Invoice:
    """Create a draft credit note by reversing an existing invoice or bill.

    Copies all lines from the source document and sets the appropriate
    credit-note type (out_refund for invoices, in_refund for bills).
    """
    source = get_invoice(db, invoice_id, company_id=company_id)

    if source.invoice_type not in (InvoiceType.out_invoice, InvoiceType.in_invoice):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only customer invoices and vendor bills can be reversed",
        )
    _check_reversible(source, expected_type=source.invoice_type)

    cn_type = (
        InvoiceType.out_refund
        if source.invoice_type == InvoiceType.out_invoice
        else InvoiceType.in_refund
    )
    journal_id = data.journal_id or source.journal_id
    if data.journal_id:
        _require_journal(db, data.journal_id, company_id)

    credit_note = Invoice(
        company_id=company_id,
        partner_id=source.partner_id,
        journal_id=journal_id,
        date=data.date,
        due_date=data.date,
        invoice_type=cn_type,
        source_invoice_id=source.id,
        currency=source.currency,
        ref=data.ref or f"Reversal of {source.number}",
        note=source.note,
        status=InvoiceStatus.draft,
        number="/",
    )
    db.add(credit_note)
    db.flush()

    total_untaxed = _ZERO
    total_tax = _ZERO
    for line in source.lines:
        cn_line = InvoiceLine(
            company_id=company_id,
            invoice_id=credit_note.id,
            account_id=line.account_id,
            description=line.description,
            sequence=line.sequence,
            quantity=line.quantity,
            price_unit=line.price_unit,
            discount=line.discount,
            subtotal=line.subtotal,  # net (tax-exclusive) base
            price_tax=line.price_tax,
            price_total=line.price_total,
        )
        db.add(cn_line)
        db.flush()
        cn_line.taxes = list(line.taxes)  # copy tax associations for journal posting
        total_untaxed += line.subtotal
        total_tax += line.price_tax

    credit_note.amount_untaxed = total_untaxed
    credit_note.amount_tax = total_tax
    credit_note.amount_total = total_untaxed + total_tax
    credit_note.amount_residual = total_untaxed + total_tax
    audit.log_created(db, credit_note, line_count=len(source.lines), source=source)
    audit.log_reversal_created(db, source)

    safe_commit(db)
    db.refresh(credit_note)
    return credit_note


# ── Payments ──────────────────────────────────────────────────────────────────


def _try_pair_payment_with_invoice(
    db: Session,
    *,
    invoice: Invoice,
    move: AccountMove,
    settlement_account_id: UUID,
    amount: Decimal,
    company_id: UUID,
) -> None:
    """Give the payment's own settlement line a matching code against the
    invoice's line, the same way applying an Outstanding Credit would.

    Additive only: register_payment's draft-less, single-invoice, immediate-
    post behaviour is otherwise unchanged, and nothing here may cause a
    payment that used to succeed to start failing -- an account that hasn't
    been marked reconcilable, or a pairing the engine refuses for some other
    reason, just leaves the new bookkeeping unset rather than raising.
    """
    account = db.query(Account).filter(Account.id == settlement_account_id).first()
    if account is None or not account.is_reconcilable:
        return
    # This session is autoflush=False (core/db.py): the payment's own lines,
    # added just above by _build_move, are not yet visible to a query until
    # flushed.
    safe_flush(db)
    invoice_line = (
        db.query(AccountMoveLine)
        .filter(
            AccountMoveLine.move_id == invoice.move_id,
            AccountMoveLine.account_id == settlement_account_id,
        )
        .first()
    )
    payment_line = (
        db.query(AccountMoveLine)
        .filter(
            AccountMoveLine.move_id == move.id,
            AccountMoveLine.account_id == settlement_account_id,
        )
        .first()
    )
    if invoice_line is None or payment_line is None:
        return
    try:
        reconciliation.reconcile(
            db,
            company_id=company_id,
            line_ids=[invoice_line.id, payment_line.id],
            user_id=None,
            amount_limit=amount,
        )
    except HTTPException:
        logger.warning(
            "Payment %s could not be auto-reconciled against invoice %s",
            move.name,
            invoice.number,
            exc_info=True,
        )


def register_payment(db: Session, data: PaymentCreate, *, company_id: UUID) -> Payment:
    """Register a payment (or refund) and generate its journal entry.

    Invoice payment (out_invoice):
        DR Cash / Bank  (payment journal default_debit_account)
        CR AR           (invoice journal default_debit_account, or credit_account_id)

    Bill payment (in_invoice):
        DR AP           (bill journal default_credit_account, or credit_account_id)
        CR Cash / Bank  (payment journal default_debit_account)

    Customer refund / CN settlement (out_refund):
        DR AR           (CN journal default_debit_account — clears the credit balance)
        CR Cash / Bank  (payment journal default_debit_account — money out to customer)

    Vendor refund receipt (in_refund):
        DR Cash / Bank  (payment journal default_debit_account — money in from vendor)
        CR AP           (CN journal default_credit_account — clears the debit balance)

    If invoice_id points to a credit note the CN's outstanding balance is reduced.
    When amount_residual reaches zero the document is marked as paid.
    """
    payment_journal = _require_journal(db, data.journal_id, company_id)
    if not payment_journal.default_debit_account_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The payment journal must have a default debit account "
                "(Cash / Bank) configured before payments can be registered"
            ),
        )

    _require_partner(db, data.partner_id, company_id)
    settlement_account_id: UUID | None = data.credit_account_id
    invoice: Invoice | None = None
    is_bill_payment = False

    if data.invoice_id:
        invoice = (
            db.query(Invoice)
            .options(joinedload(Invoice.lines))
            .filter(Invoice.id == data.invoice_id, Invoice.company_id == company_id)
            .first()
        )
        if not invoice:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invoice / bill / credit note not found",
            )

        if invoice.status not in (InvoiceStatus.posted,):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Only posted documents can be settled. This one is "
                    f"{invoice.status.value}."
                ),
            )
        if invoice.partner_id != data.partner_id:
            raise field_error(
                "partner_id",
                "Payment partner does not match the document partner",
            )
        if invoice.amount_residual <= _ZERO:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Document is already fully settled",
            )

        inv_journal = _require_journal(db, invoice.journal_id, company_id)

        if invoice.invoice_type == InvoiceType.in_invoice:
            # Vendor bill payment: DR AP / CR Cash
            is_bill_payment = True
            if settlement_account_id is None:
                settlement_account_id = inv_journal.default_credit_account_id
        elif invoice.invoice_type == InvoiceType.out_refund:
            # Customer refund (paying money back): DR AR / CR Cash
            # Same journal direction as a bill payment (debit = settlement, credit = cash).
            is_bill_payment = True
            if settlement_account_id is None:
                settlement_account_id = inv_journal.default_debit_account_id
        elif invoice.invoice_type == InvoiceType.in_refund:
            # Vendor refund receipt (receiving money): DR Cash / CR AP
            # Same journal direction as an invoice payment (debit = cash, credit = settlement).
            is_bill_payment = False
            if settlement_account_id is None:
                settlement_account_id = inv_journal.default_credit_account_id
        else:
            # Regular customer invoice: DR Cash / CR AR
            is_bill_payment = False
            if settlement_account_id is None:
                settlement_account_id = inv_journal.default_debit_account_id

    if settlement_account_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "credit_account_id is required when no invoice is linked "
                "and the AR/AP account cannot be inferred"
            ),
        )

    _require_account(db, settlement_account_id, company_id, "Settlement")

    draw = sequences_services.next_by_code(db, company_id, "pay", draw_date=data.date)
    if draw is None:
        raise HTTPException(
            status_code=422,
            detail="No sequence configured for payments. Please configure payment numbering in settings.",
        )
    pay_number = draw.formatted

    if is_bill_payment:
        # Bill payment: DR AP / CR Cash-Bank
        debit_lines = [
            {
                "account_id": settlement_account_id,
                "amount": data.amount,
                "name": f"Payment — {pay_number}",
            }
        ]
        credit_lines = [
            {
                "account_id": payment_journal.default_debit_account_id,
                "amount": data.amount,
                "name": f"Payment — {pay_number}",
            }
        ]
    else:
        # Invoice payment: DR Cash-Bank / CR AR
        debit_lines = [
            {
                "account_id": payment_journal.default_debit_account_id,
                "amount": data.amount,
                "name": f"Payment — {pay_number}",
            }
        ]
        credit_lines = [
            {
                "account_id": settlement_account_id,
                "amount": data.amount,
                "name": f"Payment — {pay_number}",
            }
        ]

    move = _build_move(
        db,
        company_id=company_id,
        journal_id=data.journal_id,
        partner_id=data.partner_id,
        entry_date=data.date,
        move_type=MoveType.payment,
        name=pay_number,
        ref=data.ref,
        debit_lines=debit_lines,
        credit_lines=credit_lines,
    )

    payment = Payment(
        company_id=company_id,
        partner_id=data.partner_id,
        journal_id=data.journal_id,
        invoice_id=data.invoice_id,
        move_id=move.id,
        date=data.date,
        amount=data.amount,
        currency=data.currency,
        ref=data.ref,
        state=PaymentState.posted,
    )
    db.add(payment)

    if invoice is not None:
        invoice.amount_residual = max(_ZERO, invoice.amount_residual - data.amount)
        if invoice.amount_residual == _ZERO:
            # Marks invoices/bills as paid and credit notes as fully refunded (also "paid").
            invoice.status = InvoiceStatus.paid
        audit.log_payment(
            db,
            invoice,
            pay_number=pay_number,
            amount=data.amount,
            currency=data.currency,
        )
        # Gives the payment's settlement line a matching code immediately,
        # same as applying an Outstanding Credit would -- otherwise this
        # payment would look perpetually "open" to the new engine and could
        # be offered again as a candidate credit. Recomputes (and has the
        # final say on) invoice.amount_residual/status set just above.
        _try_pair_payment_with_invoice(
            db,
            invoice=invoice,
            move=move,
            settlement_account_id=settlement_account_id,
            amount=data.amount,
            company_id=company_id,
        )

    safe_commit(db)
    db.refresh(payment)
    return payment


def get_payment(db: Session, payment_id: UUID, *, company_id: UUID) -> Payment:
    payment = (
        db.query(Payment)
        .options(
            joinedload(Payment.invoice),
            joinedload(Payment.move).joinedload(AccountMove.lines),
        )
        .filter(Payment.id == payment_id, Payment.company_id == company_id)
        .first()
    )
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found"
        )
    return payment


def cancel_payment(
    db: Session, payment_id: UUID, data: ResetOrCancelInput, *, company_id: UUID
) -> Payment:
    """Void a registered payment.

    ``register_payment`` posts a payment immediately -- there is no draft
    phase to delete from -- so this is its only undo path, the payment-side
    analogue of invoice/bill/credit-note's ``_cancel_document``. Unreconciles
    everything the payment's journal entry settled (``reconciliation
    .unreconcile``, via ``_unreconcile_and_delete_move`` -- reopens the
    invoice it paid, recomputing its ``amount_residual``/status the same way
    any other unreconcile does) and deletes that entry.

    The payment row itself is kept, never hard-deleted: its number and
    history stay visible, matching how a cancelled invoice is never purged
    either. A cancelled payment is final -- there is no reset-to-draft for a
    payment, since it would just be registered again.
    """
    payment = get_payment(db, payment_id, company_id=company_id)
    if payment.state == PaymentState.cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment is already cancelled.",
        )

    pay_number = payment.move_name
    invoice = payment.invoice

    if payment.move_id is not None:
        move = db.query(AccountMove).filter(AccountMove.id == payment.move_id).first()
        if move is not None:
            _unreconcile_and_delete_move(
                db, move, company_id=company_id, reason=data.reason
            )
        payment.move_id = None

    payment.state = PaymentState.cancelled

    if invoice is not None:
        audit.log_payment_cancelled(
            db,
            invoice,
            pay_number=pay_number,
            amount=payment.amount,
            currency=payment.currency,
            reason=data.reason,
        )

    safe_commit(db)
    db.refresh(payment)
    return payment


def unreconcile_payment(
    db: Session,
    payment_id: UUID,
    data: ResetOrCancelInput,
    *,
    company_id: UUID,
    user_id: UUID | None,
) -> Payment:
    """Remove the match between a payment and whatever it's settled, without
    touching the payment itself -- Odoo's own separation: reconciliation is a
    property of the *lines*, not of the payment record, so unreconciling
    never cancels, voids or deletes it. The payment stays ``posted`` with its
    journal entry intact; only the match (``AccPartialReconcile``) is
    removed, through the same ``reconciliation.unreconcile`` the invoice's
    own "Less Payment" panel uses (``AppliedCreditsPanel``/the generic
    ``/unreconcile`` endpoint) -- there is exactly one way a match gets
    undone.

    Clears ``invoice_id``: once freed, the payment is no longer *for* that
    invoice in particular -- it becomes an outstanding credit again, the
    same as any other unreconciled line, and ``outstanding.list_candidates``
    picks it up for a different invoice on nothing more than its line's own
    ``reconciled``/``amount_residual`` state (it never consults this column).

    Contrast ``cancel_payment``: that is the payment's own undo (it also
    unreconciles, then goes further and deletes the journal entry and marks
    the payment itself void). This is the lighter, Odoo-equivalent action --
    free the payment to be re-applied, not retire it.
    """
    payment = get_payment(db, payment_id, company_id=company_id)
    if payment.state != PaymentState.posted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a posted payment can be unreconciled. This one is {payment.state.value}.",
        )
    if payment.move_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment has no journal entry to unreconcile.",
        )

    reconciled_line_ids = [
        row[0]
        for row in db.query(AccountMoveLine.id).filter(
            AccountMoveLine.move_id == payment.move_id,
            AccountMoveLine.reconciled.is_(True),
        )
    ]
    if not reconciled_line_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment isn't reconciled against anything.",
        )

    pay_number = payment.move_name
    invoice = payment.invoice

    reconciliation.unreconcile(
        db,
        company_id=company_id,
        line_ids=reconciled_line_ids,
        user_id=user_id,
        reason=data.reason,
    )
    payment.invoice_id = None

    if invoice is not None:
        audit.log_payment_unreconciled(
            db,
            invoice,
            pay_number=pay_number,
            amount=payment.amount,
            currency=payment.currency,
            reason=data.reason,
        )

    safe_commit(db)
    db.refresh(payment)
    return payment


def reconcile_payment(
    db: Session,
    payment_id: UUID,
    data: ReconcilePaymentInput,
    *,
    company_id: UUID,
    user_id: UUID | None,
) -> Payment:
    """Apply a free (unreconciled) payment to an invoice -- the reverse of
    ``unreconcile_payment``.

    This is a thin, payment-side convenience over the exact same pipeline
    the invoice's own Outstanding Credits panel already runs
    (``outstanding.apply``): one way a match gets made, so every assign
    validator and after-reconcile hook (Study Radar's included) still runs,
    whether the match started from the invoice's side or the payment's. The
    only new work here is finding *which* line on the payment's own move is
    the free one to offer -- the account it's on must be reconcilable
    (``Account.is_reconcilable``), which is what tells it apart from the
    move's other, non-reconcilable liquidity line.
    """
    payment = get_payment(db, payment_id, company_id=company_id)
    if payment.state != PaymentState.posted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a posted payment can be reconciled. This one is {payment.state.value}.",
        )
    if payment.is_reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment is already reconciled.",
        )
    if payment.move_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment has no journal entry to reconcile.",
        )

    # Derive the free line from the invoice's own candidate list -- the exact
    # eligibility check ``outstanding.apply`` re-runs -- rather than an
    # independent query: the payment's move can carry more than one
    # reconcilable-account line (e.g. a reconcilable liquidity account), and
    # only the one matching THIS invoice's own receivable/payable account is
    # actually an outstanding credit for it.
    free_line_ids = [
        row["line_id"]
        for row in outstanding.list_candidates(
            db, data.invoice_id, company_id=company_id
        )
        if row["move_id"] == payment.move_id
    ]
    if not free_line_ids:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment has nothing left to apply to that document.",
        )

    outstanding.apply(
        db,
        data.invoice_id,
        company_id=company_id,
        line_ids=free_line_ids,
        amount=None,
        user_id=user_id,
    )
    payment.invoice_id = data.invoice_id
    db.flush()
    db.refresh(payment)

    invoice = payment.invoice
    if invoice is not None:
        audit.log_payment_reconciled(
            db,
            invoice,
            pay_number=payment.move_name,
            amount=payment.amount,
            currency=payment.currency,
        )

    safe_commit(db)
    db.refresh(payment)
    return payment


def delete_payment(db: Session, payment_id: UUID, *, company_id: UUID) -> None:
    """Hard-delete a payment -- only once it's cancelled.

    ``cancel_payment`` already unreconciled and deleted its journal entry and
    undid its financial effect; by the time a payment is cancelled, the row
    itself is inert history, not a ledger entry, so removing it is
    housekeeping rather than a bookkeeping event. A posted payment can't be
    deleted directly -- cancel it first, the same restriction a posted
    invoice/bill/credit note has (``_delete_draft_document``: "reverse it
    ... instead" -- here, "cancel it first").
    """
    payment = get_payment(db, payment_id, company_id=company_id)
    if payment.state != PaymentState.cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a cancelled payment can be deleted. Cancel it first.",
        )

    invoice = payment.invoice
    if invoice is not None:
        audit.log_payment_deleted(
            db, invoice, amount=payment.amount, currency=payment.currency
        )

    db.delete(payment)
    safe_commit(db)


def list_payments(
    db: Session,
    *,
    company_id: UUID,
    partner_id: UUID | None = None,
    invoice_id: UUID | None = None,
    state: PaymentState | None = None,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    payment_type: str | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[Payment]:
    query = (
        db.query(Payment, Partner.name)
        .options(
            joinedload(Payment.invoice),
            joinedload(Payment.move).joinedload(AccountMove.lines),
        )
        .outerjoin(Partner, Partner.id == Payment.partner_id)
        .outerjoin(AccountMove, AccountMove.id == Payment.move_id)
        .outerjoin(Journal, Journal.id == Payment.journal_id)
        .filter(Payment.company_id == company_id)
    )
    cond = ilike_any(q, AccountMove.name, Payment.ref, Partner.name)
    if cond is not None:
        query = query.filter(cond)
    if partner_id:
        query = query.filter(Payment.partner_id == partner_id)
    if invoice_id:
        query = query.filter(Payment.invoice_id == invoice_id)
    if state:
        query = query.filter(Payment.state == state)
    if date_from:
        query = query.filter(Payment.date >= date_from)
    if date_to:
        query = query.filter(Payment.date <= date_to)
    if payment_type:
        inbound_types = [InvoiceType.out_invoice, InvoiceType.out_refund]
        outbound_types = [InvoiceType.in_invoice, InvoiceType.in_refund]
        types = inbound_types if payment_type == "inbound" else outbound_types
        query = query.join(Invoice, Payment.invoice_id == Invoice.id).filter(
            Invoice.invoice_type.in_(types)
        )
    query = apply_sort(
        query,
        sort,
        PAYMENT_SORT_COLUMNS,
        default=Payment.date.desc(),
        tiebreak=Payment.id,
    )
    payments: list[Payment] = []
    for payment, partner_name in query.all():
        payment.partner_name = partner_name
        payments.append(payment)
    return payments


PAYMENT_SORT_COLUMNS = {
    # The list's "Ref" column shows the PAY/… number, falling back to the memo.
    "ref": func.lower(func.coalesce(AccountMove.name, Payment.ref)),
    "partner": func.lower(Partner.name),
    "date": Payment.date,
    "amount": Payment.amount,
    "journal": func.lower(Journal.name),
    "state": Payment.state,
}


# ── Journal Entries ───────────────────────────────────────────────────────────


_INVOICE_DOCUMENT_TYPE = {
    InvoiceType.out_invoice: "invoice",
    InvoiceType.in_invoice: "bill",
    InvoiceType.out_refund: "credit_note",
    InvoiceType.in_refund: "credit_note",
}


def _attach_move_links(db: Session, moves: list[AccountMove], company_id: UUID) -> None:
    """Populate transient deep-link attributes on each move so the UI can
    navigate from a journal entry back to its source document:

      - ``document_type`` / ``document_id`` — the invoice/bill/credit_note/payment
        that generated the entry (resolved via the document's ``move_id``), or
        for a stock posting the receipt/delivery whose moves point at it.
      - ``source_number`` — for refund moves (credit notes), the number of the
        original invoice/bill being reversed (via ``source_invoice_id``).
      - ``partner_name`` — the counterparty (customer/vendor) name, resolved
        from the move's ``partner_id``, for display on the journal list.
    """
    for move in moves:
        move.source_number = None
        move.document_type = None
        move.document_id = None
        move.partner_name = None

    if not moves:
        return

    move_ids = [move.id for move in moves]

    partner_ids = {move.partner_id for move in moves if move.partner_id}
    partner_names = (
        {
            p.id: p.name
            for p in db.query(Partner.id, Partner.name)
            .filter(Partner.id.in_(partner_ids), Partner.company_id == company_id)
            .all()
        }
        if partner_ids
        else {}
    )
    for move in moves:
        if move.partner_id:
            move.partner_name = partner_names.get(move.partner_id)

    invoices = (
        db.query(Invoice)
        .filter(Invoice.move_id.in_(move_ids), Invoice.company_id == company_id)
        .all()
    )
    invoice_by_move = {inv.move_id: inv for inv in invoices}

    payments = (
        db.query(Payment)
        .filter(Payment.move_id.in_(move_ids), Payment.company_id == company_id)
        .all()
    )
    payment_by_move = {pay.move_id: pay for pay in payments}

    source_ids = {inv.source_invoice_id for inv in invoices if inv.source_invoice_id}
    source_numbers = (
        {
            src.id: src.number
            for src in db.query(Invoice)
            .filter(Invoice.id.in_(source_ids), Invoice.company_id == company_id)
            .all()
        }
        if source_ids
        else {}
    )

    # A stock posting (NAP-140) names the transfer that moved the goods. Read
    # off the stock moves rather than stored on the entry, so entries posted
    # before this link existed resolve too. A count adjustment has no transfer
    # and stays unlinked.
    from api.v1.inventory.models import PickingTypeCode, StockMove, StockPicking

    transfer_by_move = {
        row.account_move_id: row
        for row in db.query(
            StockMove.account_move_id,
            StockPicking.id.label("picking_id"),
            StockPicking.picking_type_code,
        )
        .join(StockPicking, StockPicking.id == StockMove.picking_id)
        .filter(
            StockMove.account_move_id.in_(move_ids),
            StockMove.company_id == company_id,
        )
        .distinct()
        .all()
    }

    for move in moves:
        inv = invoice_by_move.get(move.id)
        if inv is not None:
            move.document_type = _INVOICE_DOCUMENT_TYPE.get(inv.invoice_type)
            move.document_id = inv.id
            if inv.source_invoice_id:
                move.source_number = source_numbers.get(inv.source_invoice_id)
            continue
        pay = payment_by_move.get(move.id)
        if pay is not None:
            move.document_type = "payment"
            move.document_id = pay.id
            continue
        transfer = transfer_by_move.get(move.id)
        if transfer is not None:
            move.document_type = (
                "receipt"
                if transfer.picking_type_code == PickingTypeCode.incoming
                else "delivery"
            )
            move.document_id = transfer.picking_id


def list_journal_entries(
    db: Session,
    *,
    company_id: UUID,
    move_type: MoveType | None = None,
    state: MoveState | None = None,
    partner_id: UUID | None = None,
    journal_id: UUID | None = None,
    exclude_journal_id: UUID | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[AccountMove]:
    query = (
        db.query(AccountMove)
        .outerjoin(Partner, Partner.id == AccountMove.partner_id)
        .outerjoin(Journal, Journal.id == AccountMove.journal_id)
        .filter(AccountMove.company_id == company_id)
    )
    cond = ilike_any(q, AccountMove.name, AccountMove.ref, Partner.name)
    if cond is not None:
        query = query.filter(cond)
    if move_type:
        query = query.filter(AccountMove.move_type == move_type)
    # Journal, for the list's "Inventory Valuation" type: stock postings are
    # `misc` entries in their own journal, so they are picked out — and kept out
    # of "Miscellaneous" — by journal rather than by a type of their own.
    if journal_id:
        query = query.filter(AccountMove.journal_id == journal_id)
    if exclude_journal_id:
        query = query.filter(AccountMove.journal_id != exclude_journal_id)
    if state:
        query = query.filter(AccountMove.state == state)
    if partner_id:
        query = query.filter(AccountMove.partner_id == partner_id)
    query = apply_sort(
        query,
        sort,
        JOURNAL_ENTRY_SORT_COLUMNS,
        default=AccountMove.date.desc(),
        tiebreak=AccountMove.id,
    )
    moves = query.all()
    _attach_move_links(db, moves, company_id)
    return moves


JOURNAL_ENTRY_SORT_COLUMNS = {
    "name": func.lower(AccountMove.name),
    "date": AccountMove.date,
    "journal": func.lower(Journal.name),
    "partner": func.lower(Partner.name),
    "ref": func.lower(AccountMove.ref),
    "move_type": AccountMove.move_type,
    "state": AccountMove.state,
}


def get_journal_entry(db: Session, move_id: UUID, *, company_id: UUID) -> AccountMove:
    move = (
        db.query(AccountMove)
        .options(joinedload(AccountMove.lines))
        .filter(AccountMove.id == move_id, AccountMove.company_id == company_id)
        .first()
    )
    if not move:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found"
        )
    _attach_move_links(db, [move], company_id)
    return move


# ── Bank Reconciliation ───────────────────────────────────────────────────────


def _require_bank_statement(
    db: Session, statement_id: UUID, company_id: UUID
) -> BankStatement:
    stmt = (
        db.query(BankStatement)
        .filter(
            BankStatement.id == statement_id,
            BankStatement.company_id == company_id,
        )
        .first()
    )
    if not stmt:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bank statement not found",
        )
    return stmt


def _require_statement_line(
    db: Session, line_id: UUID, company_id: UUID
) -> BankStatementLine:
    line = (
        db.query(BankStatementLine)
        .filter(
            BankStatementLine.id == line_id,
            BankStatementLine.company_id == company_id,
        )
        .first()
    )
    if not line:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bank statement line not found",
        )
    return line


def _compute_statement_summary(stmt: BankStatement) -> dict:
    """Return line_count, reconciled_count, balance_end_real for a statement."""
    lines = stmt.lines or []
    line_count = len(lines)
    reconciled_count = sum(1 for ln in lines if ln.is_reconciled)
    reconciled_total = sum(ln.amount for ln in lines if ln.is_reconciled)
    balance_end_real = Decimal(str(stmt.balance_start)) + Decimal(str(reconciled_total))
    return {
        "line_count": line_count,
        "reconciled_count": reconciled_count,
        "balance_end_real": balance_end_real,
    }


def _enrich_statement(stmt: BankStatement, db: Session) -> BankStatement:
    """Attach transient summary fields and enrich line partner names."""
    summary = _compute_statement_summary(stmt)
    stmt.line_count = summary["line_count"]
    stmt.reconciled_count = summary["reconciled_count"]
    stmt.balance_end_real = summary["balance_end_real"]

    # Resolve partner names for lines
    partner_ids = {ln.partner_id for ln in stmt.lines if ln.partner_id}
    partner_map: dict[UUID, str] = {}
    if partner_ids:
        partners = (
            db.query(Partner.id, Partner.name).filter(Partner.id.in_(partner_ids)).all()
        )
        partner_map = {p.id: p.name for p in partners}

    # Build matched_move_lines for each line
    for ln in stmt.lines:
        ln.partner_name = partner_map.get(ln.partner_id) if ln.partner_id else None
        matched: list = []
        for junc in ln.matched_moves:
            aml = junc.move_line
            if aml:
                move_ref = aml.move.name if aml.move else "/"
                partner_name: str | None = None
                if aml.partner_id:
                    partner_name = partner_map.get(aml.partner_id)
                    if partner_name is None:
                        p = (
                            db.query(Partner)
                            .filter(Partner.id == aml.partner_id)
                            .first()
                        )
                        partner_name = p.name if p else None
                matched.append(
                    {
                        "move_line_id": aml.id,
                        "move_id": aml.move_id,
                        "move_ref": move_ref,
                        "amount": junc.amount,
                        "partner_name": partner_name,
                    }
                )
        ln.matched_move_lines = matched
    return stmt


def _require_open_statement(stmt: BankStatement, action: str) -> None:
    """A validated (reconciled) or cancelled statement is read-only (CB-27)."""
    if stmt.state in (BankStatementState.reconciled, BankStatementState.cancelled):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Can't {action}: statement {stmt.name} is {stmt.state.value}.",
        )


# ── Statement CRUD ────────────────────────────────────────────────────────────


def create_bank_statement(
    db: Session, data: BankStatementCreate, *, company_id: UUID
) -> BankStatement:
    journal = _require_journal(db, data.journal_id, company_id)
    if journal.type not in (JournalType.bank, JournalType.cash):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Bank statements can only be created for bank or cash journals",
        )
    if not (data.name or "").strip():
        draw = sequences_services.next_by_code(
            db, company_id, "stm", draw_date=data.date
        )
        if draw is None:
            raise HTTPException(
                status_code=422,
                detail="No sequence configured for statements. Please configure statement numbering in settings.",
            )
        name = draw.formatted
    else:
        name = (data.name or "").strip()
    stmt = BankStatement(
        company_id=company_id,
        journal_id=data.journal_id,
        name=name,
        date=data.date,
        balance_start=data.balance_start,
        balance_end_statement=data.balance_end_statement,
        state=BankStatementState.draft,
    )
    db.add(stmt)
    safe_commit(db)
    db.refresh(stmt)
    stmt.line_count = 0
    stmt.reconciled_count = 0
    stmt.balance_end_real = Decimal(str(stmt.balance_start))
    stmt.lines = []
    return stmt


def get_bank_statement(
    db: Session, statement_id: UUID, *, company_id: UUID
) -> BankStatement:
    stmt = (
        db.query(BankStatement)
        .options(
            joinedload(BankStatement.lines)
            .joinedload(BankStatementLine.matched_moves)
            .joinedload(BankStatementLineMove.move_line)
            .joinedload(AccountMoveLine.move)
        )
        .filter(
            BankStatement.id == statement_id,
            BankStatement.company_id == company_id,
        )
        .first()
    )
    if not stmt:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Bank statement not found"
        )
    return _enrich_statement(stmt, db)


BANK_STATEMENT_SORT_COLUMNS = {
    "name": func.lower(BankStatement.name),
    "date": BankStatement.date,
    "journal": func.lower(Journal.name),
    "balance_start": BankStatement.balance_start,
    "balance_end_statement": BankStatement.balance_end_statement,
    "state": BankStatement.state,
}


def list_bank_statements(
    db: Session,
    *,
    company_id: UUID,
    journal_id: UUID | None = None,
    state: BankStatementState | None = None,
    q: str | None = None,
    sort: str | None = None,
) -> list[BankStatement]:
    query = (
        db.query(BankStatement)
        .options(joinedload(BankStatement.lines))
        .outerjoin(Journal, Journal.id == BankStatement.journal_id)
        .filter(BankStatement.company_id == company_id)
    )
    if journal_id:
        query = query.filter(BankStatement.journal_id == journal_id)
    if state:
        query = query.filter(BankStatement.state == state)
    cond = ilike_any(q, BankStatement.name, Journal.name)
    if cond is not None:
        query = query.filter(cond)
    query = apply_sort(
        query,
        sort,
        BANK_STATEMENT_SORT_COLUMNS,
        default=BankStatement.date.desc(),
        tiebreak=BankStatement.id,
    )
    stmts = query.all()
    for stmt in stmts:
        summary = _compute_statement_summary(stmt)
        stmt.line_count = summary["line_count"]
        stmt.reconciled_count = summary["reconciled_count"]
        stmt.balance_end_real = summary["balance_end_real"]
    return stmts


def update_bank_statement(
    db: Session,
    statement_id: UUID,
    data: BankStatementUpdate,
    *,
    company_id: UUID,
) -> BankStatement:
    stmt = _require_bank_statement(db, statement_id, company_id)
    if stmt.state not in (BankStatementState.draft, BankStatementState.open):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft or open statements can be edited",
        )
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(stmt, field, value)
    safe_commit(db)
    db.refresh(stmt)
    return get_bank_statement(db, statement_id, company_id=company_id)


def delete_bank_statement(db: Session, statement_id: UUID, *, company_id: UUID) -> None:
    stmt = _require_bank_statement(db, statement_id, company_id)
    if stmt.state not in (BankStatementState.draft,):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft statements can be deleted",
        )
    db.delete(stmt)
    safe_commit(db)


# ── Statement Lines ───────────────────────────────────────────────────────────


def create_statement_line(
    db: Session,
    statement_id: UUID,
    data: BankStatementLineCreate,
    *,
    company_id: UUID,
) -> BankStatementLine:
    stmt = _require_bank_statement(db, statement_id, company_id)
    _require_open_statement(stmt, "add lines")
    seq = (
        db.query(func.max(BankStatementLine.sequence))
        .filter(BankStatementLine.statement_id == statement_id)
        .scalar()
    ) or 0
    line = BankStatementLine(
        company_id=company_id,
        statement_id=statement_id,
        sequence=seq + 10,
        date=data.date,
        payment_ref=data.payment_ref,
        partner_id=data.partner_id,
        amount=data.amount,
        running_balance=data.running_balance,
        narration=data.narration,
        is_reconciled=False,
    )
    db.add(line)
    if stmt.state == BankStatementState.draft:
        stmt.state = BankStatementState.open
    safe_commit(db)
    db.refresh(line)
    line.matched_move_lines = []
    line.partner_name = None
    return line


def update_statement_line(
    db: Session,
    line_id: UUID,
    data: BankStatementLineUpdate,
    *,
    company_id: UUID,
) -> BankStatementLine:
    line = _require_statement_line(db, line_id, company_id)
    _require_open_statement(line.statement, "edit this line")
    if line.is_reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit a reconciled statement line",
        )
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(line, field, value)
    safe_commit(db)
    db.refresh(line)
    line.matched_move_lines = []
    line.partner_name = None
    return line


def delete_statement_line(db: Session, line_id: UUID, *, company_id: UUID) -> None:
    line = _require_statement_line(db, line_id, company_id)
    _require_open_statement(line.statement, "delete this line")
    if line.is_reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a reconciled statement line",
        )
    db.delete(line)
    safe_commit(db)


# ── CSV Import ────────────────────────────────────────────────────────────────

_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y")


def _parse_date(value: str) -> date_type | None:
    value = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            import datetime

            return datetime.datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(value: str) -> Decimal | None:
    value = value.strip().replace(",", "").replace(" ", "")
    if not value:
        return None
    try:
        return Decimal(value)
    except Exception:
        return None


def import_statement_csv(
    db: Session,
    statement_id: UUID,
    content: bytes,
    *,
    company_id: UUID,
) -> dict:
    """Parse a CSV file and create BankStatementLine records.

    Supports two formats (auto-detected by header):
      Format A: date, description/narration, amount   (signed: + inflow, - outflow)
      Format B: date, description/narration, debit, credit
    """
    stmt = _require_bank_statement(db, statement_id, company_id)
    _require_open_statement(stmt, "import lines")

    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return {"created": 0, "skipped": 0, "errors": ["Empty file"]}

    # Detect header and format
    header = [h.strip().lower() for h in rows[0]]
    has_debit_credit = any("debit" in h for h in header) and any(
        "credit" in h for h in header
    )

    # Find column indices
    date_idx = next((i for i, h in enumerate(header) if "date" in h), None)
    desc_idx = next(
        (
            i
            for i, h in enumerate(header)
            if any(k in h for k in ("desc", "narr", "label", "memo", "detail", "ref"))
        ),
        None,
    )
    if has_debit_credit:
        debit_idx = next((i for i, h in enumerate(header) if "debit" in h), None)
        credit_idx = next((i for i, h in enumerate(header) if "credit" in h), None)
        amount_idx = None
    else:
        amount_idx = next(
            (i for i, h in enumerate(header) if "amount" in h or "value" in h),
            None,
        )
        debit_idx = credit_idx = None

    if date_idx is None:
        return {"created": 0, "skipped": 0, "errors": ["Cannot find a 'date' column"]}

    # Get current max sequence
    seq = (
        db.query(func.max(BankStatementLine.sequence))
        .filter(BankStatementLine.statement_id == statement_id)
        .scalar()
    ) or 0

    created = 0
    skipped = 0
    errors: list[str] = []

    for row_num, row in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in row):
            continue  # skip blank rows

        # Date
        raw_date = row[date_idx].strip() if date_idx < len(row) else ""
        parsed_date = _parse_date(raw_date)
        if parsed_date is None:
            errors.append(f"Row {row_num}: cannot parse date '{raw_date}'")
            skipped += 1
            continue

        # Amount
        if has_debit_credit:
            raw_debit = (
                row[debit_idx].strip()
                if debit_idx is not None and debit_idx < len(row)
                else ""
            )
            raw_credit = (
                row[credit_idx].strip()
                if credit_idx is not None and credit_idx < len(row)
                else ""
            )
            debit_amt = _parse_amount(raw_debit) or _ZERO
            credit_amt = _parse_amount(raw_credit) or _ZERO
            # Inflow = credit (money coming in to bank account), outflow = debit (money out)
            amount = credit_amt - debit_amt
        else:
            raw_amount = (
                row[amount_idx].strip()
                if amount_idx is not None and amount_idx < len(row)
                else ""
            )
            amount = _parse_amount(raw_amount)
            if amount is None:
                errors.append(f"Row {row_num}: cannot parse amount '{raw_amount}'")
                skipped += 1
                continue

        # Description
        narration: str | None = None
        if desc_idx is not None and desc_idx < len(row):
            narration = row[desc_idx].strip() or None

        seq += 10
        line = BankStatementLine(
            company_id=company_id,
            statement_id=statement_id,
            sequence=seq,
            date=parsed_date,
            payment_ref=narration,
            amount=amount,
            narration=narration,
            is_reconciled=False,
        )
        db.add(line)
        created += 1

    if created:
        db.flush()
        if stmt.state == BankStatementState.draft:
            stmt.state = BankStatementState.open
        safe_commit(db)
    return {"created": created, "skipped": skipped, "errors": errors}


# ── Outstanding Entries ───────────────────────────────────────────────────────


def get_outstanding_entries(
    db: Session,
    journal_id: UUID,
    *,
    company_id: UUID,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
) -> list[dict]:
    """Return unreconciled AccountMoveLines on a bank/cash journal's GL account.

    These are posted GL entries that hit the bank account but have not yet been
    matched to a bank statement line.
    """
    journal = _require_journal(db, journal_id, company_id)

    # Collect the GL account IDs associated with this bank/cash journal
    account_ids = {
        aid
        for aid in (
            journal.default_debit_account_id,
            journal.default_credit_account_id,
        )
        if aid is not None
    }
    if not account_ids:
        return []

    query = (
        db.query(AccountMoveLine)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .join(Account, AccountMoveLine.account_id == Account.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.account_id.in_(account_ids),
            AccountMove.state == MoveState.posted,
            AccountMoveLine.bank_reconciled.is_(False),
        )
    )
    if date_from:
        query = query.filter(AccountMove.date >= date_from)
    if date_to:
        query = query.filter(AccountMove.date <= date_to)

    aml_rows = query.order_by(AccountMove.date.desc()).all()

    # Resolve partner names
    partner_ids = {aml.partner_id for aml in aml_rows if aml.partner_id}
    partner_map: dict[UUID, str] = {}
    if partner_ids:
        partners = (
            db.query(Partner.id, Partner.name).filter(Partner.id.in_(partner_ids)).all()
        )
        partner_map = {p.id: p.name for p in partners}

    results = []
    for aml in aml_rows:
        move = aml.move
        net_amount = Decimal(str(aml.debit)) - Decimal(str(aml.credit))
        results.append(
            {
                "move_line_id": aml.id,
                "move_id": aml.move_id,
                "move_ref": move.name if move else "/",
                "date": move.date if move else None,
                "partner_id": aml.partner_id,
                "partner_name": partner_map.get(aml.partner_id)
                if aml.partner_id
                else None,
                "account_id": aml.account_id,
                "account_name": aml.account.name if aml.account else "",
                "debit": Decimal(str(aml.debit)),
                "credit": Decimal(str(aml.credit)),
                "net_amount": net_amount,
            }
        )
    return results


# ── Auto-Match ────────────────────────────────────────────────────────────────


def auto_match_statement(
    db: Session, statement_id: UUID, *, company_id: UUID
) -> AutoMatchResponse:
    """Auto-match unreconciled statement lines to outstanding GL entries.

    Matching criteria (in priority order):
      1. Exact amount match (abs(statement_line.amount) == abs(net_amount of GL line))
      2. Date within 7 days
      3. Partner match (if detected on statement line)

    Creates a match only when exactly ONE candidate passes all criteria.
    """
    stmt = _require_bank_statement(db, statement_id, company_id)
    _require_open_statement(stmt, "auto-match")
    journal = _require_journal(db, stmt.journal_id, company_id)

    account_ids = {
        aid
        for aid in (
            journal.default_debit_account_id,
            journal.default_credit_account_id,
        )
        if aid is not None
    }
    if not account_ids:
        return AutoMatchResponse(matched=0, skipped=0)

    # Fetch all outstanding entries for this journal
    outstanding = (
        db.query(AccountMoveLine)
        .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
        .filter(
            AccountMoveLine.company_id == company_id,
            AccountMoveLine.account_id.in_(account_ids),
            AccountMove.state == MoveState.posted,
            AccountMoveLine.bank_reconciled.is_(False),
        )
        .all()
    )

    # Index outstanding entries by absolute net amount for fast lookup
    from collections import defaultdict

    outstanding_by_amount: dict[Decimal, list[AccountMoveLine]] = defaultdict(list)
    for aml in outstanding:
        net = abs(Decimal(str(aml.debit)) - Decimal(str(aml.credit)))
        outstanding_by_amount[net].append(aml)

    matched = 0
    skipped = 0
    matched_aml_ids: set[UUID] = set()

    for ln in stmt.lines:
        if ln.is_reconciled:
            continue

        target_amount = abs(Decimal(str(ln.amount)))
        candidates = [
            aml
            for aml in outstanding_by_amount.get(target_amount, [])
            if aml.id not in matched_aml_ids
        ]

        if not candidates:
            skipped += 1
            continue

        # Filter by date proximity (within 7 days)

        date_candidates = [
            aml
            for aml in candidates
            if aml.move and abs((aml.move.date - ln.date).days) <= 7
        ]
        if date_candidates:
            candidates = date_candidates

        # Filter by partner match if available
        if ln.partner_id:
            partner_candidates = [
                aml for aml in candidates if aml.partner_id == ln.partner_id
            ]
            if partner_candidates:
                candidates = partner_candidates

        if len(candidates) != 1:
            skipped += 1
            continue

        aml = candidates[0]
        matched_aml_ids.add(aml.id)

        # Create junction record
        junc = BankStatementLineMove(
            statement_line_id=ln.id,
            move_line_id=aml.id,
            amount=Decimal(str(ln.amount)),
        )
        db.add(junc)

        aml.bank_reconciled = True
        ln.is_reconciled = True
        matched += 1

    if matched:
        safe_commit(db)

    return AutoMatchResponse(matched=matched, skipped=skipped)


# ── Manual Reconciliation ─────────────────────────────────────────────────────


def reconcile_statement_line(
    db: Session,
    line_id: UUID,
    data: ReconcileInput,
    *,
    company_id: UUID,
) -> BankStatementLine:
    """Manually reconcile a bank statement line against one or more GL entries.

    If the sum of matched GL entries differs from the statement line amount and
    `data.writeoff` is provided, a write-off journal entry is created to absorb
    the difference.
    """
    line = _require_statement_line(db, line_id, company_id)
    if line.is_reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This statement line is already reconciled",
        )

    stmt = _require_bank_statement(db, line.statement_id, company_id)
    _require_open_statement(stmt, "reconcile")
    journal = _require_journal(db, stmt.journal_id, company_id)

    # Validate all move lines belong to this company, are posted, and unreconciled
    aml_list: list[AccountMoveLine] = []
    for aml_id in data.move_line_ids:
        aml = (
            db.query(AccountMoveLine)
            .join(AccountMove, AccountMoveLine.move_id == AccountMove.id)
            .filter(
                AccountMoveLine.id == aml_id,
                AccountMoveLine.company_id == company_id,
                AccountMove.state == MoveState.posted,
                AccountMoveLine.bank_reconciled.is_(False),
            )
            .first()
        )
        if not aml:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"GL entry {aml_id} not found, already reconciled, or not posted",
            )
        aml_list.append(aml)

    # Compute matched amount vs statement line amount
    matched_sum = sum(
        abs(Decimal(str(aml.debit)) - Decimal(str(aml.credit))) for aml in aml_list
    )
    line_amount = abs(Decimal(str(line.amount)))
    difference = (line_amount - matched_sum).quantize(_Q6)

    if abs(difference) > _TOLERANCE and data.writeoff is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Matched amount {matched_sum} differs from statement line amount "
                f"{line_amount} by {difference}. Provide a write-off to absorb the difference."
            ),
        )

    # Create write-off journal entry if needed
    if abs(difference) > _TOLERANCE and data.writeoff is not None:
        wo = data.writeoff
        _require_account(db, wo.account_id, company_id, "writeoff.account_id")
        year = line.date.year
        wo_name = f"WO/{year}/{line.id}"

        # Write-off direction depends on whether statement line is inflow or outflow
        bank_account_id = (
            journal.default_debit_account_id or journal.default_credit_account_id
        )
        if line.amount > 0:
            # Inflow — bank debit is larger than matched credits: debit bank, credit writeoff account
            debit_lines = [
                {
                    "account_id": bank_account_id,
                    "amount": difference,
                    "name": wo.description,
                }
            ]
            credit_lines = [
                {
                    "account_id": wo.account_id,
                    "amount": difference,
                    "name": wo.description,
                }
            ]
        else:
            # Outflow — matched debits exceed bank credit: debit writeoff, credit bank
            debit_lines = [
                {
                    "account_id": wo.account_id,
                    "amount": difference,
                    "name": wo.description,
                }
            ]
            credit_lines = [
                {
                    "account_id": bank_account_id,
                    "amount": difference,
                    "name": wo.description,
                }
            ]

        wo_move = _build_move(
            db,
            company_id=company_id,
            journal_id=stmt.journal_id,
            partner_id=line.partner_id,
            entry_date=line.date,
            move_type=MoveType.misc,
            name=wo_name,
            ref=wo.description,
            debit_lines=debit_lines,
            credit_lines=credit_lines,
        )
        # Find the bank-side line in the write-off move to include in matched set
        wo_bank_line = next(
            (aml for aml in wo_move.lines if aml.account_id == bank_account_id),
            None,
        )
        if wo_bank_line:
            aml_list.append(wo_bank_line)
        line.move_id = wo_move.id

    # Create junction records and mark lines as bank_reconciled
    for aml in aml_list:
        junc = BankStatementLineMove(
            statement_line_id=line.id,
            move_line_id=aml.id,
            amount=abs(Decimal(str(aml.debit)) - Decimal(str(aml.credit))),
        )
        db.add(junc)
        aml.bank_reconciled = True

    line.is_reconciled = True
    safe_commit(db)
    db.refresh(line)

    # Return enriched line via fresh statement fetch
    stmt_full = get_bank_statement(db, line.statement_id, company_id=company_id)
    enriched = next((ln for ln in stmt_full.lines if ln.id == line.id), None)
    if enriched is None:
        line.matched_move_lines = []
        line.partner_name = None
        return line
    return enriched


def undo_reconciliation(
    db: Session, line_id: UUID, *, company_id: UUID
) -> BankStatementLine:
    """Remove all reconciliation matches for a statement line."""
    line = _require_statement_line(db, line_id, company_id)
    _require_open_statement(line.statement, "undo a reconciliation")
    if not line.is_reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This statement line is not reconciled",
        )

    # Un-mark all matched GL lines
    for junc in line.matched_moves:
        aml = junc.move_line
        if aml:
            aml.bank_reconciled = False
        db.delete(junc)

    # If there was a write-off journal entry, delete it
    if line.move_id:
        wo_move = (
            db.query(AccountMove)
            .filter(
                AccountMove.id == line.move_id,
                AccountMove.company_id == company_id,
                AccountMove.move_type == MoveType.misc,
            )
            .first()
        )
        if wo_move:
            db.delete(wo_move)
        line.move_id = None

    line.is_reconciled = False

    # If all lines for this statement are now unreconciled, keep state as open
    # (not rolling back to draft — the statement still has lines)
    safe_commit(db)
    db.refresh(line)
    line.matched_move_lines = []
    line.partner_name = None
    return line


# ── Statement Validation ──────────────────────────────────────────────────────


def validate_statement(
    db: Session, statement_id: UUID, *, company_id: UUID
) -> BankStatement:
    stmt = _require_bank_statement(db, statement_id, company_id)
    _require_open_statement(stmt, "validate")
    unreconciled = [ln for ln in stmt.lines if not ln.is_reconciled]
    if unreconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{len(unreconciled)} line(s) are not yet reconciled. "
                "Reconcile or remove all lines before validating."
            ),
        )
    stmt.state = BankStatementState.reconciled
    safe_commit(db)
    db.refresh(stmt)
    return get_bank_statement(db, statement_id, company_id=company_id)


def reset_statement_to_draft(
    db: Session, statement_id: UUID, *, company_id: UUID
) -> BankStatement:
    stmt = _require_bank_statement(db, statement_id, company_id)
    if stmt.state == BankStatementState.reconciled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A validated (reconciled) statement cannot be reset to draft",
        )
    stmt.state = BankStatementState.draft
    safe_commit(db)
    return get_bank_statement(db, statement_id, company_id=company_id)


# ── Manual Journal Entries ────────────────────────────────────────────────────


def create_manual_journal_entry(
    db: Session,
    data: JournalEntryCreate,
    *,
    company_id: UUID,
    sequence_code: str = "misc",
    allow_archived: bool = True,
) -> AccountMove:
    """Post a balanced journal entry from explicit lines.

    Numbered from ``sequence_code`` — the shared MISC sequence unless a caller
    has its own, the way invoices, bills and credit notes each draw their own.
    Stock postings pass ``stj`` so an inventory valuation entry reads as one.
    """
    if len(data.lines) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A journal entry must have at least 2 lines",
        )
    for ln in data.lines:
        if ln.debit < 0 or ln.credit < 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Debit and credit amounts can't be negative",
            )
        if ln.debit > 0 and ln.credit > 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A line cannot carry both debit and credit amounts",
            )
        if ln.debit == 0 and ln.credit == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Each line must have a non-zero debit or credit amount",
            )

    journal = (
        db.query(Journal)
        .filter(Journal.id == data.journal_id, Journal.company_id == company_id)
        .first()
    )
    if not journal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Journal not found"
        )

    # Every line's account must be this company's; a person typing an entry
    # may not post to an archived one (CB-27). Automated postings (stock
    # valuation, WIP) pass ``allow_archived`` — their accounts come from
    # configuration, and refusing would block the goods movement itself.
    account_ids = {ln.account_id for ln in data.lines}
    accounts = {
        acct.id: acct
        for acct in db.query(Account).filter(
            Account.id.in_(account_ids), Account.company_id == company_id
        )
    }
    for index, ln in enumerate(data.lines):
        acct = accounts.get(ln.account_id)
        if acct is None:
            raise field_error(
                f"lines.{index}.account_id", f"Row {index + 1}: Account not found."
            )
        if not acct.is_active and not allow_archived:
            raise field_error(
                f"lines.{index}.account_id",
                f"Row {index + 1}: Account '{acct.code} {acct.name}' is archived "
                "and can't be posted to.",
            )

    draw = sequences_services.next_by_code(
        db, company_id, sequence_code, draw_date=data.date
    )
    if draw is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "No sequence configured for journal entries. Please configure "
                f"{sequence_code} numbering in settings."
            ),
        )
    name = draw.formatted
    partner_id = next((ln.partner_id for ln in data.lines if ln.partner_id), None)

    debit_lines = [
        {
            "account_id": ln.account_id,
            "amount": ln.debit,
            "name": ln.name,
            "partner_id": ln.partner_id,
        }
        for ln in data.lines
        if ln.debit > 0
    ]
    credit_lines = [
        {
            "account_id": ln.account_id,
            "amount": ln.credit,
            "name": ln.name,
            "partner_id": ln.partner_id,
        }
        for ln in data.lines
        if ln.credit > 0
    ]

    return _build_move(
        db,
        company_id=company_id,
        journal_id=data.journal_id,
        partner_id=partner_id,
        entry_date=data.date,
        move_type=MoveType.misc,
        name=name,
        ref=data.ref,
        debit_lines=debit_lines,
        credit_lines=credit_lines,
    )


def _match(term: str, *columns) -> ColumnElement[bool]:
    """``ilike_any`` for a term already known to be non-blank."""
    cond = ilike_any(term, *columns)
    assert cond is not None
    return cond


def search_accounting(
    db: Session,
    *,
    company_id: UUID,
    q: str,
    limit: int = 5,
) -> list[dict]:
    """Cross-entity quick search for the accounting command palette.

    Runs case-insensitive matches across accounts, journals, invoices, bills,
    credit notes and partners, capped at `limit` hits per category. Returns a
    flat list of {category, id, label, sublabel} dicts.
    """
    term = q.strip()
    if not term:
        return []
    results: list[dict] = []

    # Accounts — by code or name
    accounts = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            _match(term, Account.code, Account.name),
        )
        .order_by(Account.code)
        .limit(limit)
        .all()
    )
    for a in accounts:
        results.append(
            {
                "category": "account",
                "id": a.id,
                "label": f"{a.code} — {a.name}",
                "sublabel": "Account",
            }
        )

    # Journals — by name or code
    journals = (
        db.query(Journal)
        .filter(
            Journal.company_id == company_id,
            _match(term, Journal.name, Journal.code),
        )
        .order_by(Journal.name)
        .limit(limit)
        .all()
    )
    for j in journals:
        results.append(
            {
                "category": "journal",
                "id": j.id,
                "label": f"{j.name} ({j.code})",
                "sublabel": "Journal",
            }
        )

    # Invoices / Bills / Credit notes — by number or ref, split by invoice_type
    type_meta = {
        InvoiceType.out_invoice: ("invoice", "Customer Invoice"),
        InvoiceType.in_invoice: ("bill", "Vendor Bill"),
        InvoiceType.out_refund: ("credit_note", "Customer Credit Note"),
        InvoiceType.in_refund: ("credit_note", "Vendor Credit Note"),
    }
    for inv_type, (category, sublabel) in type_meta.items():
        docs = (
            db.query(Invoice)
            .filter(
                Invoice.company_id == company_id,
                Invoice.invoice_type == inv_type,
                # Match by amount too, e.g. "1710" finds a $1,710.00 doc.
                # Escaped, so "%" or "_" match only themselves (CB-15).
                _match(
                    term,
                    Invoice.number,
                    Invoice.ref,
                    cast(Invoice.amount_total, String),
                    cast(Invoice.amount_residual, String),
                ),
            )
            .order_by(Invoice.date.desc())
            .limit(limit)
            .all()
        )
        for d in docs:
            label = d.number if d.number and d.number != "/" else "Draft"
            if d.ref:
                label = f"{label} · {d.ref}"
            results.append(
                {
                    "category": category,
                    "id": d.id,
                    "label": label,
                    "sublabel": f"{sublabel} · {d.currency} {d.amount_total:,.2f}",
                }
            )

    # Partners — by name (customers and vendors)
    partners = (
        db.query(Partner)
        .filter(
            Partner.company_id == company_id,
            or_(Partner.is_customer.is_(True), Partner.is_vendor.is_(True)),
            _match(term, Partner.name),
        )
        .order_by(Partner.name)
        .limit(limit)
        .all()
    )
    for p in partners:
        kind = "Customer" if p.is_customer else "Vendor"
        results.append(
            {
                "category": "partner",
                "id": p.id,
                "label": p.name,
                "sublabel": kind,
            }
        )

    return results
