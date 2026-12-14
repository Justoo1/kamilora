"""Budgets: an amount per income or expense account over a date range.

The one "state → allowed actions" map for a budget (CB-27), enforced here,
never only by hiding buttons:

    draft      edit (header and lines), delete, approve, cancel
    approved   back to draft (reason), cancel
    cancelled  back to draft (reason)

Approved and cancelled budgets are read-only. Duplicating works from any
state and always makes a new draft.

Everything that happens to a budget is written to its Chatter thread (CB-24):
header columns are tracked automatically (``AccBudget.__chatter_track__``);
creation, line changes, state changes, duplication and deletion are posted
here as undeletable system notes in the same unit of work as the change.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Query, Session, selectinload

from api.v1.chatter.models import Message, MessageType
from core.context import current_actor_id
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import FieldValueError, check_date_order, field_error, name_taken

from .models import AccBudget, AccBudgetLine, Account, AccountType, BudgetState
from .reports import budget_vs_actual_report
from .schemas import (
    BudgetBulkDeleteFailure,
    BudgetBulkDeleteResult,
    BudgetCreate,
    BudgetDuplicateIn,
    BudgetLineIn,
    BudgetUpdate,
)

RES_MODEL = AccBudget.__chatter_model__

STATE_LABELS = {
    BudgetState.draft: "Draft",
    BudgetState.approved: "Approved",
    BudgetState.cancelled: "Cancelled",
}

#: Account types a budget line may use.
BUDGET_ACCOUNT_TYPES = (AccountType.income, AccountType.expense)

ZERO = Decimal("0")


# ── Labels and audit notes ────────────────────────────────────────────────────


def _money(value) -> str:
    return f"{Decimal(str(value or 0)).quantize(Decimal('0.01')):,.2f}"


def _account_label(account: Account | None) -> str:
    return f"{account.code} {account.name}" if account else "(account removed)"


def _note(db: Session, budget: AccBudget, body: str) -> None:
    """One undeletable system note on the budget's thread (CB-26). Never
    commits: it rides the caller's unit of work."""
    db.add(
        Message(
            company_id=budget.company_id,
            res_model=RES_MODEL,
            res_id=budget.id,
            author_id=current_actor_id.get(),
            message_type=MessageType.note,
            body=body,
            is_internal=True,
            is_system=True,
        )
    )


def _snapshot(budget: AccBudget) -> dict[UUID, dict]:
    """account id → the readable state of its line, before an edit."""
    return {
        line.account_id: {
            "account": _account_label(line.account),
            "amount": Decimal(str(line.amount or 0)),
            "note": line.note,
        }
        for line in budget.lines
    }


def _line_changes(before: dict[UUID, dict], after: dict[UUID, dict]) -> list[str]:
    """Readable add / change / remove entries, lines matched by account (one
    line per account), in the order the accounts are listed."""
    changes: list[str] = []
    for account_id, new in after.items():
        old = before.get(account_id)
        if old is None:
            text = f"Line added: {new['account']}, {_money(new['amount'])}"
            if new["note"]:
                text += f" ({new['note']})"
            changes.append(text)
            continue
        diffs = []
        if old["amount"] != new["amount"]:
            diffs.append(f"Amount: {_money(old['amount'])} → {_money(new['amount'])}")
        if (old["note"] or None) != (new["note"] or None):
            diffs.append(f"Note: {old['note'] or '—'} → {new['note'] or '—'}")
        if diffs:
            changes.append(f"Line changed: {new['account']}. " + "; ".join(diffs))
    for account_id, old in before.items():
        if account_id not in after:
            changes.append(f"Line removed: {old['account']}, {_money(old['amount'])}")
    return changes


def _totals(lines) -> tuple[Decimal, Decimal]:
    income = expense = ZERO
    for line in lines:
        amount = Decimal(str(line.amount or 0))
        if line.account and line.account.type == AccountType.income:
            income += amount
        elif line.account and line.account.type == AccountType.expense:
            expense += amount
    return income, expense


def _period(budget: AccBudget) -> str:
    return f"{budget.date_from.isoformat()} to {budget.date_to.isoformat()}"


# ── Lookups and checks ────────────────────────────────────────────────────────


def _get(db: Session, budget_id: UUID, company_id: UUID) -> AccBudget:
    budget = (
        db.query(AccBudget)
        .options(selectinload(AccBudget.lines).selectinload(AccBudgetLine.account))
        .filter(AccBudget.id == budget_id, AccBudget.company_id == company_id)
        .first()
    )
    if budget is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Budget not found.")
    return budget


def _check_name(
    db: Session, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        AccBudget.name,
        name,
        scope=(AccBudget.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=AccBudget.id,
    ):
        raise field_error(
            "name",
            f"A budget named '{name}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def _check_dates(date_from: date, date_to: date) -> None:
    try:
        check_date_order(
            date_from,
            date_to,
            start_label="Start date",
            end_label="End date",
            end_field="date_to",
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc


def _require_draft(budget: AccBudget, action: str) -> None:
    if budget.state != BudgetState.draft:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This budget is {STATE_LABELS[budget.state].lower()}, so it can't be "
            f"{action}. Set it back to draft first.",
        )


def _resolve_accounts(
    db: Session,
    lines: list[BudgetLineIn],
    *,
    company_id: UUID,
    allowed_archived: frozenset[UUID] | set[UUID] = frozenset(),
) -> dict[UUID, Account]:
    """The accounts the lines name, each checked: in this company, an income
    or expense account, and active (an archived account can't be put on a
    budget, though a line it already had may stay). Errors are filed under
    the row that named the account."""
    ids = {line.account_id for line in lines}
    accounts = (
        {
            a.id: a
            for a in db.query(Account)
            .filter(Account.company_id == company_id, Account.id.in_(ids))
            .all()
        }
        if ids
        else {}
    )
    for index, line in enumerate(lines):
        field = f"lines.{index}.account_id"
        account = accounts.get(line.account_id)
        if account is None:
            raise field_error(field, f"Row {index + 1}: account not found.")
        if account.type not in BUDGET_ACCOUNT_TYPES:
            raise field_error(
                field,
                f"Row {index + 1}: {account.code} {account.name} is not an income "
                "or expense account. Budgets take income and expense accounts only.",
            )
        if not account.is_active and account.id not in allowed_archived:
            raise field_error(
                field,
                f"Row {index + 1}: {account.code} {account.name} is archived and "
                "can't be added to a budget.",
            )
    return accounts


def _set_lines(
    budget: AccBudget,
    lines: list[BudgetLineIn],
    accounts: dict[UUID, Account],
) -> None:
    """Replace the budget's lines, keeping a row whose account stays (so its
    id is stable) and updating its amount and note. Rows left out are
    orphans, deleted by the relationship's cascade."""
    existing = {line.account_id: line for line in budget.lines}
    keep: list[AccBudgetLine] = []
    for data in lines:
        row = existing.pop(data.account_id, None)
        if row is None:
            row = AccBudgetLine(
                company_id=budget.company_id,
                account_id=data.account_id,
                account=accounts[data.account_id],
            )
        row.amount = data.amount
        row.note = data.note
        keep.append(row)
    budget.lines[:] = keep


# ── Read ─────────────────────────────────────────────────────────────────────


def _totals_subquery(db: Session):
    """Per budget: line count, income total and expense total."""
    return (
        db.query(
            AccBudgetLine.budget_id.label("budget_id"),
            func.count(AccBudgetLine.id).label("line_count"),
            func.coalesce(
                func.sum(AccBudgetLine.amount).filter(
                    Account.type == AccountType.income
                ),
                0,
            ).label("total_income"),
            func.coalesce(
                func.sum(AccBudgetLine.amount).filter(
                    Account.type == AccountType.expense
                ),
                0,
            ).label("total_expense"),
        )
        .join(Account, AccBudgetLine.account_id == Account.id)
        .group_by(AccBudgetLine.budget_id)
        .subquery()
    )


def budgets_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: BudgetState | None = None,
    sort: str | None = None,
) -> Query:
    """The budgets list: search by name or notes, filter by state, sort by
    any column (totals included). Rows are ``(AccBudget, count, income,
    expense)``."""
    totals = _totals_subquery(db)
    line_count = func.coalesce(totals.c.line_count, 0)
    total_income = func.coalesce(totals.c.total_income, 0)
    total_expense = func.coalesce(totals.c.total_expense, 0)
    query = (
        db.query(AccBudget, line_count, total_income, total_expense)
        .outerjoin(totals, totals.c.budget_id == AccBudget.id)
        .filter(AccBudget.company_id == company_id)
    )
    cond = ilike_any(q, AccBudget.name, AccBudget.notes)
    if cond is not None:
        query = query.filter(cond)
    if state is not None:
        query = query.filter(AccBudget.state == state)
    columns = {
        "name": func.lower(AccBudget.name),
        "date_from": AccBudget.date_from,
        "date_to": AccBudget.date_to,
        "state": AccBudget.state,
        "line_count": line_count,
        "total_income": total_income,
        "total_expense": total_expense,
        "updated_at": AccBudget.updated_at,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[AccBudget.date_from.desc(), func.lower(AccBudget.name)],
        tiebreak=AccBudget.id,
    )


def list_rows(rows) -> list[dict]:
    return [
        {
            "id": budget.id,
            "name": budget.name,
            "date_from": budget.date_from,
            "date_to": budget.date_to,
            "state": budget.state,
            "line_count": int(count or 0),
            "total_income": Decimal(str(income or 0)),
            "total_expense": Decimal(str(expense or 0)),
            "updated_at": budget.updated_at,
        }
        for budget, count, income, expense in rows
    ]


def budget_options(db: Session, *, company_id: UUID) -> list[AccBudget]:
    """Every budget of the company, newest period first (a picker's list)."""
    return (
        db.query(AccBudget)
        .filter(AccBudget.company_id == company_id)
        .order_by(AccBudget.date_from.desc(), func.lower(AccBudget.name), AccBudget.id)
        .all()
    )


def budget_out(budget: AccBudget) -> dict:
    lines = sorted(budget.lines, key=lambda line: (line.account.code, line.id))
    income, expense = _totals(lines)
    return {
        "id": budget.id,
        "name": budget.name,
        "date_from": budget.date_from,
        "date_to": budget.date_to,
        "state": budget.state,
        "notes": budget.notes,
        "line_count": len(lines),
        "total_income": income,
        "total_expense": expense,
        "created_at": budget.created_at,
        "updated_at": budget.updated_at,
        "lines": [
            {
                "id": line.id,
                "account_id": line.account_id,
                "account_code": line.account.code,
                "account_name": line.account.name,
                "account_type": line.account.type,
                "account_active": line.account.is_active,
                "amount": Decimal(str(line.amount or 0)),
                "note": line.note,
            }
            for line in lines
        ],
    }


def get_budget(db: Session, budget_id: UUID, *, company_id: UUID) -> dict:
    return budget_out(_get(db, budget_id, company_id))


def _reload(db: Session, budget_id: UUID, company_id: UUID) -> dict:
    db.expire_all()
    return get_budget(db, budget_id, company_id=company_id)


# ── Create, edit, delete ──────────────────────────────────────────────────────


def create_budget(db: Session, data: BudgetCreate, *, company_id: UUID) -> dict:
    _check_name(db, data.name, company_id)
    accounts = _resolve_accounts(db, data.lines, company_id=company_id)
    budget = AccBudget(
        company_id=company_id,
        name=data.name,
        date_from=data.date_from,
        date_to=data.date_to,
        notes=data.notes,
        state=BudgetState.draft,
    )
    db.add(budget)
    _set_lines(budget, data.lines, accounts)
    safe_flush(db)
    income, expense = _totals(budget.lines)
    _note(
        db,
        budget,
        f"Budget created for {_period(budget)} with {len(budget.lines)} line(s): "
        f"income {_money(income)}, expense {_money(expense)}.",
    )
    safe_commit(db)
    return _reload(db, budget.id, company_id)


def update_budget(
    db: Session, budget_id: UUID, data: BudgetUpdate, *, company_id: UUID
) -> dict:
    budget = _get(db, budget_id, company_id)
    _require_draft(budget, "edited")
    payload = data.model_dump(exclude_unset=True)
    payload.pop("lines", None)
    if payload.get("name") is None:
        payload.pop("name", None)  # name is required; null leaves it as it is
    for key in ("date_from", "date_to"):
        if key in payload and payload[key] is None:
            raise field_error(
                key, f"{'Start' if key == 'date_from' else 'End'} date is required."
            )
    if "name" in payload:
        _check_name(db, payload["name"], company_id, exclude_id=budget.id)
    # CB-01: the merged pair, payload over the stored row.
    _check_dates(
        payload.get("date_from", budget.date_from),
        payload.get("date_to", budget.date_to),
    )

    for key, value in payload.items():
        setattr(budget, key, value)

    if data.lines is not None:
        before = _snapshot(budget)
        accounts = _resolve_accounts(
            db,
            data.lines,
            company_id=company_id,
            allowed_archived=set(before.keys()),
        )
        _set_lines(budget, data.lines, accounts)
        safe_flush(db)
        changes = _line_changes(before, _snapshot(budget))
        if changes:
            _note(db, budget, "\n".join(changes))
    safe_commit(db)
    return _reload(db, budget.id, company_id)


def delete_budget(db: Session, budget_id: UUID, *, company_id: UUID) -> None:
    budget = _get(db, budget_id, company_id)
    _require_draft(budget, "deleted")
    # The thread outlives the row, by design: the deletion is on it.
    _note(db, budget, f"Draft budget '{budget.name}' deleted.")
    db.delete(budget)
    safe_commit(db)


def bulk_delete_budgets(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BudgetBulkDeleteResult:
    """Delete the drafts among ``ids``; every other one is listed with why."""
    budgets = (
        db.query(AccBudget)
        .filter(AccBudget.company_id == company_id, AccBudget.id.in_(ids))
        .order_by(func.lower(AccBudget.name), AccBudget.id)
        .all()
    )
    failed: list[BudgetBulkDeleteFailure] = []
    deleted = 0
    for budget in budgets:
        if budget.state != BudgetState.draft:
            failed.append(
                BudgetBulkDeleteFailure(
                    id=budget.id,
                    label=budget.name,
                    reason=f"It is {STATE_LABELS[budget.state].lower()}; only draft "
                    "budgets can be deleted.",
                )
            )
            continue
        _note(db, budget, f"Draft budget '{budget.name}' deleted.")
        db.delete(budget)
        deleted += 1
    found = {b.id for b in budgets}
    for missing in [i for i in ids if i not in found]:
        failed.append(
            BudgetBulkDeleteFailure(
                id=missing, label=str(missing), reason="Budget not found."
            )
        )
    safe_commit(db)
    return BudgetBulkDeleteResult(deleted=deleted, failed=failed)


# ── Lifecycle ─────────────────────────────────────────────────────────────────


def approve_budget(db: Session, budget_id: UUID, *, company_id: UUID) -> dict:
    budget = _get(db, budget_id, company_id)
    if budget.state != BudgetState.draft:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only a draft budget can be approved; this one is "
            f"{STATE_LABELS[budget.state].lower()}.",
        )
    if not budget.lines:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Add at least one line before approving the budget.",
        )
    budget.state = BudgetState.approved
    income, expense = _totals(budget.lines)
    _note(
        db,
        budget,
        f"Budget approved (Draft → Approved): income {_money(income)}, "
        f"expense {_money(expense)}. Its lines are locked.",
    )
    safe_commit(db)
    return _reload(db, budget.id, company_id)


def reset_budget_to_draft(
    db: Session, budget_id: UUID, *, company_id: UUID, reason: str
) -> dict:
    budget = _get(db, budget_id, company_id)
    if budget.state == BudgetState.draft:
        raise HTTPException(status.HTTP_409_CONFLICT, "This budget is already a draft.")
    was = budget.state
    budget.state = BudgetState.draft
    _note(
        db,
        budget,
        f"Budget set back to draft ({STATE_LABELS[was]} → Draft). Reason: {reason}",
    )
    safe_commit(db)
    return _reload(db, budget.id, company_id)


def cancel_budget(db: Session, budget_id: UUID, *, company_id: UUID) -> dict:
    budget = _get(db, budget_id, company_id)
    if budget.state == BudgetState.cancelled:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This budget is already cancelled."
        )
    was = budget.state
    budget.state = BudgetState.cancelled
    _note(db, budget, f"Budget cancelled ({STATE_LABELS[was]} → Cancelled).")
    safe_commit(db)
    return _reload(db, budget.id, company_id)


def duplicate_budget(
    db: Session, budget_id: UUID, data: BudgetDuplicateIn, *, company_id: UUID
) -> dict:
    """A new draft for another period with the source's lines (amounts and
    notes). Lines on accounts archived since are copied too: the new budget
    starts as the old one stood, and they can be removed there."""
    source = _get(db, budget_id, company_id)
    _check_name(db, data.name, company_id)
    copy = AccBudget(
        company_id=company_id,
        name=data.name,
        date_from=data.date_from,
        date_to=data.date_to,
        notes=source.notes,
        state=BudgetState.draft,
    )
    db.add(copy)
    for line in sorted(source.lines, key=lambda row: (row.account.code, row.id)):
        copy.lines.append(
            AccBudgetLine(
                company_id=company_id,
                account_id=line.account_id,
                account=line.account,
                amount=line.amount,
                note=line.note,
            )
        )
    safe_flush(db)
    _note(
        db,
        copy,
        f"Budget created as a copy of '{source.name}' ({_period(source)}) for "
        f"{_period(copy)}, with {len(copy.lines)} line(s).",
    )
    _note(
        db,
        source,
        f"Duplicated to '{copy.name}' ({_period(copy)}).",
    )
    safe_commit(db)
    return _reload(db, copy.id, company_id)


# ── Budget vs actual ──────────────────────────────────────────────────────────


def budget_report(
    db: Session,
    budget_id: UUID,
    *,
    company_id: UUID,
    as_of_date: date | None = None,
) -> dict:
    """Budget vs actual for one budget, up to ``as_of_date`` (within the
    budget's range) or its end."""
    budget = _get(db, budget_id, company_id)
    if as_of_date is not None:
        if as_of_date < budget.date_from:
            raise field_error(
                "as_of_date",
                "As of date must be on or after the budget's start date "
                f"({budget.date_from.isoformat()}).",
            )
        if as_of_date > budget.date_to:
            raise field_error(
                "as_of_date",
                "As of date must be on or before the budget's end date "
                f"({budget.date_to.isoformat()}).",
            )
    return budget_vs_actual_report(
        db, company_id=company_id, budget=budget, as_of_date=as_of_date
    )
